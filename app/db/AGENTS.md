# app/db

* single sqlite database: data/jobsearch.db (gitignored) by default — the optional config.yaml keys `database_path` / `migrations_dir` (ADR 0007) repoint the file and the migrations directory
* shared persistence layer — imports nothing from its consumers (app/cli, app/tui, ...); conversions from consumer DTOs live in the consumers; imports nothing from app/config either: `ensure_db()` takes the two paths as required parameters, passed by each composition root (ADR 0007, split-brain guard — a forgotten call site fails loudly, never silently opens the default database)
* no ORM — raw SQL only, behind repository classes in app/db/repositories/
* `ensure_db()` (app/db) is the only entry point: opens the database, creating and migrating it when needed
* schema changes happen exclusively through forward-only migrations: a new `NNN_name.sql` file in app/db/migrations/ — never edit an already-applied migration, add a new one instead
* applied migration versions are tracked in the schema_migrations table; there are no down-migrations
