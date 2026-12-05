"""HTTP response cache — raw SQL, no ORM.

Entries are keyed by sha256(method+url+body). The TTL is applied at
read time, not stored: the same entry is legitimately read with
different TTLs depending on the caller. Expired entries are deleted
on sight. Only 2xx responses are ever stored (enforced by CHECK).
"""
from __future__ import annotations

import sqlite3
import time


class HttpCacheRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, key: str, ttl: float) -> tuple[int, bytes] | None:
        """Return (status, body) for a fresh entry, else None.

        Expired entries (older than ttl seconds) are deleted and count
        as a miss."""
        row = self._conn.execute(
            "SELECT status, response_body, stored_at FROM http_cache WHERE key = ?",
            (key,),
        ).fetchone()
        if row is None:
            return None
        status, body, stored_at = row
        if time.time() - stored_at > ttl:
            self._conn.execute("DELETE FROM http_cache WHERE key = ?", (key,))
            self._conn.commit()
            return None
        return status, bytes(body)

    def put(self, key: str, method: str, url: str, status: int, body: bytes) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO http_cache"
            " (key, method, url, status, response_body, stored_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (key, method, url, status, body, time.time()),
        )
        self._conn.commit()

    def clear(self) -> int:
        """Delete every entry; returns the number removed."""
        removed = self._conn.execute("DELETE FROM http_cache").rowcount
        self._conn.commit()
        return removed