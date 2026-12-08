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

The cache is an object, not module state: constructed with the cache
repository (the shared sqlite database) by the HttpClient composition
and owned by it for the run (ADR 0007) — there is nothing to bind.

The SQLite cache stays synchronous by design (ADR 0001): writes are
always serial and orders of magnitude cheaper than http io.
"""
from __future__ import annotations

import hashlib
import sqlite3

from app.db import HttpCacheRepository

DEFAULT_TTL = 14 * 24 * 3600.0  # seconds — offer details: two weeks
LISTINGS_TTL = 3600.0  # seconds — listings: one hour
VOCAB_TTL = 24 * 3600.0  # seconds — board dictionaries / facets: one day


def key_for(method: str, url: str, body: bytes | None) -> str:
    digest = hashlib.sha256()
    digest.update(f"{method} {url}\n".encode("utf-8"))
    if body:
        digest.update(body)
    return digest.hexdigest()


class HttpCache:
    """One run's response cache over the shared sqlite database.

    Wraps the cache repository with the best-effort policy: a cache
    failure never breaks a run — reads count as a miss, writes are
    dropped."""

    def __init__(self, repository: HttpCacheRepository) -> None:
        self._repository = repository

    def load(self, key: str, ttl: float):
        """Return (status, body) for a fresh cache entry, else None.

        Expired entries are deleted on sight. Best-effort — db failures
        never break a run, they just count as a miss."""
        try:
            return self._repository.get(key, ttl)
        except sqlite3.Error:
            return None

    def store(self, key: str, method: str, url: str, status: int, body: bytes) -> None:
        """Persist a response; best-effort — cache failures never break a run."""
        try:
            self._repository.put(key, method, url, status, body)
        except sqlite3.Error:
            pass