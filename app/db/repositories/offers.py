"""Job offers — raw SQL, no ORM.

OfferRecord is the database DTO: the stored fields of a deduplicated
offer plus the status field ('found', 'shortlisted', 'applied',
'rejected') and the slug identity under which it is stored. Identity is the dedup
identity — (company_slug, position_slug) — so the same job posted
across boards is one row and its status survives re-encounters:
upserts refresh scrape data (score, description, dates, urls, ...)
but never touch status or first_seen_at; a re-scraped shortlisted
offer stays shortlisted, only brand-new rows enter as 'found'.

Converting a pipeline DTO (DeduplicatedJobOffer) into a record is the
consumer's job — this package imports nothing from its consumers
(ADR 0003).
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Iterable, Iterator


class OfferStatus(StrEnum):
    """Lifecycle of an offer; user-curated from 'found' onwards."""

    FOUND = "found"
    SHORTLISTED = "shortlisted"
    APPLIED = "applied"
    REJECTED = "rejected"


@dataclass(frozen=True)
class OfferRecord:
    """One deduplicated offer as stored in the offers table.

    Rows read back from the database carry their id. status is the
    DTO's one field with no pipeline counterpart — the pipeline only
    ever sees fresh offers, so records built by the consumer's
    conversion keep the 'found' default.
    """

    company_slug: str
    position_slug: str
    job_id: str
    jobboard_name: str
    position_name: str
    company_name: str
    # every url this offer was encountered under, unique, first occurrence first
    urls: list[str] = field(default_factory=list)
    # first publication, if it can be established
    published_at: datetime | None = None
    # renewal date, if it can be established
    renewed_at: datetime | None = None
    # technology stack, if it can be established - both required and optional technologies
    technology_stack: list[str] = field(default_factory=list)
    # job description (markdown by storage time — cli.py normalizes
    # descriptions before dedup)
    description: str = ""
    score: int = 0
    status: OfferStatus = OfferStatus.FOUND
    # row id once read back from the database, None for records not yet stored
    id: int | None = None


class OfferRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def upsert(self, record: OfferRecord) -> int:
        """Insert the offer, or refresh it on re-encounter; returns its id.

        On conflict the scrape data is refreshed and last_seen_at bumped,
        but status and first_seen_at keep their stored values. urls
        accumulate via INSERT OR IGNORE, in first-occurrence-first order
        per run.
        """
        now = time.time()
        self._conn.execute(
            "INSERT INTO offers"
            " (company_slug, position_slug, job_id, jobboard_name,"
            "  position_name, company_name, published_at, renewed_at,"
            "  technology_stack, description, score, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (company_slug, position_slug) DO UPDATE SET"
            " job_id = excluded.job_id,"
            " jobboard_name = excluded.jobboard_name,"
            " position_name = excluded.position_name,"
            " company_name = excluded.company_name,"
            " published_at = excluded.published_at,"
            " renewed_at = excluded.renewed_at,"
            " technology_stack = excluded.technology_stack,"
            " description = excluded.description,"
            " score = excluded.score,"
            " last_seen_at = excluded.last_seen_at",
            (
                record.company_slug,
                record.position_slug,
                record.job_id,
                record.jobboard_name,
                record.position_name,
                record.company_name,
                _store_datetime(record.published_at),
                _store_datetime(record.renewed_at),
                json.dumps(record.technology_stack),
                record.description,
                record.score,
                now,
                now,
            ),
        )
        offer_id = self._conn.execute(
            "SELECT id FROM offers WHERE company_slug = ? AND position_slug = ?",
            (record.company_slug, record.position_slug),
        ).fetchone()[0]
        for url in record.urls:
            self._conn.execute(
                "INSERT OR IGNORE INTO offer_urls (offer_id, url) VALUES (?, ?)",
                (offer_id, url),
            )
        self._conn.commit()
        return offer_id

    def set_scores(self, scores: Iterable[tuple[int, int]]) -> None:
        """Persist fresh (offer_id, score) pairs in one transaction.

        Scoring rules live with the consumers (ADR 0003) — this only
        stores what the consumer computed; the pipeline uses it to
        re-score every stored offer after a scraping run.
        """
        self._conn.executemany(
            "UPDATE offers SET score = ? WHERE id = ?",
            ((score, offer_id) for offer_id, score in scores),
        )
        self._conn.commit()

    def set_status(self, offer_id: int, status: OfferStatus) -> None:
        """Move an offer along its lifecycle (user-curated state)."""
        self._conn.execute(
            "UPDATE offers SET status = ? WHERE id = ?", (status.value, offer_id)
        )
        self._conn.commit()

    def list(self, status: OfferStatus | None = None) -> list[OfferRecord]:
        """All offers, or only those in `status`, highest score first."""
        query = (
            "SELECT id, company_slug, position_slug, job_id, jobboard_name,"
            " position_name, company_name, published_at, renewed_at,"
            " technology_stack, description, score, status"
            " FROM offers"
            + (" WHERE status = ?" if status else "")
            + " ORDER BY score DESC, first_seen_at ASC"
        )
        rows = self._conn.execute(query, (status.value,) if status else ())
        return [_record(row, self._urls(row[0])) for row in rows]

    def count_by_status(self) -> dict[OfferStatus, int]:
        """Offer count per status; statuses with no rows count as 0."""
        counts = dict.fromkeys(OfferStatus, 0)
        for status, count in self._conn.execute(
            "SELECT status, COUNT(*) FROM offers GROUP BY status"
        ):
            counts[OfferStatus(status)] = count
        return counts

    def _urls(self, offer_id: int) -> Iterator[str]:
        return (
            url
            for (url,) in self._conn.execute(
                "SELECT url FROM offer_urls WHERE offer_id = ? ORDER BY rowid",
                (offer_id,),
            )
        )


def _store_datetime(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _load_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _record(row: tuple, urls: Iterator[str]) -> OfferRecord:
    (offer_id, company_slug, position_slug, job_id, jobboard_name, position_name,
     company_name, published_at, renewed_at, technology_stack, description,
     score, status) = row
    return OfferRecord(
        company_slug=company_slug,
        position_slug=position_slug,
        job_id=job_id,
        jobboard_name=jobboard_name,
        position_name=position_name,
        company_name=company_name,
        urls=list(urls),
        published_at=_load_datetime(published_at),
        renewed_at=_load_datetime(renewed_at),
        technology_stack=json.loads(technology_stack),
        description=description,
        score=score,
        status=OfferStatus(status),
        id=offer_id,
    )