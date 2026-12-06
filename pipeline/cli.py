#!/usr/bin/env python3
"""Consumer: scrape offers published in a given period from all job boards into a txt file.

Usage: run.sh pipeline [DATE]   (default: today, Europe/Warsaw)

DATE is YYYY-MM-DD or one of: yesterday, today, week (the last 7 days
ending today). Only offers whose effective date — renewed_at if
present, else published_at — falls within that period
(Europe/Warsaw timezone) are considered.

All decisions live here (boards only supply data, newest first):

* an offer published or renewed outside the target period is skipped
* an offer must satisfy every keyword spec (pipeline/filter), or it is
  skipped — counted per failing spec for visibility
* every accepted offer's description is normalized to markdown — run
  through markdownify wrapped in a div (descriptions arrive as raw
  HTML or markdown, never full pages; ATX headings, no escaping of
  literal * and _)
* accepted offers are deduplicated by (slugified company, position)
  identity — each set keeps the first occurrence's properties and lists
  every unique url the job was encountered under
* deduplicated offers are scored by green/red keyword lines
  (pipeline/scoring) and written out highest score first, each with
  its full description (markdown)
* output file data/<YYYY-MM-DD>.txt (single day) or
  data/<start>-<end>.txt (week) is overwritten on every run
"""
from __future__ import annotations

import asyncio
import json
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Optional
from zoneinfo import ZoneInfo

import typer
from markdownify import MarkdownConverter

from pipeline.dedup import DeduplicatedJobOffer, OfferDeduplicator
from pipeline.db import HttpCacheRepository, ensure_db
from pipeline.filter import BlacklistCompany, BlacklistTech, BlacklistTitle, Whitelist
from pipeline.jobboards import BOARDS, JobBoard, JobOffer
from pipeline.scoring import ScoreCalculator

WARSAW = ZoneInfo("Europe/Warsaw")

# Description normalizer — ATX (#) headings and no escaping of literal
# * and _, because the output txt is read as text, not re-rendered.
DESCRIPTION_MARKDOWN = MarkdownConverter(
    heading_style="ATX", escape_asterisks=False, escape_underscores=False
)

app = typer.Typer(help="Scrape IT job offers from Polish job boards.", no_args_is_help=True)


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
    start, end = resolve_target(day)
    asyncio.run(run_pipeline(start, end))


@app.command(name="cache-clear")
def cache_clear_command() -> None:
    """Delete all cached HTTP responses."""
    with closing(ensure_db()) as conn:
        removed = HttpCacheRepository(conn).clear()
    print(f"[db] removed {removed} cached http responses", flush=True)


def is_outside_target_period(offer: JobOffer, start: date, end: date) -> bool:
    effective_at = offer.renewed_at if offer.renewed_at is not None else offer.published_at
    if effective_at is None:
        raise ValueError(f"Offer {offer.url} has no published or renewed date")
    effective_day = effective_at.astimezone(WARSAW).date()
    return effective_day < start or effective_day > end

def ensure_key_and_increment(stats: dict[str, int], key: str) -> int:
    if key not in stats:
        stats[key] = 0
    stats[key] += 1
    return stats[key]

def log_message(message: str) -> None:
    print(f"[main] {message}", flush=True)

def clean_description(description: str) -> str:
    """Markdown form of a raw description. Descriptions are never
    full pages — wrapping in a div gives the parser one root; raw
    HTML becomes markdown while markdown passes through (see
    docs/hosts/ for per-board description composition)."""
    if not description:
        return description
    return DESCRIPTION_MARKDOWN.convert(f"<div>{description}</div>").strip()

async def run_pipeline(start: date, end: date) -> int:
    now = datetime.now(WARSAW)
    period = (
        f"{start.isoformat()}" if start == end else f"{start.isoformat()}-{end.isoformat()}"
    )
    output_path = Path(f"data/{period}.txt")
    specs = [BlacklistTitle(), BlacklistCompany(), BlacklistTech(), Whitelist()]
    deduplicator = OfferDeduplicator()
    score_calculator = ScoreCalculator()

    stats: dict[str, int] = {}

    async def scrape_board(board_cls: type[JobBoard]) -> tuple[dict[str, int], list[JobOffer]]:
        """Scrape one board to completion: filter, count, and return
        (per-board stats, accepted offers) — within-board order is
        preserved; concurrent boards never touch shared state."""
        board = board_cls()
        board_stats: dict[str, int] = {}
        board_accepted: list[JobOffer] = []
        async for offer in board.offers():
            if is_outside_target_period(offer, start, end):
                ensure_key_and_increment(board_stats, "skipped_outside_period")
                ensure_key_and_increment(board_stats, f"skipped_outside_period_{board.name}")
                continue
            ensure_key_and_increment(board_stats, "found")
            ensure_key_and_increment(board_stats, f"found_{board.name}")

            failing = [spec for spec in specs if not spec.is_satisfied_by(offer)]
            if failing:
                for spec in failing:
                    ensure_key_and_increment(board_stats, f"skipped_{spec.name}")
                    ensure_key_and_increment(board_stats, f"skipped_{spec.name}_{board.name}")
                continue

            board_accepted.append(offer)
        log_message(f"[{board.name}] done")
        return board_stats, board_accepted

    # Loop 1: scrape and filter — all boards concurrently on one thread
    # (asyncio, docs/adr/0001), then merged in BOARDS order so that
    # downstream dedup/output stay deterministic.
    results = await asyncio.gather(*(scrape_board(board_cls) for board_cls in BOARDS))
    accepted: list[JobOffer] = []
    for board_stats, board_accepted in results:
        for key, value in board_stats.items():
            stats[key] = stats.get(key, 0) + value
        accepted.extend(board_accepted)

    # Loop 1.5: normalize every accepted description to markdown.
    # Boards deliver raw HTML, plain text or markdown, so the same pass
    # converts HTML and passes the rest through — before dedup, so the
    # kept first-occurrence properties already carry the final form.
    accepted = [
        offer
        if not offer.description
        else replace(offer, description=clean_description(offer.description))
        for offer in accepted
    ]

    # Loop 2: deduplicate the accepted offers.
    deduplicated: list[DeduplicatedJobOffer] = []
    for deduped in deduplicator.deduplicate(accepted):
        if len(deduped.urls) > 1:
            stats["dedup_merged"] = stats.get("dedup_merged", 0) + len(deduped.urls) - 1
        deduplicated.append(deduped)

    # Loop 3: score the deduplicated offers and write them out, best first.
    with output_path.open("w", encoding="utf-8") as out:
        out.write(
            f"# job offers (published between {period}, Europe/Warsaw)"
            f" scraped on {now:%Y-%m-%d}\n\n"
        )
        for scored in score_calculator.sort_by_score(deduplicated):
            out.write(f"# {scored.position_name} — {scored.company_name} - {scored.published_at}/{scored.renewed_at} - score {scored.score}\n")
            for url in scored.urls:
                out.write(f"# {url}\n")
            out.write(f"# {', '.join(scored.technology_stack)}\n")
            if scored.description:
                out.write(f"\n{scored.description}\n")
            out.write("\n\n")
            ensure_key_and_increment(stats, "written")

    print(json.dumps(stats, indent=2, ensure_ascii=False, default=str))
    log_message(f"written {len(deduplicated)} offers to {output_path}")
    return 0


if __name__ == "__main__":
    app()
