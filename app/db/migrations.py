"""Simplistic forward-only migrations.

Each migration is a numbered .sql file in the migrations directory
(001_init.sql, 002_add_offers.sql, ...). Applied versions are recorded
in the schema_migrations table — never edit an already-applied migration,
add a new one instead. No down-migrations. A migration runs at most
once, in a single transaction (its SQL plus the version insert are
committed together or not at all).

The directory is the package's own migrations/ by default; config.yaml's
optional migrations_dir key (ADR 0007) can point elsewhere — ensure_db()
resolves it and config validates it exists.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

# app/db stays consumer-free (ADR 0003) and is also run by the TUI,
# so it deliberately uses plain stdlib logging and NOT the shared
# app/log package: calling get_logger there would attach the
# console handler and garble the Textual screen on TUI runs. Here,
# app/log (imported by the CLI) installs the root handler and
# renders these lines as '[db] applied migration ...'; without it
# (TUI runs) they stay silent.
logger = logging.getLogger("db")


def _discover(migrations_dir: Path) -> list[tuple[int, str, Path]]:
    """(version, name, path) per migration file; duplicate versions are fatal."""
    found: dict[int, tuple[str, Path]] = {}
    for path in sorted(migrations_dir.glob("*.sql")):
        version_s, _, name = path.stem.partition("_")
        try:
            version = int(version_s)
        except ValueError:
            raise RuntimeError(f"migration file must start with a number: {path}") from None
        if version in found:
            raise RuntimeError(f"duplicate migration version {version:03d}")
        found[version] = (name, path)
    return [(version, *found[version]) for version in sorted(found)]


def apply_migrations(
    conn: sqlite3.Connection, migrations_dir: Path = MIGRATIONS_DIR
) -> None:
    """Create schema_migrations and apply every pending migration in order.

    The directory defaults to the package's own migrations/; ensure_db()
    passes the config-resolved one (config.yaml migrations_dir, ADR 0007)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY,"
        " name TEXT NOT NULL,"
        " applied_at REAL NOT NULL)"
    )
    conn.commit()
    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    for version, name, path in _discover(migrations_dir):
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        # executescript() commits any open transaction before running,
        # so the transaction is spelled out inside the script itself.
        conn.executescript(
            "BEGIN;\n"
            f"{sql}\n"
            "INSERT INTO schema_migrations (version, name, applied_at)\n"
            f"VALUES ({version}, '{name}', {time.time()});\n"
            "COMMIT;"
        )
        logger.info(f"applied migration {version:03d}_{name}")