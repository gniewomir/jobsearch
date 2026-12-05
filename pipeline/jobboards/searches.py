"""Search-query configuration — config/search.txt is the single source
of truth for what each board scrapes.

The file holds the user's search URLs, one per line (# comments and
blank lines ignored; see config/AGENTS.md). This module only reads and
groups them by host; translating a URL into API queries is each board
module's job, because the URL grammar is board-specific. A board whose
host has no URLs in the file simply yields no offers.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

SEARCH_TXT = Path(__file__).resolve().parent.parent.parent / "config" / "search.txt"


def urls_for(host: str) -> list[str]:
    """All search URLs registered for `host`, in file order.

    A line that is not a URL is a fatal syntax error (config/AGENTS.md).
    """
    if not SEARCH_TXT.is_file():
        raise FileNotFoundError(f"missing search config: {SEARCH_TXT}")
    urls = []
    for lineno, raw in enumerate(
        SEARCH_TXT.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = urlsplit(line)
        if not parts.scheme or not parts.netloc:
            raise ValueError(f"{SEARCH_TXT.name}:{lineno}: not a URL: {line!r}")
        if parts.hostname == host:
            urls.append(line)
    return urls