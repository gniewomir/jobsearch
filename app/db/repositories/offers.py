"""Job offers — raw SQL, no ORM.

OfferRecord is the database DTO: the stored fields of a deduplicated
offer plus the status field ('found', 'shortlisted', 'applied',
'rejected') and the slug identity under which it is stored. Identity is the dedup
identity — (company_slug, position_slug) — so the same job posted
across boards is one row and its status survives re-encounters:
upserts refresh scrape data (score, description, dates, urls, ...)
but never touch status or first_seen_at; a re-scraped shortlisted
offer stays shortlisted, only brand-new rows enter as 'found'.

Rows also carry derived data the pipeline recomputes after every run
(the vote-based score and passes_filters — whether the offer still
passes the keyword files: blacklists/whitelist). The unvetted 'found'
listing and census only count passing offers, so keyword edits
propagate to offers from earlier runs; every other view has all
rows — curated statuses are user decisions, never keyword-hidden.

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
    # whether the offer still passes the keyword files (blacklists/
    # whitelist) — derived data recomputed for every stored offer by
    # each pipeline run; False marks offers kept only for history
    # (hidden from the unvetted 'found' view and census)
    passes_filters: bool = True
    # row id once read back from the database, None for records not yet stored
    id: int | None = None


class OfferRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def upsert(self, record: OfferRecord) -> int:
        """Insert the offer, or refresh it on re-encounter; returns its id.

        On conflict the scrape data is refreshed and last_seen_at bumped,
        but status, first_seen_at and passes_filters keep their stored
        values (the pipeline recomputes the flag for every stored offer
        after the run). urls accumulate via INSERT OR IGNORE, in
        first-occurrence-first order per run. New rows take the
        passes_filters default of 1 — fresh offers were keyword-vetted
        at scrape time.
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

    def set_derived_data(self, updates: Iterable[tuple[int, int, bool]]) -> None:
        """Persist fresh (offer_id, score, passes_keyword_filters) triples
        in one transaction.

        Derived data, same contract for both fields: the rules live
        with the consumers (ADR 0003) — this only stores what the
        consumer computed. The pipeline uses it after every scraping
        run to re-score and re-filter every stored offer, so keyword
        changes (vote lines, blacklists, whitelist) propagate to
        offers from earlier runs.
        """
        self._conn.executemany(
            "UPDATE offers SET score = ?, passes_filters = ? WHERE id = ?",
            ((score, int(passes), offer_id) for offer_id, score, passes in updates),
        )
        self._conn.commit()

    def set_status(self, offer_id: int, status: OfferStatus) -> None:
        """Move an offer along its lifecycle (user-curated state)."""
        self._conn.execute(
            "UPDATE offers SET status = ? WHERE id = ?", (status.value, offer_id)
        )
        self._conn.commit()

    def list(self, status: OfferStatus | None = None) -> list[OfferRecord]:
        """All offers, or only those in `status`, highest score first.

        The unvetted 'found' listing only includes offers that still
        pass the keyword filters (passes_filters, recomputed by the
        pipeline after every scrape); every other listing has all
        rows — curated statuses are user decisions, never
        keyword-hidden.
        """
        if status == OfferStatus.FOUND:
            where, params = " WHERE status = ? AND passes_filters = 1", (status.value,)
        elif status is not None:
            where, params = " WHERE status = ?", (status.value,)
        else:
            where, params = "", ()
        query = (
            "SELECT id, company_slug, position_slug, job_id, jobboard_name,"
            " position_name, company_name, published_at, renewed_at,"
            " technology_stack, description, score, status, passes_filters"
            " FROM offers" + where + " ORDER BY score DESC, first_seen_at ASC"
        )
        rows = self._conn.execute(query, params)
        return [_record(row, self._urls(row[0])) for row in rows]

    def count_by_status(self) -> dict[OfferStatus, int]:
        """Offer count per status; statuses with no rows count as 0.

        The 'found' count only includes offers that still pass the
        keyword filters — the to-vet census, matching the 'found'
        listing. Curated statuses count every row.
        """
        counts = dict.fromkeys(OfferStatus, 0)
        for status, count, passing in self._conn.execute(
            "SELECT status, COUNT(*), COALESCE(SUM(passes_filters), 0)"
            " FROM offers GROUP BY status"
        ):
            counts[OfferStatus(status)] = (
                passing if status == OfferStatus.FOUND.value else count
            )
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
     score, status, passes_filters) = row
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
        passes_filters=bool(passes_filters),
        id=offer_id,
    )
