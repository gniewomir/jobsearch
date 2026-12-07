#!/usr/bin/env bash
# Wrapper: run jobsearch commands through uv, from any directory.
# Usage: ./run.sh pipeline [DATE]
#        ./run.sh tui
#        ./run.sh cache-clear
set -euo pipefail
cd "$(dirname "$0")"
uv sync
if [[ "${1:-}" == "tui" ]]; then
  shift
  exec uv run jobsearch-tui "$@"
fi
exec uv run jobsearch "$@"
