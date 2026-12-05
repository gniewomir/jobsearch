"""One-time import of the pre-SQLite .http_cache/ directory.

Old format: one JSON file per entry, named <key>.json, containing
{stored_at, status, body(base64)}. Key derivation is unchanged, so
entries import as-is; method/url are unknown and stay NULL. The
directory is removed after import — its absence is the "already
imported" marker; a crashed run simply re-imports (INSERT OR REPLACE
makes that idempotent). Best-effort: unreadable entries are skipped.
"""
from __future__ import annotations

import base64
import json
import shutil
import sqlite3
from pathlib import Path

LEGACY_CACHE_DIR = Path(__file__).resolve().parents[2] / ".http_cache"


def import_legacy_http_cache(conn: sqlite3.Connection) -> None:
    """Migrate legacy .http_cache/*.json into http_cache, then remove the dir."""
    if not LEGACY_CACHE_DIR.is_dir():
        return
    imported = 0
    for path in LEGACY_CACHE_DIR.glob("*.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT OR REPLACE INTO http_cache"
                " (key, method, url, status, response_body, stored_at)"
                " VALUES (?, NULL, NULL, ?, ?, ?)",
                (path.stem, entry["status"], base64.b64decode(entry["body"]), entry["stored_at"]),
            )
            imported += 1
        except (OSError, ValueError, KeyError, sqlite3.Error):
            continue  # unreadable/partial entry — same policy as the old reader
    conn.commit()
    shutil.rmtree(LEGACY_CACHE_DIR, ignore_errors=True)
    print(f"[db] imported {imported} legacy http cache entries", flush=True)