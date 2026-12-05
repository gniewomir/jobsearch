"""Shared minimalistic job-board interface.

Every job board implements JobBoard. Board modules are deep: they hide
*how* a board is scraped (JSON API, SSR payload, per-offer fetches) and
expose only a lazy async generator of JobOffer objects — async so the
consumer can scrape all boards as concurrent asyncio tasks on one
thread (docs/adr/0001).

All consumer-side decisions (freshness rules, early termination, output
format) live in pipeline/cli.py, not here.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import AsyncIterator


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
    score: int = 0

class JobBoard(ABC):
    """A scrapeable job board.

    Contract:
    * offers() is a lazy async generator: HTTP requests happen as the
      consumer pulls offers (`async for`), so breaking out of the loop
      stops the scraping.
    """

    name: str = "unnamed"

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