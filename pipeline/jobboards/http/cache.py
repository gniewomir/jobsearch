"""HTTP response cache (SQLite) — successful responses are cached so
repeat runs don't re-fetch what we already know (offer details
dominate traffic and barely change).

Keyed by method+url+body only: auth headers (csrf tokens, cookies)
rotate every run but never change the response. Entries expire after
their TTL; callers opt out entirely per-request with ttl=0. Cache
hits skip both the network and the throttle. Only 2xx responses are
stored. Two TTLs govern the pipeline:
* DEFAULT_TTL — offer details: offers barely change, two weeks.
* LISTINGS_TTL — listings: must reflect newly published offers, one
  hour is the longest staleness the scrape tolerates there.

The SQLite cache stays synchronous by design (ADR 0001): writes are
always serial and orders of magnitude cheaper than http io.
"""
from __future__ import annotations

import hashlib
import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pipeline.db import HttpCacheRepository

DEFAULT_TTL = 14 * 24 * 3600.0  # seconds — offer details: two weeks
LISTINGS_TTL = 3600.0  # seconds — listings: one hour
VOCAB_TTL = 24 * 3600.0  # seconds — board dictionaries / facets: one day

_repository: HttpCacheRepository | None = None


def repo() -> HttpCacheRepository:
    """Lazily open the cache db — created and migrated on first use.

    pipeline.db is imported here, not at module level: the db package
    imports the domain packages (dedup for offer identity), the boards
    import this module, so a top-level import would cycle."""
    global _repository
    if _repository is None:
        from pipeline.db import HttpCacheRepository, ensure_db

        _repository = HttpCacheRepository(ensure_db())
    return _repository


def key_for(method: str, url: str, body: bytes | None) -> str:
    digest = hashlib.sha256()
    digest.update(f"{method} {url}\n".encode("utf-8"))
    if body:
        digest.update(body)
    return digest.hexdigest()


def load(key: str, ttl: float):
    """Return (status, body) for a fresh cache entry, else None.

    Expired entries are deleted on sight. Best-effort — db failures
    never break a run, they just count as a miss."""
    try:
        return repo().get(key, ttl)
    except sqlite3.Error:
        return None


def store(key: str, method: str, url: str, status: int, body: bytes) -> None:
    """Persist a response; best-effort — cache failures never break a run."""
    try:
        repo().put(key, method, url, status, body)
    except sqlite3.Error:
        pass