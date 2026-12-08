# app/db

* single sqlite database: data/jobsearch.db (gitignored) by default — the optional config.yaml keys `database_path` / `migrations_dir` (ADR 0007) repoint the file and the migrations directory
* shared persistence layer — imports nothing from its consumers (app/cli, app/tui, ...); conversions from consumer DTOs live in the consumers; app/config is not a consumer but a bottom-level shared package, which app/db does import for path resolution (ADR 0007)
* no ORM — raw SQL only, behind repository classes in app/db/repositories/
* `ensure_db()` (app/db) is the only entry point: opens the database, creating and migrating it when needed — it resolves both paths through `ensure_config()` (ADR 0006), so opening the database ingests config: missing config files are created from templates, a malformed config is fatal
* schema changes happen exclusively through forward-only migrations: a new `NNN_name.sql` file in app/db/migrations/ — never edit an already-applied migration, add a new one instead
* applied migration versions are tracked in the schema_migrations table; there are no down-migrations
