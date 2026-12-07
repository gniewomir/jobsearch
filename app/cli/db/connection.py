"""SQLite connection management.

ensure_db() is the only way the rest of the codebase opens the
database: it creates the file and applies pending migrations —
callers never check for existence themselves.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app.cli.db.migrations import apply_migrations

DB_PATH = Path(__file__).resolve().parents[3] / "data" / "jobsearch.db"


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database, creating parent dirs; concurrency-safe pragmas.

    timeout: concurrent runs wait out each other's writes instead of
    failing immediately. WAL lets a reader proceed while a write is
    in flight."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5.0)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def ensure_db() -> sqlite3.Connection:
    """Open the database, creating/migrating it when needed; idempotent."""
    conn = connect()
    apply_migrations(conn)
    return conn