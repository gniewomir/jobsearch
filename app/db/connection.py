"""SQLite connection management.

ensure_db() is the only way the rest of the codebase opens the
database: it creates the file and applies pending migrations —
callers never check for existence themselves. Both paths arrive as
required parameters (ADR 0007): the composition root ingests
config.yaml (ADR 0006) and passes the database_path /
migrations_dir keys through; None keeps the package-anchored defaults
below. app/db itself stays free of app/config — it imports nothing
from it (ADR 0003 restored in full).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db.migrations import MIGRATIONS_DIR, apply_migrations

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "jobsearch.db"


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


def ensure_db(
    database_path: Path | None, migrations_dir: Path | None
) -> sqlite3.Connection:
    """Open the database, creating/migrating it when needed; idempotent.

    Both paths come from config.yaml's optional database_path /
    migrations_dir keys (ADR 0007), resolved by the caller — the
    composition root ingests config via ensure_config() (ADR 0006)
    and passes the keys through (ADR 0007). None means the
    package-anchored defaults above, so an unset key keeps the
    pre-ADR behaviour.

    The parameters are required on purpose: a call site that forgets
    them fails loudly (TypeError) instead of silently opening the
    default database — the split-brain guard for a configurable
    database file.
    """
    conn = connect(database_path or DB_PATH)
    apply_migrations(conn, migrations_dir or MIGRATIONS_DIR)
    return conn