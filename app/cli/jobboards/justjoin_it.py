"""justjoin.it job board — candidate-api listing, offset pagination.

Queries are generated from the canonical search config (ADR 0002):

    GET https://justjoin.it/api/candidate-api/offers
        ?city={City}&categories={category}&publishedSinceDays=N
        &experienceLevels=...&remoteWorkOptions=remote
        &sortBy=publishedAt&orderBy=descending&itemsCount=100&from={offset}

Two queries per technology when a city is configured: one city-scoped,
one remote-scoped; with the city unrestricted a single all-locations
query is sent instead. A config key left unset drops its facet from
the query (categories / experienceLevels — the all-filters-absent
baseline is live-verified in the host doc).
`publishedSinceDays` is widened (depth×2) because the API window keys
on first publication while the consumer filters on effective date.

Field mapping (verified 2026-12-04, see the host doc):
* `lastPublishedAt` is the *original first publication* (despite the
  name); `publishedAt` is the latest (re)publication bump.
* published_at <- lastPublishedAt; renewed_at <- publishedAt, but only
  when it differs from lastPublishedAt (fresh post => None).
* technology_stack <- names from requiredSkills + niceToHaveSkills
  where `group` is "tech_tools", "tech_skills" or null/missing.
"""
from __future__ import annotations

from typing import AsyncIterator
from urllib.parse import urlencode

from . import seniority as sen
from . import vocab
from .base import JobBoard, JobOffer, parse_iso_datetime
from .http import LISTINGS_TTL

_API_OFFERS = "https://justjoin.it/api/candidate-api/offers"
_OFFER_DETAIL_URL = "https://justjoin.it/api/candidate-api/offers/{slug}"
_OFFER_URL = "https://justjoin.it/job-offer/{slug}"
_PAGE_SIZE = 100


def _justjoin_published_since_days(days: int) -> int:
    """Widen justjoin's first-publication window so renewed-old offers
    the consumer accepts are not lost (ADR 0002). Cap at 90 (API max
    for the publishedSinceDays facet buckets; API accepts 1..90)."""
    return min(90, max(1, days * 2))

_STACK_GROUPS = frozenset({"tech_tools", "tech_skills", None})


def _query_string(params: dict[str, str | list[str]], offset: int) -> str:
    """Encode params plus the `from` offset. Repeatable list params
    (experienceLevels, remoteWorkOptions) become repeated keys."""
    pairs: list[tuple[str, str]] = []
    for key, value in {**params, "from": offset}.items():
        if isinstance(value, list):
            pairs.extend((key, item) for item in value)
        else:
            pairs.append((key, str(value)))
    return urlencode(pairs)


def _stack(offer: dict) -> list[str]:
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
    level = raw.get("experienceLevel")
    return JobOffer(
        job_id=str(raw.get("guid") or raw["slug"]),
        jobboard_name="justjoin.it",
        position_name=raw["title"],
        company_name=raw["companyName"],
        url=_OFFER_URL.format(slug=raw["slug"]),
        published_at=published_at,
        renewed_at=renewed_at,
        technology_stack=_stack(raw),
        seniority=sen.normalize_many([level] if level else []),
        description=body,
    )


class JustJoinIt(JobBoard):
    """Scrape justjoin.it via its candidate-api offers listing."""

    name = "justjoin.it"

    def __init__(self, search, http):
        super().__init__(search, http)
        self._bodies: dict[tuple[str, str], str] = {}

    async def _body(self, raw: dict) -> str:
        key = (raw.get("companyName") or "", raw.get("title") or "")
        body = self._bodies.get(key)
        if body is None:
            detail = await self.http.get_json(
                _OFFER_DETAIL_URL.format(slug=raw["slug"])
            )
            body = detail.get("body") or ""
            self._bodies[key] = body
        return body

    def _queries(self, cfg, board_vocab: vocab.BoardVocab) -> list[dict]:
        levels: list = []
        if cfg.seniority is not None:
            levels = sen.expand(list(cfg.seniority), sen.JUSTJOIN_VALUES)
            for value in sen.unmappable(list(cfg.seniority), sen.JUSTJOIN_VALUES):
                vocab.warn_skip(self.name, "seniority", value)
        published = str(_justjoin_published_since_days(cfg.depth_days))
        # Unrestricted technologies → one query without the categories facet.
        if cfg.technologies is None:
            categories: list[str | None] = [None]
        else:
            categories = []
            for tech in cfg.technologies:
                category = board_vocab.resolve_tech(tech)
                if category is None:
                    vocab.warn_skip(self.name, "technology", tech)
                    continue
                categories.append(category)
        out: list[dict] = []
        for category in categories:
            base = {
                "publishedSinceDays": published,
                "sortBy": "publishedAt",
                "orderBy": "descending",
                "itemsCount": str(_PAGE_SIZE),
            }
            if category is not None:
                base["categories"] = category
            if levels:
                base["experienceLevels"] = list(levels)
            # Unrestricted city → one all-locations query (no city /
            # remoteWorkOptions facets) — it already contains every
            # remote offer, so the city ∪ remote pair collapses.
            if cfg.city is None:
                out.append(dict(base))
                continue
            # city-scoped
            city_q = dict(base)
            city_q["city"] = cfg.city
            out.append(city_q)
            # remote-scoped
            remote_q = dict(base)
            remote_q["remoteWorkOptions"] = ["remote"]
            out.append(remote_q)
        return out

    async def offers(self) -> AsyncIterator[JobOffer]:
        cfg = self.search
        board_vocab = await vocab.for_host(self.name, self.http)
        for params in self._queries(cfg, board_vocab):
            offset = 0
            while True:
                data = (await self.http.get_json(
                    f"{_API_OFFERS}?{_query_string(params, offset)}",
                    ttl=LISTINGS_TTL,
                ))["data"]
                if not data:
                    break
                for raw in data:
                    yield _offer(raw, await self._body(raw))
                offset += len(data)
