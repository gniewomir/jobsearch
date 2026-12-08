# app/mcp

* MCP server exposing stored offers to editor agents over stdio — launched via `jobsearch-mcp` or `./run.sh mcp`, registered project-locally in `.cursor/mcp.json` (ADR 0008)
* pure consumer of app/db (ADR 0003) — imports nothing from app/cli; same composition-root pattern as the tui (ADR 0007): `main()` ingests config once and passes `database_path` / `migrations_dir` through to `ensure_db()`
* stdout belongs to the MCP protocol — never import app/log (its console handler writes to stdout) and never print; diagnostics go to stderr via stdlib logging
* tools are thin: they map straight onto repository methods and re-serialize records; curation state lives in app/db, never here
* tools must stay async — the SDK runs sync tools in worker threads, but the sqlite connection is bound to its creating (event-loop) thread; async keeps database access single-threaded (ADR 0001 discipline)
* listings are compact summaries without descriptions; `get_offer` is the only tool serving a full record
