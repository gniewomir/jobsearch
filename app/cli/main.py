#!/usr/bin/env python3
"""Consumer: scrape offers published in a given period from all job boards into the database.

Usage: run.sh pipeline

The target period is the last depth_days days ending today
(Europe/Warsaw), from config/queries.yaml. Only offers whose
effective date — renewed_at if present, else published_at — falls
within that period (Europe/Warsaw timezone) are considered.

All decisions live here (boards only supply data, newest first):

* an offer published or renewed outside the target period is skipped
* an offer must satisfy every keyword spec (app/cli/filter), or it is
  skipped
* every accepted offer's description is normalized to markdown — run
  through markdownify wrapped in a div (descriptions arrive as raw
  HTML or markdown, never full pages; ATX headings, no escaping of
  literal * and _)
* accepted offers are deduplicated by (slugified company, position)
  identity — each set keeps the first occurrence's properties and lists
  every unique url the job was encountered under
* every offer is stored in the database (app/db): new rows enter as
  status 'found', re-encountered offers refresh their scrape data but
  keep their user-curated status (shortlisted/applied/rejected)
* after the run, every offer in the database — not just this run's —
  is re-scored with the current vote_up/vote_down keyword lines
  (app/cli/scoring), so rule changes propagate to earlier offers; the
  TUI (app/tui) over the database is the only view, nothing is
  written to files
* every stored offer is also re-filtered with the current keyword
  files (blacklist_title/blacklist_company/blacklist_tech/whitelist)
  in the same pass, the verdict stored as offers.passes_filters: the
  TUI's unvetted 'found' view and census hide non-passing offers
  (curated statuses are user decisions and are never keyword-hidden),
  so keyword edits propagate to earlier offers just like score
  changes do — seniority is scrape-time-only (not persisted, no
  re-filter)
"""
from __future__ import annotations

import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
from itertools import chain
from zoneinfo import ZoneInfo

import typer
from markdownify import MarkdownConverter

from app.cli.dedup import DeduplicatedJobOffer, OfferDeduplicator, slugify
from app.db import HttpCacheRepository, OfferRecord, OfferRepository, ensure_db
from app.cli.filter import (
    BlacklistCompany,
    BlacklistTech,
    BlacklistTitle,
    Seniority,
    Whitelist,
)
from app.cli.jobboards import BOARDS, JobBoard, JobOffer
from app.cli.jobboards.http import aclose as aclose_http_clients
from app.cli.jobboards.queries import get as get_search_config
from app.cli.scoring import ScoreCalculator

WARSAW = ZoneInfo("Europe/Warsaw")

# Description normalizer — ATX (#) headings and no escaping of literal
# * and _, because the output txt is read as text, not re-rendered.
DESCRIPTION_MARKDOWN = MarkdownConverter(
    heading_style="ATX", escape_asterisks=False, escape_underscores=False
)

app = typer.Typer(help="Scrape IT job offers from Polish job boards.", no_args_is_help=True)


@app.callback()
def root() -> None:
    """Job board scraping pipeline."""


@app.command(name="pipeline")
def pipeline_command() -> None:
    """Scrape offers from the target period into the database."""

    def today() -> date:
        """Today's date in Europe/Warsaw."""
        return datetime.now(WARSAW).date()

    # Fail fast on a malformed queries.yaml before any HTTP work.
    config = get_search_config()
    end = today()
    start = end - timedelta(days=config.depth_days - 1)
    asyncio.run(run_pipeline(start, end))

@app.command(name="cache-clear")
def cache_clear_command() -> None:
    """Delete all cached HTTP responses."""
    with closing(ensure_db()) as conn:
        removed = HttpCacheRepository(conn).clear()
    print(f"[db] removed {removed} cached http responses", flush=True)

def log_message(message: str) -> None:
    print(f"[main] {message}", flush=True)


def offer_record(offer: DeduplicatedJobOffer) -> OfferRecord:
    """A deduplicated offer as a fresh database record ('found').

    Lives here, not on OfferRecord: app/db imports nothing from its
    consumers, so pipeline DTO → record conversion is the consumer's
    job (ADR 0003).
    """
    return OfferRecord(
        company_slug=slugify(offer.company_name),
        position_slug=slugify(offer.position_name),
        job_id=offer.job_id,
        jobboard_name=offer.jobboard_name,
        position_name=offer.position_name,
        company_name=offer.company_name,
        urls=list(offer.urls),
        published_at=offer.published_at,
        renewed_at=offer.renewed_at,
        technology_stack=list(offer.technology_stack),
        description=offer.description,
        score=offer.score,
    )

async def run_pipeline(start: date, end: date) -> int:
    # Keyword specs are re-appliable to stored offers (base.py
    # TextualOffer) — the re-filter below needs that. Seniority is
    # scrape-time-only (offer.seniority is not persisted), so it never
    # takes part in it.
    keyword_specs = [
        BlacklistTitle(),
        BlacklistCompany(),
        BlacklistTech(),
        Whitelist(),
    ]
    specs = [*keyword_specs, Seniority()]
    deduplicator = OfferDeduplicator()

    async def scrape_board(board_cls: type[JobBoard]) -> list[JobOffer]:
        """Scrape one board to completion: filter and return accepted
        offers — within-board order is preserved; concurrent boards
        never touch shared state."""
        board = board_cls()
        board_accepted: list[JobOffer] = []

        def is_outside_target_period(offer: JobOffer, start: date, end: date) -> bool:
            effective_at = offer.renewed_at if offer.renewed_at is not None else offer.published_at
            if effective_at is None:
                raise ValueError(f"Offer {offer.url} has no published or renewed date")
            effective_day = effective_at.astimezone(WARSAW).date()
            return effective_day < start or effective_day > end

        async for offer in board.offers():
            if is_outside_target_period(offer, start, end):
                continue
            if any(not spec.is_satisfied_by(offer) for spec in specs):
                continue
            board_accepted.append(offer)
        log_message(f"[{board.name}] done")
        return board_accepted

    # scrape and filter — all boards concurrently on one thread
    # (asyncio, docs/adr/0001), then merged in BOARDS order so that
    # downstream dedup/storage stay deterministic.
    try:
        accepted: list[JobOffer] = list(
            chain.from_iterable(
                await asyncio.gather(
                    *(scrape_board(board_cls) for board_cls in BOARDS)
                )
            )
        )
    finally:
        # Close the pooled per-host HTTP clients (app/cli/jobboards/
        # http): one long-lived client per host, kept alive across the
        # run so the TCP/TLS handshake is paid once per host instead
        # of once per request.
        await aclose_http_clients()

    def with_markdown_description(offer: JobOffer) -> JobOffer:

        def clean_description(description: str) -> str:
            if not description:
                return description
            return DESCRIPTION_MARKDOWN.convert(f"<div>{description}</div>").strip()

        if not offer.description:
            return offer
        return replace(offer, description=clean_description(offer.description))

    # normalize descriptions to markdown.
    # Boards deliver raw HTML, plain text or markdown
    accepted = [with_markdown_description(offer) for offer in accepted]

    # deduplicate the accepted offers.
    deduplicated: list[DeduplicatedJobOffer] = list(deduplicator.deduplicate(accepted))

    # store every offer in the database (data/jobsearch.db):
    # new rows enter as 'found'; a re-encountered offer refreshes its
    # scrape data but keeps its user-curated status (shortlisted/
    # applied/rejected survive re-scrapes).
    with closing(ensure_db()) as conn:
        offer_repository = OfferRepository(conn)
        for offer in deduplicated:
            offer_repository.upsert(offer_record(offer))
        log_message(f"stored {len(deduplicated)} offers in the database")

        # Re-score and re-filter every offer in the database with the
        # current keyword files — not just this run's — so config
        # changes propagate to offers scraped by earlier runs; both
        # verdicts are computed on one read of the stored offers and
        # persisted together.
        score_calculator = ScoreCalculator()
        offer_repository.set_derived_data(
            (
                offer.id,
                score_calculator.score(offer),
                all(spec.is_satisfied_by(offer) for spec in keyword_specs),
            )
            for offer in offer_repository.list()
            if offer.id is not None
        )
    log_message("re-scored and re-filtered all offers in the database")

    return 0


if __name__ == "__main__":
    app()
