"""justjoin.it job board — candidate-api listing, offset pagination.

Search URLs follow the site grammar `/job-offers/{city}/{category}?published-date=7`
(see config/search.txt) and are translated into the plain JSON API the
frontend itself uses (docs/hosts/justjoin.it.md):

    GET https://justjoin.it/api/candidate-api/offers
        ?city={City}&categories={category}&publishedSinceDays=7
        &sortBy=publishedAt&orderBy=descending&itemsCount=100&from={offset}

Paginated by advancing `from` by len(data) until the page comes back
empty. Dates and skills are complete in the listing response, but the
description is not: each offer needs one detail fetch on
/api/candidate-api/offers/{slug} for `body` (the full description as
one HTML blob). Multilocation offers are N listing variants sharing
one body, so those fetches are deduped per run by (company, position).

Field mapping (verified 2026-12-04, see the host doc):
* `lastPublishedAt` is the *original first publication* (despite the
  name); `publishedAt` is the latest (re)publication bump.
* published_at <- lastPublishedAt; renewed_at <- publishedAt, but only
  when it differs from lastPublishedAt (fresh post => None).
* technology_stack <- names from requiredSkills + niceToHaveSkills
  where `group` is "tech_tools", "tech_skills" or null/missing (drop
  human_skills / languages / req_duties), deduped in order.

Pitfalls (all live-verified): unrecognized query params are silently
ignored (`limit`/`page`/`offset` etc. do nothing — only `from` moves
the window), the `city` param wants the display form ("Kraków", not
"krakow"), and `publishedSinceDays` filters on first publication, so
renewed old offers never sneak into the window.
"""
from __future__ import annotations

from typing import AsyncIterator
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

from .base import JobBoard, JobOffer, parse_iso_datetime
from .http import LISTINGS_TTL, http_get_json
from .searches import urls_for

_API_OFFERS = "https://justjoin.it/api/candidate-api/offers"
_OFFER_DETAIL_URL = "https://justjoin.it/api/candidate-api/offers/{slug}"
_OFFER_URL = "https://justjoin.it/job-offer/{slug}"
_PAGE_SIZE = 100

# URL path segment -> API city param (display form, per docs/hosts;
# live-verified to filter: Kraków javascript/7d = 22 vs 70 all-Poland —
# though the API proved accent-tolerant too, ascii "Krakow" also hits 22).
_CITY_SLUGS = {
    "krakow": "Kraków",
    "warszawa": "Warszawa",
    "wroclaw": "Wrocław",
    "gdansk": "Gdańsk",
    "gdynia": "Gdynia",
    "poznan": "Poznań",
    "katowice": "Katowice",
    "lodz": "Łódź",
    "lublin": "Lublin",
    "bydgoszcz": "Bydgoszcz",
    "szczecin": "Szczecin",
    "bialystok": "Białystok",
}

# Skill groups that count as technologies (None/missing = employer
# free-text entries; human_skills / languages / req_duties are dropped).
_STACK_GROUPS = frozenset({"tech_tools", "tech_skills", None})


def _city_param(slug: str) -> str | None:
    """Map the URL city segment to the API display form, or None for
    all-locations (no city param in the request)."""
    city = _CITY_SLUGS.get(unquote(slug).lower())
    if city is None and slug not in ("all-locations", "remote"):
        # Unknown city: keep the unfiltered search honest rather than
        # sending a param the API would silently ignore.
        raise ValueError(f"justjoin.it: unknown city slug: {slug!r}")
    return city


def _api_params(url: str) -> dict[str, str]:
    """Translate a `/job-offers/{city}/{category}?published-date=7`
    search URL into candidate-api query params."""
    parts = urlsplit(url)
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) != 3 or segments[0] != "job-offers":
        raise ValueError(f"justjoin.it: unsupported search URL: {url!r}")
    city = _city_param(segments[1])
    category = unquote(segments[2]).lower()

    published = parse_qs(parts.query).get("published-date", ["7"])[0]
    params = {
        "categories": category,
        "publishedSinceDays": published,
        "sortBy": "publishedAt",
        "orderBy": "descending",
        "itemsCount": str(_PAGE_SIZE),
    }
    if city:
        params["city"] = city
    return params


def _query_string(params: dict[str, str], offset: int) -> str:
    """Encode params plus the `from` offset (the API's only cursor).

    urlencode keeps the URL ASCII-safe — the city display form is not
    ascii ("Krak%C3%B3w")."""
    return urlencode({**params, "from": offset})


def _stack(offer: dict) -> list[str]:
    """Technology names from required + nice-to-have skills, filtered by
    group and deduped preserving first occurrence."""
    names: list[str] = []
    seen: set[str] = set()
    for skill in offer.get("requiredSkills", []) + offer.get(
        "niceToHaveSkills", []
    ):
        if skill.get("group", None) not in _STACK_GROUPS:
            continue
        name = skill.get("name")
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _offer(raw: dict, body: str) -> JobOffer:
    published_at = parse_iso_datetime(raw["lastPublishedAt"])
    renewed_at = None
    if raw["publishedAt"] != raw["lastPublishedAt"]:
        renewed_at = parse_iso_datetime(raw["publishedAt"])
    return JobOffer(
        # guid is the stable ID; slug is a readable fallback (canonical
        # for multilocation variants but otherwise derived from title).
        job_id=str(raw.get("guid") or raw["slug"]),
        jobboard_name="justjoin.it",
        position_name=raw["title"],
        company_name=raw["companyName"],
        url=_OFFER_URL.format(slug=raw["slug"]),
        published_at=published_at,
        renewed_at=renewed_at,
        technology_stack=_stack(raw),
        description=body,
    )


class JustJoinIt(JobBoard):
    """Scrape justjoin.it via its candidate-api offers listing."""

    name = "justjoin.it"

    def __init__(self):
        # multilocation variants share one byte-identical body — dedupe
        # their detail fetches within one run (docs/hosts/justjoin.it.md)
        self._bodies: dict[tuple[str, str], str] = {}

    async def _body(self, raw: dict) -> str:
        """Detail `body` — the full employer-written description as one
        HTML blob (the listing carries no description at all)."""
        key = (raw.get("companyName") or "", raw.get("title") or "")
        body = self._bodies.get(key)
        if body is None:
            detail = await http_get_json(
                _OFFER_DETAIL_URL.format(slug=raw["slug"])
            )
            body = detail.get("body") or ""
            self._bodies[key] = body
        return body

    async def offers(self) -> AsyncIterator[JobOffer]:
        for url in urls_for(self.name):
            params = _api_params(url)
            offset = 0
            while True:
                data = (await http_get_json(
                    f"{_API_OFFERS}?{_query_string(params, offset)}",
                    ttl=LISTINGS_TTL,  # listing: fresh within the hour
                ))["data"]
                if not data:
                    break
                for raw in data:
                    yield _offer(raw, await self._body(raw))
                offset += len(data)