"""SQLite connection management.

ensure_db() is the only way the rest of the codebase opens the
database: it resolves the database file and the migrations directory
from config.yaml (optional keys database_path / migrations_dir,
defaults DB_PATH / MIGRATIONS_DIR — ADR 0007), creates the file and
applies pending migrations — callers never check for existence
themselves.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app.config import ensure_config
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


def ensure_db() -> sqlite3.Connection:
    """Open the database, creating/migrating it when needed; idempotent.

    Both paths come from config.yaml (ADR 0007), resolved through
    ensure_config() — the single resolution point (ADR 0006), so every
    consumer (cli pipeline, tui, http cache) opens the same database
    even when the keys are set. Unset keys mean the package-anchored
    defaults above. Going through ensure_config() also means opening
    the database ingests config: missing files are created from
    templates, a malformed config is fatal.

    app/config is a bottom-level shared package, not a consumer —
    app/db still imports nothing from app/cli, app/tui, ... (ADR 0003),
    and app/config imports nothing from app/db.
    """
    search = ensure_config().search
    conn = connect(search.database_path or DB_PATH)
    apply_migrations(conn, search.migrations_dir or MIGRATIONS_DIR)
    return conn