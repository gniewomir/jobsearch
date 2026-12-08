# app/config

* central configuration package — the only place that resolves config paths and parses config files (ADR 0006)
* `ensure_config()` is the only entry point: creates missing files from config/example/, then returns an immutable Config DTO
* imports nothing from its consumers (app/cli, app/tui, ...) — same discipline as app/db (ADR 0003)
* no caching — fresh DTO every call
