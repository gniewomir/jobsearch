"""czyjesteldorado.pl — offer aggregator scraped straight from SSR pages.

No public JSON API exists: search pages are server-rendered Next.js
(App Router) documents whose whole result set — the per-job objects and
a pagination marker — lives inside `self.__next_f.push(...)` script
chunks (the RSC "flight" payload). Concatenating the chunks' string
arguments reconstructs the flight stream; each job is then located by
its `{"id":<digits>,"uid"` prologue, cut out with a brace-depth scan and
json-decoded individually (verified approach, docs/hosts/czyjesteldorado.pl.md).

The listing payload already carries everything needed per job — title,
company, keywords, `postedAt` epoch and the full description — so no
per-offer requests are made. Canonical offer URLs are the on-site
`/praca/<id>-<slug>` pages; the `/redirect/<uid>` interstitial is
affiliate-billed (CPC) and rate-limited and is never touched. No renewal
timestamp exists anywhere in the payload, so renewed_at is always None.
"""
from __future__ import annotations

import json
import re
from typing import AsyncIterator

from . import http
from .base import JobBoard, JobOffer, parse_epoch
from .searches import urls_for

# Script bodies: self.__next_f.push([<n>,"<escaped flight chunk>"]).
_FLIGHT_CHUNK_RE = re.compile(r"self\.__next_f\.push\((\[.*?\])\)</script>", re.S)
# Start of a job object inside the concatenated flight stream. Company
# and other embedded objects also open with {"id": but only jobs follow
# the numeric id with "uid".
_JOB_START_RE = re.compile(r'\{"id":\d+,"uid"')
# Pagination marker in the trailing search-state object:
# "nextPage":<next page number>|null.
_NEXT_PAGE_RE = re.compile(r'"nextPage":(\d+|null)')
# Sanity cap for one job object's serialized span (largest observed is
# a few tens of KB); only guards against a runaway brace scan.
_MAX_JOB_SPAN = 200_000


def _flight_payload(html: str) -> str:
    """Reconstruct the RSC flight stream from the __next_f push chunks."""
    chunks = []
    for match in _FLIGHT_CHUNK_RE.finditer(html):
        chunk = json.loads(match.group(1))
        if len(chunk) > 1 and isinstance(chunk[1], str):
            chunks.append(chunk[1])
    return "".join(chunks)


def _match_braces_naive(payload: str, start: int) -> int | None:
    """Slice end (exclusive) of the object opening at `start` (depth
    counter).

    Ignores braces inside string values; sufficient for live payloads
    (verified), and a mis-cut always fails json.loads, after which the
    string-aware scan below recovers.
    """
    depth = 0
    for i in range(start, min(start + _MAX_JOB_SPAN, len(payload))):
        ch = payload[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def _match_braces_strict(payload: str, start: int) -> int | None:
    """Escape-aware variant of _match_braces_naive, for text fields that
    contain unbalanced braces."""
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(payload)):
        ch = payload[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def _job_objects(payload: str) -> list[dict]:
    """Decode every job object embedded in the flight stream.

    The stream is one long JSON-ish string, so jobs are cut out of it
    one by one. Matches nested inside an already-cut object (e.g. a
    job's `duplicates`) are skipped.
    """
    jobs = []
    span_end = -1
    for match in _JOB_START_RE.finditer(payload):
        start = match.start()
        if start <= span_end:
            continue
        end = _match_braces_naive(payload, start)
        try:
            jobs.append(json.loads(payload[start:end]))
        except (json.JSONDecodeError, TypeError):
            end = _match_braces_strict(payload, start)
            if end is None:
                raise ValueError(f"unterminated job object at offset {start}")
            jobs.append(json.loads(payload[start:end]))
        span_end = end
    return jobs


def _next_page(payload: str) -> int | None:
    """Next page number from the trailing search-state object, or None
    on the last page (or when a too-high page returns no jobs)."""
    match = _NEXT_PAGE_RE.search(payload)
    if match is None or match.group(1) == "null":
        return None
    return int(match.group(1))


class CzyJestEldorado(JobBoard):
    """Scrape czyjesteldorado.pl search pages directly (SSR HTML)."""

    name = "czyjesteldorado.pl"

    async def offers(self) -> AsyncIterator[JobOffer]:
        for search_url in urls_for(self.name):
            async for offer in self._offers_for_query(search_url):
                yield offer

    async def _offers_for_query(self, search_url: str) -> AsyncIterator[JobOffer]:
        page = 1
        while True:
            html = (await http.http_get(
                f"{search_url}&page={page}", ttl=http.LISTINGS_TTL,
            )).decode("utf-8")  # listing: fresh within the hour
            payload = _flight_payload(html)
            jobs = _job_objects(payload)
            for job in jobs:
                yield self._offer(job)
            next_page = _next_page(payload)
            # 0 jobs or nextPage:null both mean the query is exhausted;
            # a too-high page is HTTP 200 with 0 jobs, so overfetching is
            # harmless — but never loop on a bogus marker.
            if not jobs or next_page is None or next_page <= page:
                return
            page = next_page

    def _offer(self, job: dict) -> JobOffer:
        company = job.get("company") or {}
        return JobOffer(
            job_id=str(job["id"]),
            jobboard_name=self.name,
            position_name=job["title"],
            company_name=company.get("name", ""),
            # canonical on-site page — never the affiliate /redirect/<uid>
            url=f"https://czyjesteldorado.pl/praca/{job['id']}-{job['slug']}",
            published_at=parse_epoch(job["postedAt"]),
            renewed_at=None,  # no renewal timestamp exists in the payload
            technology_stack=list(job.get("keywords") or []),
        )