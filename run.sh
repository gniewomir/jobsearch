#!/usr/bin/env bash
# Wrapper: run the jobsearch pipeline through uv, from any directory.
# Usage: ./run.sh pipeline [DATE]
set -euo pipefail
cd "$(dirname "$0")"
uv sync
exec uv run jobsearch "$@"
