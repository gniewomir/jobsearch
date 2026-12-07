# app/cli/db

* single sqlite database: data/jobsearch.db (gitignored)
* no ORM — raw SQL only, behind repository classes in app/cli/db/repositories/
* `ensure_db()` (app/cli/db) is the only entry point: opens the database, creating and migrating it when needed
* schema changes happen exclusively through forward-only migrations: a new `NNN_name.sql` file in app/cli/db/migrations/ — never edit an already-applied migration, add a new one instead
* applied migration versions are tracked in the schema_migrations table; there are no down-migrations
