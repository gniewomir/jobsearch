"""SQLite persistence: one database, raw SQL, no ORM.

The database file is data/jobsearch.db (gitignored) by default; the
optional config.yaml keys database_path / migrations_dir (ADR 0007)
repoint it and the migrations directory, resolved through
ensure_config() inside ensure_db(). It holds the
HTTP response cache and job offers; offer rows carry a user-curated
status ('found', 'shortlisted', 'applied', 'rejected') that re-scrapes never
overwrite. ensure_db() is the single entry point: it opens the
database, creating and migrating it if needed. Schema access goes
through repositories in app/db/repositories/.

The package is shared (cli pipeline, tui, ...): it imports nothing
from its consumers — conversions from pipeline DTOs live in the
consumers, never here (ADR 0003). app/config is not a consumer but a
bottom-level shared package, which app/db does import for path
resolution (ADR 0007).
"""
from app.db.connection import DB_PATH, ensure_db
from app.db.repositories import (
    HttpCacheRepository,
    OfferRecord,
    OfferRepository,
    OfferStatus,
)

__all__ = [
    "DB_PATH",
    "HttpCacheRepository",
    "OfferRecord",
    "OfferRepository",
    "OfferStatus",
    "ensure_db",
]