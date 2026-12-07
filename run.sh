#!/usr/bin/env bash
# Wrapper: run jobsearch commands through uv, from any directory.
# Usage: ./run.sh               (pipeline, then TUI)
#        ./run.sh pipeline
#        ./run.sh tui
#        ./run.sh cache-clear
set -euo pipefail
cd "$(dirname "$0")"
uv sync
if [[ $# -eq 0 ]]; then
    uv run jobsearch pipeline
    exec uv run jobsearch-tui
fi
if [[ "${1:-}" == "tui" ]]; then
    10|  shift
  exec uv run jobsearch-tui "$@"
fi
exec uv run jobsearch "$@"
