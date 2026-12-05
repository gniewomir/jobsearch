"""nofluffjobs.com — Angular SPA backed by a clean public JSON API.

Search URLs from config/search.txt are translated into the API's
`rawSearch` criteria string (the user-facing `?criteria=` param
URL-decodes into exactly that string, double-space separators and all)
and POSTed to /api/search/posting, paginating a 1-based `page` until
`page > totalPages` or an empty page. The listing payload carries all
date fields (`posted`/`renewed`, epoch ms) but only a 3-item tech
preview, so the full required+optional stack needs one detail fetch on
/api/posting/{url} per offer.

Pitfalls (docs/hosts/nofluffjobs.com.md):
* Unrecognized rawSearch keys are silently ignored — filters must be
  sanity-checked against totalCount (misspelled key ⇒ unfiltered hit
  count).
* `salaryCurrency=PLN&salaryPeriod=MONTH` query params are required
  (`MONTHLY` → 500, missing currency → 400); the search POST needs
  `Content-Type: application/postingSearch+json`.
* Identity comes from the listing `url` slug, NOT a slugified `id` —
  the two can differ (`frontend-developer-mindbox-Kraków` vs
  `frontend-developer-mindbox-krakow-9`, disambiguation suffix) and
  only the `url` slug resolves on the detail endpoint.
"""
from __future__ import annotations

import re
from typing import AsyncIterator
from urllib.parse import parse_qsl, urlsplit

from . import http
from .base import JobBoard, JobOffer, parse_epoch_ms
from .searches import urls_for

_API_URL = "https://nofluffjobs.com/api"
_SEARCH_URL = f"{_API_URL}/search/posting"
_PAGE_LIMIT = 30
# Path segments that are not city slugs: the `praca-zdalna` remote-work
# marker's city filter arrives via ?criteria= instead of the path.
_NON_CITY_SEGMENTS = {"praca-zdalna"}
# Leading path segment is the site language, not a filter.
_LANGUAGES = {"pl", "en", "de"}
_CITY_IN_CRITERIA = re.compile(r"(?:^|\s)city=")


class NoFluffJobs(JobBoard):
    """Scrape nofluffjobs.com via its public JSON search API."""

    name = "nofluffjobs.com"

    async def offers(self) -> AsyncIterator[JobOffer]:
        """Yield offers for each search URL, in config/search.txt order."""
        for url in urls_for(self.name):
            raw_search, sort = self._translate(url)
            async for offer in self._search(raw_search, sort):
                yield offer

    def _translate(self, url: str) -> tuple[str, str | None]:
        """Translate a search URL into (rawSearch, sort) for the API.

        URL grammar: /pl/{city}/{Tech}?sort=newest&criteria=... — the
        `criteria` param decodes verbatim into rawSearch components
        (possibly with double-space separators, preserved exactly); the
        path city is folded in as `city=...` too, except for the
        `praca-zdalna` marker or when `criteria` already carries a
        `city=` filter; the technology path segment maps to
        `requirement={Tech}`. Components are space-separated.
        """
        parts = urlsplit(url)
        segments = [s for s in parts.path.split("/") if s]
        if segments and segments[0] in _LANGUAGES:
            segments = segments[1:]
        query = dict(parse_qsl(parts.query))
        criteria = query.get("criteria", "")

        components = []
        if (
            len(segments) >= 2
            and segments[0] not in _NON_CITY_SEGMENTS
            and not _CITY_IN_CRITERIA.search(criteria)
        ):
            components.append(f"city={segments[0]}")
        if segments:
            components.append(f"requirement={segments[-1]}")
        if criteria:
            components.append(criteria)

        sort = query.get("sort", "").upper() or None
        return " ".join(components), sort

    async def _search(
        self, raw_search: str, sort: str | None
    ) -> AsyncIterator[JobOffer]:
        """POST rawSearch page by page until past totalPages / empty."""
        page = 1
        while True:
            params = (
                f"page={page}&limit={_PAGE_LIMIT}"
                "&salaryCurrency=PLN&salaryPeriod=MONTH"
            )
            if sort:
                params += f"&sort={sort}"
            data = await http.http_post_json(
                f"{_SEARCH_URL}?{params}",
                {"rawSearch": raw_search},
                headers={"Content-Type": "application/postingSearch+json"},
                ttl=http.LISTINGS_TTL,  # listing: fresh within the hour
            )
            postings = data.get("postings") or []
            for posting in postings:
                yield await self._offer(posting)
            if not postings or page >= data.get("totalPages", 0):
                return
            page += 1

    async def _offer(self, posting: dict) -> JobOffer:
        """Map a listing item to a JobOffer (one detail fetch for stack)."""
        slug = posting["url"]
        posted = posting["posted"]
        renewed = posting.get("renewed")
        return JobOffer(
            # `url` slug: stable identity AND the detail-fetch key —
            # a slugified `id` can differ and fail to resolve.
            job_id=slug,
            jobboard_name=self.name,
            position_name=posting["title"],
            company_name=posting["name"],
            url=f"https://nofluffjobs.com/pl/job/{slug}",
            published_at=parse_epoch_ms(posted),
            renewed_at=(
                parse_epoch_ms(renewed)
                if renewed and renewed != posted
                else None
            ),
            technology_stack=await self._stack(slug),
        )

    async def _stack(self, slug: str) -> list[str]:
        """Full required (musts) + optional (nices) technologies."""
        detail = await http.http_get_json(f"{_API_URL}/posting/{slug}")
        if detail.get("status") == "DOES_NOT_EXIST":
            raise ValueError(f"nofluffjobs.com: detail missing for {slug!r}")
        requirements = detail.get("requirements") or {}
        return (
            [must["value"] for must in requirements.get("musts") or []]
            + [nice["value"] for nice in requirements.get("nices") or []]
        )