# app/config

* central configuration package — the only place that resolves config paths and parses config files (ADR 0006)
* `ensure_config()` is the only entry point: creates missing files from config/example/, then returns an immutable Config DTO
* composition-root pattern (ADR 0007): each process entry point (cli pipeline_command, cli cache-clear, tui main) ingests config once via `ensure_config()` and injects the DTO into everything below — consumers down the stack never call `ensure_config()` themselves
* imports nothing from its consumers (app/cli, app/tui, ...) — same discipline as app/db (ADR 0003); nothing imports back into it, not even app/db (which takes its database paths as plain parameters)
* no caching — fresh DTO every call (and with ADR 0007, effectively one call per process)
