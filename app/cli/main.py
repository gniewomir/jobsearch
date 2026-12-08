#!/usr/bin/env python3
"""Consumer: scrape offers published in a given period from all job boards into the database.

Usage: run.sh pipeline

The target period is the last depth_days days ending today
(Europe/Warsaw), from config/config.yaml. Only offers whose
effective date — renewed_at if present, else published_at — falls
within that period (Europe/Warsaw timezone) are considered.

All decisions live here (boards only supply data, newest first).
Offers are streamed into the database as they arrive (ADR 0004):

* an offer published or renewed outside the target period is skipped
* an offer must satisfy every keyword spec (app/cli/filter), or it is
  skipped
* every accepted offer's description is normalized to markdown — run
  through markdownify wrapped in a div (descriptions arrive as raw
  HTML or markdown, never full pages; ATX headings, no escaping of
  literal * and _) — then the offer is upserted immediately
* deduplication is the database's UNIQUE (company_slug, position_slug)
  upsert (slugify below is the identity form, minus Polish legal-form
  suffixes on the company side — company_slug below): new rows enter as
  status
  'found'; re-encounters refresh scrape data (most recent encounter
  wins) but keep their user-curated status
  (shortlisted/applied/rejected); urls accumulate via INSERT OR IGNORE
* a board crash fails the whole run, but every offer already upserted
  stays committed — a rerun resumes via upserts and the HTTP cache
* after the run, every offer in the database — not just this run's —
  is re-scored with the current vote_up/vote_down keyword lines
  (app/cli/scoring), so rule changes propagate to earlier offers; the
  re-score and the re-filter below run inside one atomic UPDATE
  whose per-row work is SQL-registered callables (ADR 0005), so no
  stored offer is materialized in Python and memory stays O(1) per
  offer in flight, like the scrape itself (ADR 0004) — the pass
  lives in the scrape's finally, so even a crashed run leaves
  everything committed so far re-scored (on the crash path a pass
  failure is logged, not raised: it would mask the board failure);
  the TUI (app/tui) over the database is the only view, nothing is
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
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

import typer
from markdownify import MarkdownConverter

from app.db import HttpCacheRepository, OfferRecord, OfferRepository, ensure_db
from app.cli.filter import (
    BlacklistCompany,
    BlacklistTech,
    BlacklistTitle,
    KeywordSpec,
    Seniority,
    Whitelist,
)
from app.cli.jobboards import BOARDS, JobBoard, JobOffer
from app.cli.jobboards.http import HttpClient
from app.config import Config, SearchConfig, ensure_config
from app.log import get_logger
from app.cli.scoring import ScoreCalculator

WARSAW = ZoneInfo("Europe/Warsaw")

# ł/Ł are the only Polish letters NFKD cannot decompose, so they need an
# explicit map; the rest (ą, ę, ś, ...) lose their combining marks below.
_TRANSLIT = str.maketrans("Łł", "Ll")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

# Description normalizer — ATX (#) headings and no escaping of literal
# * and _, because the output txt is read as text, not re-rendered.
DESCRIPTION_MARKDOWN = MarkdownConverter(
    heading_style="ATX", escape_asterisks=False, escape_underscores=False
)

app = typer.Typer(help="Scrape IT job offers from Polish job boards.", no_args_is_help=True)

log = get_logger("main")


@app.callback()
def root() -> None:
    """Job board scraping pipeline."""


def open_db(config: Config) -> sqlite3.Connection:
    """The database behind one config snapshot — composition-root helper.

    ensure_db takes the config.yaml path keys as required parameters
    (ADR 0007, split-brain guard), so every open goes through the
    snapshot taken at the entry point."""
    return ensure_db(config.search.database_path, config.search.migrations_dir)


@app.command(name="pipeline")
def pipeline_command() -> None:
    """Scrape offers from the target period into the database."""

    def today() -> date:
        """Today's date in Europe/Warsaw."""
        return datetime.now(WARSAW).date()

    # Fail fast on a malformed config before any HTTP work. This is the
    # composition root (ADR 0007): config is ingested once here and
    # injected into everything below — the whole run scrapes, filters
    # and scores under one immutable snapshot.
    config = ensure_config()
    end = today()
    start = end - timedelta(days=config.search.depth_days - 1)
    asyncio.run(run_pipeline(config, start, end))

@app.command(name="cache-clear")
def cache_clear_command() -> None:
    """Delete all cached HTTP responses."""
    config = ensure_config()
    with closing(open_db(config)) as conn:
        removed = HttpCacheRepository(conn).clear()
    log.log(f"removed {removed} cached http responses")


def slugify(text: str) -> str:
    """Trimmed, ASCII-normalized identity form of `text`.

    Transliterates Polish diacritics (plus anything NFKD-decomposable,
    e.g. ü -> u), case-folds, and collapses each run of non-alphanumerics
    into one hyphen: "Zühlke Sp. z o.o." -> "zuhlke-sp-z-o-o". Stored as
    company_slug / position_slug — the UNIQUE upsert identity.
    """
    decomposed = unicodedata.normalize("NFKD", text.strip().translate(_TRANSLIT))
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM.sub("-", ascii_only.casefold()).strip("-")

# Polish legal-form suffixes as they appear in slugs, longest first so a
# longer form is matched before its own shorter suffix ("-sp-z-o-o"
# would otherwise hide "-sp-z-o-o-sp-k", "-spolka-komandytowa" the
# full "...-spolka-komandytowa" compound). Stripping them makes "Foo
# Sp. z o.o." and "Foo S.A." the same company to the upsert.
_COMPANY_SLUG_SUFFIXES = (
    "-spolka-z-ograniczona-odpowiedzialnoscia-spolka-komandytowa",
    "-spolka-z-ograniczona-odpowiedzialnoscia",
    "-spolka-komandytowa",
    "-spolka-akcyjna",
    "-sp-z-o-o-sp-k",
    "-sp-z-o-o",
    "-sp-k",
    "-s-k-a",
    "-s-a",
)


def company_slug(name: str) -> str:
    """slugify with Polish legal-form suffixes stripped.

    Boards spell the same company variously ("Foo Sp. z o.o.", "Foo
    S.A."), so the bare slug would split it into two upsert identities.
    Suffixes are stripped repeatedly (longest first) to also catch
    stacked forms like "Foo Sp. z o.o. Sp.k."; a slug that is nothing
    but a suffix is kept as-is so it never collapses to "".
    """
    slug = slugify(name)
    while True:
        for suffix in _COMPANY_SLUG_SUFFIXES:
            if slug.endswith(suffix) and slug != suffix:
                slug = slug[: -len(suffix)]
                break
        else:
            return slug


def offer_record(offer: JobOffer) -> OfferRecord:
    """A scraped offer as a fresh database record ('found').

    Lives here, not on OfferRecord: app/db imports nothing from its
    consumers, so pipeline DTO → record conversion is the consumer's
    job (ADR 0003). Dedup is the database upsert on
    (company_slug, position_slug) — company_slug is slugify with the
    Polish legal-form suffixes stripped (company_slug above), so the
    same company's board-specific spellings land on one identity;
    urls starts as this encounter's
    single url and accumulates across encounters via INSERT OR IGNORE.
    """
    return OfferRecord(
        company_slug=company_slug(offer.company_name),
        position_slug=slugify(offer.position_name),
        job_id=offer.job_id,
        jobboard_name=offer.jobboard_name,
        position_name=offer.position_name,
        company_name=offer.company_name,
        urls=[offer.url],
        published_at=offer.published_at,
        renewed_at=offer.renewed_at,
        technology_stack=list(offer.technology_stack),
        description=offer.description,
        score=offer.score,
    )


def with_markdown_description(offer: JobOffer) -> JobOffer:
    """Normalize the offer's description to markdown, if any.

    Boards deliver raw HTML, plain text or markdown; the converter
    wraps the body in a div so fragments parse cleanly.
    """

    def clean_description(description: str) -> str:
        if not description:
            return description
        return DESCRIPTION_MARKDOWN.convert(f"<div>{description}</div>").strip()

    if not offer.description:
        return offer
    return replace(offer, description=clean_description(offer.description))


@dataclass(frozen=True)
class _StoredOfferText:
    """A stored offer reduced to the text and date fields scoring and
    keyword filtering read — satisfies Scorable (app/cli/scoring) and
    TextualOffer (app/cli/filter) structurally, so the pass's
    SQL-registered callables can reuse both without app/db ever
    importing them (ADR 0003)."""

    position_name: str
    company_name: str
    technology_stack: list[str]
    description: str
    published_at: datetime | None
    renewed_at: datetime | None


def _stored_datetime(value: str | None) -> datetime | None:
    """Parse the ISO text datetimes are stored as (None stays None)."""
    return datetime.fromisoformat(value) if value else None


def recompute_callables(
    score_calculator: ScoreCalculator, keyword_specs: list[KeywordSpec]
) -> tuple[
    Callable[[str, str, str, str, str | None, str | None], int],
    Callable[[str, str, str], int],
]:
    """(score, passes) callables for OfferRepository.recompute_derived_data.

    Both adapt the raw stored columns SQLite hands them into
    _StoredOfferText and apply the same rules the scrape-time gates
    do. `passes` receives only the three text fields keyword matching
    is defined over (TextualOffer) — its description and dates are
    dummies the specs never read. The factory exists so the pass in
    run_pipeline and any verification build the identical pair; a
    callable raising inside SQLite aborts the whole pass.
    """

    def score(
        position_name: str,
        company_name: str,
        technology_stack_json: str,
        description: str,
        published_at: str | None,
        renewed_at: str | None,
    ) -> int:
        return score_calculator.score(
            _StoredOfferText(
                position_name=position_name,
                company_name=company_name,
                technology_stack=json.loads(technology_stack_json),
                description=description,
                published_at=_stored_datetime(published_at),
                renewed_at=_stored_datetime(renewed_at),
            )
        )

    def passes(
        position_name: str, company_name: str, technology_stack_json: str
    ) -> int:
        offer = _StoredOfferText(
            position_name=position_name,
            company_name=company_name,
            technology_stack=json.loads(technology_stack_json),
            description="",
            published_at=None,
            renewed_at=None,
        )
        return int(all(spec.is_satisfied_by(offer) for spec in keyword_specs))

    return score, passes

def is_outside_target_period(offer: JobOffer, start: date, end: date) -> bool:
    effective_at = offer.renewed_at if offer.renewed_at is not None else offer.published_at
    if effective_at is None:
        raise ValueError(f"Offer {offer.url} has no published or renewed date")
    effective_day = effective_at.astimezone(WARSAW).date()
    return effective_day < start or effective_day > end

async def scrape_and_ingest_board(
    board_cls: type[JobBoard],
    search: SearchConfig,
    http: HttpClient,
    start: date,
    end: date,
    specs: list[KeywordSpec | Seniority],
    offer_repository: OfferRepository,
) -> int:
    """Scrape one board: filter, normalize, upsert each accepted
    offer immediately. Returns how many offers were ingested.
    Concurrent boards share the repository and the HTTP client;
    sqlite3 is serialized on this single thread (ADR 0001)."""
    board = board_cls(search, http)
    ingested = 0

    async for offer in board.offers():
        if is_outside_target_period(offer, start, end):
            continue
        if any(not spec.is_satisfied_by(offer) for spec in specs):
            continue
        offer_repository.upsert(
            offer_record(with_markdown_description(offer))
        )
        ingested += 1
    log.log(f"[{board.name}] done — ingested {ingested}")
    return ingested

async def run_pipeline(config: Config, start: date, end: date) -> int:
    # Keyword specs are re-appliable to stored offers (base.py
    # TextualOffer) — the re-filter below needs that. Seniority is
    # scrape-time-only (offer.seniority is not persisted), so it never
    # takes part in it. All of them are built from the run's one
    # immutable config snapshot (ADR 0007), so a mid-run config edit
    # can never half-apply.
    keyword_specs = [
        BlacklistTitle(config.blacklist_title),
        BlacklistCompany(config.blacklist_company),
        BlacklistTech(config.blacklist_tech),
        Whitelist(config.whitelist),
    ]
    specs = [*keyword_specs, Seniority(config.search.seniority)]

    # Two connections to one database (ADR 0004 keeps ingestion
    # crash-resilient; WAL + busy timeout make them coexist on one
    # thread — ADR 0001): the offers connection spans the whole run,
    # and the cache connection lives inside the run's HttpClient —
    # one instance owns the whole request machinery (response cache,
    # per-host pacing, both transports; ADR 0007) and is injected
    # into the boards, so there is no module-level HTTP state.
    with closing(open_db(config)) as cache_conn, closing(open_db(config)) as conn:
        http = HttpClient(HttpCacheRepository(cache_conn))
        offer_repository = OfferRepository(conn)
        # scrape, filter, normalize and upsert — all boards
        # concurrently on one thread (asyncio, docs/adr/0001). A
        # board exception fails the whole gather; offers already
        # committed stay in the database.
        scraped = False
        try:
            counts = await asyncio.gather(
                *(
                    scrape_and_ingest_board(
                        board_cls, config.search, http, start, end, specs, offer_repository
                    )
                    for board_cls in BOARDS
                )
            )
            log.log(f"ingested {sum(counts)} offers into the database")
            scraped = True
        finally:
            # Close the pooled per-host HTTP clients (app/cli/jobboards/
            # http): one long-lived client per host, kept alive across the
            # run so the TCP/TLS handshake is paid once per host instead
            # of once per request.
            await http.aclose()
            # (the cache connection closes with the run, via the
            # closing() above — the client never owns it)

            # Re-score and re-filter every offer in the database with
            # this run's keyword snapshot — not just this run's
            # offers — so config changes propagate to offers scraped
            # by earlier runs. Lives in the finally on purpose
            # (ADR 0005): even a
            # crashed run leaves every offer committed so far — this
            # partial run's included — scored and filtered under the
            # current rules, completing ADR 0004's crash resilience.
            # The recompute runs inside one atomic UPDATE: SQLite
            # scans the rows and calls back into the consumer
            # callables, so no stored offer is materialized in Python
            # — memory stays O(1) per offer in flight, like the scrape
            # itself. A callable that raises aborts the whole pass
            # with nothing committed; the guard keeps that fail-loud
            # when scraping succeeded, but only logs on the crash
            # path — an exception raised in a finally would otherwise
            # replace (mask) the board failure that caused the crash.
            try:
                recompute_score, recompute_passes = recompute_callables(
                    ScoreCalculator(config.vote_up, config.vote_down), keyword_specs
                )
                offer_repository.recompute_derived_data(
                    recompute_score, recompute_passes
                )
                log.log("re-scored and re-filtered all offers in the database")
            except Exception as exc:
                if scraped:
                    raise
                log.error(f"re-score pass failed after crashed scrape: {exc}")
    
    return 0


if __name__ == "__main__":
    app()
