"""czyjesteldorado.pl — offer aggregator scraped straight from SSR pages.

No public JSON API exists: search pages are server-rendered Next.js
(App Router) documents whose whole result set — the per-job objects and
a pagination marker — lives inside `self.__next_f.push(...)` script
chunks (the RSC "flight" payload). Queries are generated from the
canonical search config (ADR 0002) as /search?tag[]=…&city[]=… /
workMode[]=remote URLs with exact facet values (always `[]`, exact
case) so the silent-ignore trap cannot trigger. A config key left
unset drops its facet param (the bare /search?postedWithin=…&sort=newest
is the site's unfiltered default); an unrestricted city collapses the
city/workMode pair into one all-locations URL.

The listing payload already carries everything needed per job — title,
company, keywords, `postedAt` epoch and the full description — so no
per-offer requests are made (one exception: enrichment-lag fallback to
/praca/<id>-<slug>). No renewal timestamp exists, so renewed_at is
always None. See docs/hosts/czyjesteldorado.pl.md.
"""
from __future__ import annotations

import json
import re
from typing import AsyncIterator
from urllib.parse import urlencode

from . import http
from app.config import ensure_config

from . import seniority as sen
from . import vocab
from .base import JobBoard, JobOffer, parse_epoch

# Script bodies: self.__next_f.push([<n>,"<escaped flight chunk>"]).
_FLIGHT_CHUNK_RE = re.compile(r"self\.__next_f\.push\((\[.*?\])\)</script>", re.S)
# Start of a job object inside the concatenated flight stream. Company
# and other embedded objects also open with {"id": but only jobs follow
# the numeric id with "uid".
_JOB_START_RE = re.compile(r'\{"id":\d+,"uid"')
# Flight T row carrying a chunked string: "<rowid>:T<hexbytecount>,<bytes>".
# Rowids and byte counts are hex and short; the 30-char window is the
# doc's verified recipe (docs/hosts/czyjesteldorado.pl.md).
_T_ROW_RE = re.compile(rb"([0-9a-f]+):T([0-9a-f]+),")
# A "$<hex>" string reference into the T rows (rowid length 1-6).
_TEXT_REF_RE = re.compile(r"\$[0-9a-f]{1,6}")
# Offer-page section cards, in the page's render order — fixed site
# chrome of the /praca pages, live-verified 2026-12-06 (Huzzle 490363,
# Astek 495327): Podsumowanie oferty -> Wymagania -> Obowiązki ->
# Benefity -> Inne informacje. `about` has no card on the page (no
# label exists — never populated in samples); kept defensively under
# the natural Polish heading right after the summary.
_DESC_CARDS = (
    ("summary", "Podsumowanie oferty"),
    ("about", "O firmie"),
    ("requirements", "Wymagania"),
    ("responsibilities", "Obowiązki"),
    ("benefits", "Benefity"),
    ("other", "Inne informacje"),
)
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


def _flight_texts(payload: str) -> dict[str, str]:
    """Collect the flight stream's T rows: rowid -> chunked text.

    T rows are byte-length delimited with no newline separator and the
    lengths are UTF-8 *byte* counts, so the scan works on bytes;
    slicing by code points would corrupt row boundaries. A rowid may
    repeat across rows — its pieces concatenate in order."""
    buf = payload.encode("utf-8")
    texts: dict[str, str] = {}
    i = 0
    while i < len(buf):
        match = _T_ROW_RE.match(buf[i : i + 30])
        if match:
            length = int(match.group(2), 16)
            # match.end() is an offset within the 30-byte slice — re-add
            # the base i for the absolute row position (the doc recipe's
            # buf[i+s : ...], i += s + ln; skipping the + i here makes
            # the cursor jump backwards into an infinite loop).
            start = i + match.end()
            rowid = match.group(1).decode()
            texts[rowid] = (
                texts.get(rowid, "") + buf[start : start + length].decode("utf-8")
            )
            i = start + length
            continue
        newline = buf.find(b"\n", i)
        i = newline + 1 if newline != -1 else len(buf)
    return texts


def _hydrate(value, texts: dict[str, str]):
    """Recursively replace "$<hex>" string references with their
    resolved T-row text (long description strings arrive as references)."""
    if isinstance(value, dict):
        return {key: _hydrate(item, texts) for key, item in value.items()}
    if isinstance(value, list):
        return [_hydrate(item, texts) for item in value]
    if (
        isinstance(value, str)
        and _TEXT_REF_RE.fullmatch(value)
        and value[1:] in texts
    ):
        return texts[value[1:]]
    return value


def _compose_description(description: dict) -> str:
    """Markdown description from a job's `description` sub-object.

    Mirrors the offer page's section cards: the site's card headings in
    the page's render order, markdown kept; null/""/whitespace-only
    sections are skipped; "" means enrichment lag (see _description)."""
    parts = []
    for field, heading in _DESC_CARDS:
        value = description.get(field)
        if isinstance(value, str) and value.strip():
            parts.append(f"## {heading}\n{value.strip()}")
    return "\n\n".join(parts)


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

    def _search_urls(self, cfg, board_vocab: vocab.BoardVocab) -> list[str]:
        levels: list = []
        if cfg.seniority is not None:
            levels = sen.expand(list(cfg.seniority), sen.ELDO_NFJ_VALUES)
            for value in sen.unmappable(list(cfg.seniority), sen.ELDO_NFJ_VALUES):
                vocab.warn_skip(self.name, "seniority", value)
        city: str | None = None
        if cfg.city is not None:
            city = board_vocab.resolve_city(cfg.city) or cfg.city
        depth = f"{cfg.depth_days}d"
        # Unrestricted technologies → one URL without the tag[] facet.
        if cfg.technologies is None:
            tags: list[str | None] = [None]
        else:
            tags = []
            for tech in cfg.technologies:
                tag = board_vocab.resolve_tech(tech)
                if tag is None:
                    vocab.warn_skip(self.name, "technology", tech)
                    continue
                tags.append(tag)
        out: list[str] = []
        for tag in tags:
            tag_params = [("tag[]", tag)] if tag is not None else []
            level_params = [("seniority[]", level) for level in levels]
            # Unrestricted city → a single all-locations URL (no city[] /
            # workMode[] facets — it already contains every remote offer).
            if city is None:
                out.append(
                    "https://czyjesteldorado.pl/search?"
                    + urlencode(
                        [
                            ("postedWithin", depth),
                            *tag_params,
                            ("sort", "newest"),
                            *level_params,
                        ],
                        safe="",
                    )
                )
                continue
            # city-scoped (any work mode)
            out.append(
                "https://czyjesteldorado.pl/search?"
                + urlencode(
                    [
                        ("postedWithin", depth),
                        *tag_params,
                        ("city[]", city),
                        ("sort", "newest"),
                        *level_params,
                    ],
                    safe="",
                )
            )
            # remote-scoped
            out.append(
                "https://czyjesteldorado.pl/search?"
                + urlencode(
                    [
                        ("postedWithin", depth),
                        *tag_params,
                        ("workMode[]", "remote"),
                        ("sort", "newest"),
                        *level_params,
                    ],
                    safe="",
                )
            )
        return out

    async def offers(self) -> AsyncIterator[JobOffer]:
        cfg = ensure_config().search
        board_vocab = await vocab.for_host(self.name)
        for search_url in self._search_urls(cfg, board_vocab):
            async for offer in self._offers_for_query(search_url):
                yield offer

    async def _offers_for_query(self, search_url: str) -> AsyncIterator[JobOffer]:
        page = 1
        while True:
            sep = "&" if "?" in search_url else "?"
            html = (await http.http_get(
                f"{search_url}{sep}page={page}", ttl=http.LISTINGS_TTL,
            )).decode("utf-8")
            payload = _flight_payload(html)
            jobs = _job_objects(payload)
            texts = _flight_texts(payload)
            for job in jobs:
                yield await self._offer(_hydrate(job, texts))
            next_page = _next_page(payload)
            if not jobs or next_page is None or next_page <= page:
                return
            page = next_page

    async def _offer(self, job: dict) -> JobOffer:
        company = job.get("company") or {}
        url = f"https://czyjesteldorado.pl/praca/{job['id']}-{job['slug']}"
        raw_level = job.get("seniority")
        levels = [raw_level] if isinstance(raw_level, str) else (raw_level or [])
        return JobOffer(
            job_id=str(job["id"]),
            jobboard_name=self.name,
            position_name=job["title"],
            company_name=company.get("name", ""),
            url=url,
            published_at=parse_epoch(job["postedAt"]),
            renewed_at=None,
            technology_stack=list(job.get("keywords") or []),
            seniority=sen.normalize_many(levels),
            description=await self._description(job, url),
        )

    async def _description(self, job: dict, url: str) -> str:
        """Listing description with an enrichment-lag fallback: ultra-fresh
        offers can briefly appear in the listing with empty description
        sections while their own /praca/<id>-<slug> page already carries
        the full text (byte-identical fields, same parser — see
        docs/hosts/czyjesteldorado.pl.md)."""
        text = _compose_description(job.get("description") or {})
        if text:
            return text
        html = (await http.http_get(url)).decode("utf-8")
        payload = _flight_payload(html)
        jobs = _job_objects(payload)
        if not jobs:
            return ""
        texts = _flight_texts(payload)
        return _compose_description(
            _hydrate(jobs[0], texts).get("description") or {}
        )