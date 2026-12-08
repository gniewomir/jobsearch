# ADR 0007: Constructor-injected configuration and configurable database paths

## Decisions

- configuration is ingested once per process, at its entry points (the cli
  commands, the tui), and the resulting immutable DTO is injected into
  everything below — consumers down the stack never ingest it themselves
- consumers take their configuration through required constructor parameters,
  with no self-resolution fallbacks — specification objects, the score
  calculator and board modules alike
- config.yaml gains two optional infrastructure keys: database_path (the
  sqlite database file) and migrations_dir (the directory holding the
  forward-only migrations). They are not search dimensions (ADR 0002) — an
  absent key means the package default, never "unrestricted"; a configured
  migrations directory that does not exist is fatal
- the config package stays a pure resolver — it knows the project root, not
  persistence internals, so the defaults live in the package they describe

## Why

- the primary driver: schema migrations can be exercised end-to-end without
  risking real data — point the two keys at a throwaway location (a copy of
  the real database, or a fresh file) and migrate there, leaving the real
  database untouched; the same injection builds the whole object graph in
  tests against a disposable configuration, with no monkeypatching
- one immutable snapshot per run: configuration is parsed once instead of
  redundantly at many call sites, and a config edit mid-run can no longer
  half-apply (previously boards could scrape under different settings than
  the filters and the re-score pass used)
