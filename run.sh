#!/usr/bin/env bash
# Wrapper: run jobsearch commands through uv, from any directory.
# Usage: ./run.sh               (pipeline, then TUI)
#        ./run.sh pipeline
#        ./run.sh tui
#        ./run.sh mcp          (MCP server over stdio, for editor agents)
#        ./run.sh cache-clear
set -euo pipefail
cd "$(dirname "$0")"
uv sync
if [[ $# -eq 0 ]]; then
    uv run cli pipeline
    exec uv run tui
fi
if [[ "${1:-}" == "tui" ]]; then
    shift
    exec uv run tui "$@"
fi
if [[ "${1:-}" == "mcp" ]]; then
    shift
    exec uv run jobsearch-mcp "$@"
fi
exec uv run cli "$@"
