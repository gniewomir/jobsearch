#!/usr/bin/env python3
"""Consumer: scrape offers published in a given period from all job boards into a txt file.

Usage: run.sh pipeline [DATE]   (default: today, Europe/Warsaw)

DATE is YYYY-MM-DD or one of: yesterday, today, week (the last 7 days
ending today). Only offers whose effective date — renewed_at if
present, else published_at — falls within that period
(Europe/Warsaw timezone) are considered.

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
* deduplicated offers are scored by vote_up/vote_down keyword lines
  (app/cli/scoring) and written out highest score first, each with
  its full description (markdown)
* every scored offer is stored in the database (app/db): new rows
  enter as status 'found', re-encountered offers refresh their scrape
  data but keep their user-curated status (shortlisted/rejected)
* output file data/<YYYY-MM-DD>.txt (single day) or
  data/<start>-<end>.txt (week) is overwritten on every run
"""
from __future__ import annotations

import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
from itertools import chain
from pathlib import Path
from typing import Annotated, Optional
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
def pipeline_command(
    day: Annotated[
        Optional[str],
        typer.Argument(
            help="Target period: 'yesterday', 'today', 'week' (last 7 days) or YYYY-MM-DD. Defaults to today (Europe/Warsaw)."
        ),
    ] = None,
) -> None:
    """Scrape offers from the target period into data/ (overwrites the output file)."""

    def today() -> date:
        """Today's date in Europe/Warsaw."""
        return datetime.now(WARSAW).date()

    def resolve_target(text: Optional[str]) -> tuple[date, date]:
        """Translate the DATE argument into an inclusive (start, end) period."""
        day = today()
        if text is None or text == "today":
            return day, day
        if text == "yesterday":
            return day - timedelta(days=1), day - timedelta(days=1)
        if text == "week":
            return day - timedelta(days=6), day
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            raise typer.BadParameter(
                f"{text!r} is not a valid date: expected YYYY-MM-DD, 'yesterday', 'today' or 'week'"
            ) from None
        if parsed > day:
            raise typer.BadParameter(f"{parsed.isoformat()} is in the future")
        return parsed, parsed

    start, end = resolve_target(day)
    # Fail fast on a malformed queries.yaml before any HTTP work.
    get_search_config()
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
    now = datetime.now(WARSAW)
    period = (
        f"{start.isoformat()}" if start == end else f"{start.isoformat()}-{end.isoformat()}"
    )
    output_path = Path(f"data/{period}.txt")
    specs = [
        BlacklistTitle(),
        BlacklistCompany(),
        BlacklistTech(),
        Whitelist(),
        Seniority(),
    ]
    deduplicator = OfferDeduplicator()
    score_calculator = ScoreCalculator()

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
    # downstream dedup/output stay deterministic.
    accepted: list[JobOffer] = list(
        chain.from_iterable(
            await asyncio.gather(*(scrape_board(board_cls) for board_cls in BOARDS))
        )
    )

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

    # score the deduplicated offers, best first.
    scored_offers: list[DeduplicatedJobOffer] = list(
        score_calculator.sort_by_score(deduplicated)
    )

    # write the scored offers out, best first.
    with output_path.open("w", encoding="utf-8") as out:
        out.write(
            f"# found {len(scored_offers)} job offers (published between {period}, Europe/Warsaw)"
            f" scraped on {now:%Y-%m-%d}\n\n"
        )
        for scored in scored_offers:
            out.write(f"# {scored.position_name} — {scored.company_name} - {scored.published_at}/{scored.renewed_at} - score {scored.score}\n")
            for url in scored.urls:
                out.write(f"# {url}\n")
            out.write(f"# {', '.join(scored.technology_stack)}\n")
            # if scored.description:
            #     out.write(f"\n{scored.description}\n")
            out.write("\n\n")
    log_message(f"written {len(deduplicated)} offers to {output_path}")

    # store every scored offer in the database (data/jobsearch.db):
    # new rows enter as 'found'; a re-encountered offer refreshes its
    # scrape data but keeps its user-curated status (shortlisted/rejected
    # survive re-scrapes).
    with closing(ensure_db()) as conn:
        offer_repository = OfferRepository(conn)
        for scored in scored_offers:
            offer_repository.upsert(offer_record(scored))
    log_message(f"stored {len(scored_offers)} offers in the database")

    return 0


if __name__ == "__main__":
    app()
