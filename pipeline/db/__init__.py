"""SQLite persistence: one database, raw SQL, no ORM.

The database file is data/jobsearch.db (gitignored). Today it holds the
HTTP response cache; job offers and application status will arrive as
later migrations. ensure_db() is the single entry point: it opens the
database, creating and migrating it if needed. Schema access goes
through repositories in pipeline/db/repositories/.
"""
from pipeline.db.connection import DB_PATH, ensure_db
from pipeline.db.repositories import HttpCacheRepository

__all__ = ["DB_PATH", "HttpCacheRepository", "ensure_db"]