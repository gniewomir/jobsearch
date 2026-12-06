"""SQLite persistence: one database, raw SQL, no ORM.

The database file is data/jobsearch.db (gitignored). It holds the
HTTP response cache and job offers; offer rows carry a user-curated
status ('found', 'shortlisted', 'rejected') that re-scrapes never
overwrite. ensure_db() is the single entry point: it opens the
database, creating and migrating it if needed. Schema access goes
through repositories in pipeline/db/repositories/.
"""
from pipeline.db.connection import DB_PATH, ensure_db
from pipeline.db.repositories import (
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