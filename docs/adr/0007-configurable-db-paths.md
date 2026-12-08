# ADR 0007: Configurable database and migrations paths

## Decisions

- config.yaml gains two optional infrastructure keys: `database_path` (sqlite
  database file) and `migrations_dir` (directory holding the forward-only
  migrations). They are not search dimensions (ADR 0002): the criterion
  semantics "absent = unrestricted" do not apply — an absent key means the
  package default
- the defaults keep the pre-ADR behaviour and stay package-anchored in app/db
  (`DB_PATH` = data/jobsearch.db, `MIGRATIONS_DIR` = app/db/migrations), so
  app/config stays free of db layout knowledge and an unset key is a no-op
- app/config validates and resolves both keys (non-empty path strings,
  relative paths anchored to the project root); a `database_path` naming an
  existing directory is fatal, and a set `migrations_dir` must be an existing
  directory — fail fast on typos, because a silently empty migration set
  would produce an unmigrated database
- app/db resolves both paths through `ensure_config()` (ADR 0006) inside
  `ensure_db()`. app/config is a bottom-level shared package, not a consumer,
  so the one-way dependency discipline holds (ADR 0003): app/db still imports
  nothing from app/cli, app/tui, ... and app/config imports nothing from
  app/db
- consequence: opening the database now ingests configuration — missing config
  files are created from templates, a malformed config is fatal (ADR 0006) —
  so the tui and the lazily-opened http cache honor the same keys the cli
  pipeline does

## Why

- a configured database path must reach every db opener — the cli pipeline, the
  tui and the lazily-opened http cache; threading path parameters through call
  sites would invite a missed site and a split-brain database (cache in one
  file, offers in another), while one resolution point (`ensure_config()`, the
  only sanctioned config entry) guarantees a single database file
  process-wide
- defaults living in app/db keep the change zero-impact for absent keys and
  leave app/config a pure resolver: it knows the project root, not db internals
