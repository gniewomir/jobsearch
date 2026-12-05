#!/usr/bin/env python3
"""Consumer: scrape offers published on a given day from all job boards into <date>.txt.

Usage: run.sh pipeline [DATE]   (default: today, Europe/Warsaw)

DATE is YYYY-MM-DD. Only offers whose effective date — renewed_at if
present, else published_at — falls within that calendar day
(Europe/Warsaw timezone) are considered.

All decisions live here (boards only supply data, newest first):

* an offer published or renewed outside the target day is skipped
* an offer must satisfy every keyword spec (pipeline/filter), or it is
  skipped — counted per failing spec for visibility
* accepted offers are deduplicated by (slugified company, position)
  identity — each set keeps the first occurrence's properties and lists
  every unique url the job was encountered under
* deduplicated offers are scored by green/red keyword lines
  (pipeline/scoring) and written out highest score first
* output file <YYYY-MM-DD>.txt is overwritten on every run
"""
from __future__ import annotations

import json
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Optional
from zoneinfo import ZoneInfo

import typer

from pipeline.dedup import DeduplicatedJobOffer, OfferDeduplicator
from pipeline.db import HttpCacheRepository, ensure_db
from pipeline.filter import BlacklistCompany, BlacklistTech, BlacklistTitle, Whitelist
from pipeline.jobboards import BOARDS, JobOffer
from pipeline.scoring import ScoreCalculator

WARSAW = ZoneInfo("Europe/Warsaw")

app = typer.Typer(help="Scrape IT job offers from Polish job boards.", no_args_is_help=True)


def today() -> date:
    """Today's date in Europe/Warsaw."""
    return datetime.now(WARSAW).date()


@app.callback()
def root() -> None:
    """Job board scraping pipeline."""


@app.command(name="pipeline")
def pipeline_command(
    day: Annotated[
        Optional[date],
        typer.Argument(help="Target day, YYYY-MM-DD. Defaults to today (Europe/Warsaw)."),
    ] = None,
) -> None:
    """Scrape offers published or renewed on DAY into data/DAY.txt (overwrites it)."""
    target = day if day is not None else today()
    if target > today():
        raise typer.BadParameter(f"{target.isoformat()} is in the future")
    run_pipeline(target)


@app.command(name="cache-clear")
def cache_clear_command() -> None:
    """Delete all cached HTTP responses."""
    with closing(ensure_db()) as conn:
        removed = HttpCacheRepository(conn).clear()
    print(f"[db] removed {removed} cached http responses", flush=True)


def is_outside_target_day(offer: JobOffer, day: date) -> bool:
    effective_at = offer.renewed_at if offer.renewed_at is not None else offer.published_at
    if effective_at is None:
        raise ValueError(f"Offer {offer.url} has no published or renewed date")
    return effective_at.astimezone(WARSAW).date() != day

def ensure_key_and_increment(stats: dict[str, int], key: str) -> int:
    if key not in stats:
        stats[key] = 0
    stats[key] += 1
    return stats[key]

def log_message(message: str) -> None:
    print(f"[main] {message}", flush=True)

def run_pipeline(day: date) -> int:
    now = datetime.now(WARSAW)
    output_path = Path(f"data/{day.isoformat()}.txt")
    specs = [BlacklistTitle(), BlacklistCompany(), BlacklistTech(), Whitelist()]
    deduplicator = OfferDeduplicator()
    score_calculator = ScoreCalculator()

    stats = {}
    accepted: list[JobOffer] = []

    # Loop 1: scrape and filter — collect the offers that pass.
    for board_cls in BOARDS:
        board = board_cls()
        for offer in board.offers():
            if is_outside_target_day(offer, day):
                ensure_key_and_increment(stats, "skipped_outside_day")
                ensure_key_and_increment(stats, f"skipped_outside_day_{board.name}")
                continue
            ensure_key_and_increment(stats, "found")
            ensure_key_and_increment(stats, f"found_{board.name}")

            failing = [spec for spec in specs if not spec.is_satisfied_by(offer)]
            if failing:
                for spec in failing:
                    ensure_key_and_increment(stats, f"skipped_{spec.name}")
                    ensure_key_and_increment(stats, f"skipped_{spec.name}_{board.name}")
                continue

            accepted.append(offer)
        log_message(f"[{board.name}] done")

    # Loop 2: deduplicate the accepted offers.
    deduplicated: list[DeduplicatedJobOffer] = []
    for deduped in deduplicator.deduplicate(accepted):
        if len(deduped.urls) > 1:
            stats["dedup_merged"] = stats.get("dedup_merged", 0) + len(deduped.urls) - 1
        deduplicated.append(deduped)

    # Loop 3: score the deduplicated offers and write them out, best first.
    with output_path.open("w", encoding="utf-8") as out:
        out.write(
            f"# job offers (published on {day.isoformat()}, Europe/Warsaw)"
            f" scraped on {now:%Y-%m-%d}\n\n"
        )
        for scored in score_calculator.sort_by_score(deduplicated):
            out.write(f"# {scored.position_name} — {scored.company_name} - {scored.published_at}/{scored.renewed_at} - score {scored.score}\n")
            for url in scored.urls:
                out.write(f"# {url}\n")
            out.write(f"# {', '.join(scored.technology_stack)}\n")
            out.write("\n\n")
            ensure_key_and_increment(stats, "written")

    print(json.dumps(stats, indent=2, ensure_ascii=False, default=str))
    log_message(f"written {len(deduplicated)} offers to {output_path}")
    return 0


if __name__ == "__main__":
    app()
