"""Shared minimalistic job-board interface.

Every job board implements JobBoard. Board modules are deep: they hide
*how* a board is scraped (JSON API, SSR payload, per-offer fetches) and
expose only a lazy async generator of JobOffer objects — async so the
consumer can scrape all boards as concurrent asyncio tasks on one
thread (docs/adr/0001).

All consumer-side decisions (freshness rules, early termination, output
format) live in app/cli/main.py, not here.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, AsyncIterator

from app.config import SearchConfig

if TYPE_CHECKING:
    from app.cli.jobboards.http import HttpClient


@dataclass(frozen=True)
class JobOffer:
    # jobboard id for job offer
    job_id: str
    # name of the jobboard
    jobboard_name: str
    position_name: str
    company_name: str
    url: str
    # first publication, if it can be established 
    published_at: datetime | None = None
    # renewal date, if it can be established 
    renewed_at: datetime | None = None
    # technology stack, if it can be established - both required and optional technologies
    technology_stack: list[str] = field(default_factory=list)
    # canonical seniority values (ADR 0002 ladder), empty when unknown
    seniority: list[str] = field(default_factory=list)
    # job description, if it can be established - raw HTML or markdown
    # depending on the host (see docs/scraping/ for per-board extraction
    # and composition), empty when not extracted
    description: str = ""
    score: int = 0

class JobBoard(ABC):
    """A scrapeable job board.

    Contract:
    * the canonical search definition and the run's HTTP client arrive
      by constructor injection (ADR 0007) — the consumer (app/cli/main.py)
      ingests config once via ensure_config() (ADR 0006), builds one
      HttpClient per run and hands every board both; boards never read
      config or touch module-level HTTP state themselves
    * offers() is a lazy async generator: HTTP requests happen as the
      consumer pulls offers (`async for`), so breaking out of the loop
      stops the scraping.
    """

    name: str = "unnamed"

    def __init__(self, search: SearchConfig, http: "HttpClient") -> None:
        # The query-generating search definition (ADR 0002) and the
        # run's request machinery — injected, so one run scrapes under
        # one immutable config snapshot and one owned client.
        self.search = search
        self.http = http

    @abstractmethod
    def offers(self) -> AsyncIterator[JobOffer]:
        """Yield this board's offers, newest first."""

def parse_iso_datetime(value: str) -> datetime:
    """Parse ISO 8601 timestamps, tolerating 'Z' suffix and .NET's
    7-digit fractional seconds (datetime supports max 6)."""
    value = value.strip().replace("Z", "+00:00")
    value = re.sub(r"(\.\d{6})\d+", r"\1", value)
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def parse_epoch(seconds: int | float) -> datetime:
    """Parse a Unix epoch timestamp (seconds) as timezone-aware UTC."""
    return datetime.fromtimestamp(float(seconds), tz=timezone.utc)


def parse_epoch_ms(milliseconds: int | float) -> datetime:
    """Parse a Unix epoch timestamp in milliseconds as timezone-aware UTC."""
    return datetime.fromtimestamp(float(milliseconds) / 1000.0, tz=timezone.utc)


def render_section_model(model: dict) -> str:
    """Renderable text of one Grupa Pracuj render-model section entry
    (it.pracuj.pl offer.sections[] / theprotocol.it jsonSections share
    the same shape). multi-paragraph -> newline-joined paragraphs,
    bullets -> newline-joined bullets, open-dictionary(-with-icons) ->
    item names comma-joined (customItems last, matching the flattened
    plainText order), percentages -> "80% New features". Returns '' for
    models that are not prose (gallery) or unrecognized — callers then
    fall back to the matching flat textSection's plainText."""
    kind = model.get("modelType")
    if kind == "multi-paragraph":
        paragraphs = [
            paragraph.strip()
            for paragraph in model.get("paragraphs") or []
            if isinstance(paragraph, str) and paragraph.strip()
        ]
        return "\n".join(paragraphs)
    if kind == "bullets":
        bullets = [
            bullet.strip()
            for bullet in model.get("bullets") or []
            if isinstance(bullet, str) and bullet.strip()
        ]
        return "\n".join(bullets)
    if kind in ("open-dictionary", "open-dictionary-with-icons"):
        names = [
            item.get("name")
            for item in (model.get("items") or [])
            + (model.get("customItems") or [])
            if isinstance(item, dict) and item.get("name")
        ]
        return ", ".join(names)
    if kind == "percentages":
        parts = model.get("parts") or []
        return ", ".join(
            f"{part.get('percent')}% {part.get('text') or ''}".strip()
            for part in parts
            if isinstance(part, dict)
            and (part.get("percent") is not None or part.get("text"))
        )
    return ""