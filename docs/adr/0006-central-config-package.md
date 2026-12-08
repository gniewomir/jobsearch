# ADR 0006: Central configuration package — one ingestion mechanism, immutable result

## Decisions

- configuration is ingested through one central mechanism: the app/config package,
  with `ensure_config()` as its single entry point (mirroring `ensure_db()`)
- `ensure_config()` is idempotent: a missing config file is created by copying the
  corresponding template from config/example/ (kept unrestricted, `depth_days: 1`)
  and a warning is emitted; existing files are never touched
- a malformed config file stays a fatal error — creation-if-missing only softens
  the missing case, never the invalid one
- the result is an immutable config DTO (frozen dataclasses, tuples), built fresh
  on every call — no caching
- consumers never resolve config paths or parse config files themselves; the package
  imports nothing from its consumers (ADR 0003 discipline)

## Why

- config access was smeared across jobboards (config.yaml loading), filter and
  scoring (keyword-file paths and parsing) and the pipeline — duplicated path
  resolution, two caching strategies and a circular-import workaround
- an immutable DTO is trivially injectable into specs/scorer and faked in tests,
  so configuration is easier to test and evolve at one place
- ADR 0002's absence-means-unrestricted semantics make a freshly created example
  config a safe no-op search rather than an opinionated one
