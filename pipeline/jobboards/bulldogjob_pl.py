"""bulldogjob.pl — GraphQL searchJobs listing.

Search URLs from config/search.txt use the board's path-segment grammar
(`/companies/jobs/s/city,Remote/skills,JavaScript/order,published,desc`).
Each `name,values` segment under `s/` translates to a key of the
`filters` object in the GraphQL `searchJobs` query — values are real,
URL-decoded strings ("Remote", "Kraków"). `order,…` (sort) and `page,N`
segments are not filters: the sort is pinned to PUBLISHED DESC and
pagination walks pages until the clean end signal (`nodes: []`).

The public GraphQL endpoint (POST https://bulldogjob.pl/graphql, no
auth) returns every JobOffer field per listing node — including
`publishedAt`, which the SSR listing payload lacks — so no per-offer
fetches are needed. See docs/hosts/bulldogjob.pl.md for verified recon:

* `language` must be passed as a `LocaleEnum!` variable — string
  literals in the query are rejected (`argumentLiteralsIncompatible`).
* `perPage` is silently capped at 50.
* A one-past-the-end page returns `nodes: []` (HTTP 200); probing far
  past the end returns HTTP 500, so never skip pages.
* The `Job` type exposes no renewal field (11 candidate names probed,
  all absent from the schema), so `renewed_at` is always None.
* `roles` are role-category labels, not technologies — excluded from
  the stack; `mainTechnology` is appended when non-null and new.
* the description mirrors the offer page's accordion sections —
  `details`, then `offer` + `benefits`, then `requirements` — under
  the site's localized fixed headings (see `_DESC_HEADINGS`); `offer`
  is nullable per node.
* pl/en duplicate listings of the same physical job (different ids,
  staggered `publishedAt`) are ACCEPTED as distinct offers by decision:
  dedup is by `job_id` within a single query only.
"""
from __future__ import annotations

import json
from typing import AsyncIterator
from urllib.parse import unquote, urlsplit

from . import http
from .base import JobBoard, JobOffer, parse_iso_datetime
from .searches import urls_for

GRAPHQL_URL = "https://bulldogjob.pl/graphql"
OFFER_URL = "https://bulldogjob.pl/companies/jobs/{job_id}"
PER_PAGE = 50  # server-side cap: larger perPage values are cut to 50

# The listing query the SSR pages run, callable directly. `filters` and
# `page` are interpolated server-grammar literals (filters values are
# real strings, JSON-escaped); `language` must stay a $l variable.
_SEARCH_JOBS_QUERY = """query($l: LocaleEnum!) {{
  searchJobs(country: "PL", filters: {filters_literal}, language: $l,
             order: {{direction: DESC, field: PUBLISHED}},
             page: {page}, perPage: {per_page}) {{
    totalCount
    nodes {{
      id
      position
      locale
      publishedAt
      endsAt
      technologyTags
      mainTechnology
      roles
      state
      details
      offer
      requirements
      benefits {{ name }}
      company {{ name }}
    }}
  }}
}}"""


def _filters_literal(filters: dict[str, list[str]]) -> str:
    """Render filters as a GraphQL input-object literal: keys are bare
    names (quoted keys are a syntax error), values are JSON strings
    (verified: ``"Krak\\u00f3w"`` escapes fine)."""
    parts = [f"{name}: {json.dumps(values)}" for name, values in filters.items()]
    return "{" + ", ".join(parts) + "}"


def _filters_from_url(url: str) -> dict[str, list[str]]:
    """Translate `/companies/jobs/s/…` filter segments to GraphQL filters.

    Path segments after `s/` are `name,values` (values comma-separated,
    possibly URL-encoded, e.g. `city,Krak%C3%B3w`). `order` (sort) and
    `page` (pagination state) segments are consumed by the query itself
    and never become filters.
    """
    parts = urlsplit(url).path.split("/")
    if "s" not in parts:
        return {}
    filters: dict[str, list[str]] = {}
    for segment in parts[parts.index("s") + 1 :]:
        name, _, values = segment.partition(",")
        name = unquote(name)
        if name in ("order", "page"):
            continue
        filters.setdefault(name, []).extend(
            unquote(value) for value in values.split(",") if value
        )
    return filters


class BulldogJob(JobBoard):
    name = "bulldogjob.pl"

    async def offers(self) -> AsyncIterator[JobOffer]:
        for url in urls_for(self.name):
            async for offer in self._offers_for_query(url):
                yield offer

    async def _offers_for_query(self, url: str) -> AsyncIterator[JobOffer]:
        filters = _filters_from_url(url)
        seen: set[str] = set()  # dedup by job_id within this query only
        page = 1
        while True:
            response = await http.http_post_json(
                GRAPHQL_URL,
                {
                    "query": _SEARCH_JOBS_QUERY.format(
                        filters_literal=_filters_literal(filters),
                        page=page,
                        per_page=PER_PAGE,
                    ),
                    "variables": {"l": "pl"},
                },
                ttl=http.LISTINGS_TTL,  # listing: fresh within the hour
            )
            search = response.get("data", {}).get("searchJobs")
            if search is None:
                raise RuntimeError(
                    f"bulldogjob.pl graphql error on page {page} "
                    f"of {url!r}: {response.get('errors')!r}"
                )
            nodes = search["nodes"]
            if not nodes:  # one-past-the-end page: clean empty set
                return
            for node in nodes:
                offer = self._offer_from_node(node)
                if offer.job_id in seen:
                    continue
                seen.add(offer.job_id)
                yield offer
            page += 1

    def _offer_from_node(self, node: dict) -> JobOffer:
        stack = list(node.get("technologyTags") or [])
        main_technology = node.get("mainTechnology")
        if main_technology and main_technology not in stack:
            stack.append(main_technology)
        published_at = node.get("publishedAt")
        return JobOffer(
            job_id=node["id"],
            jobboard_name=self.name,
            position_name=node.get("position") or "",
            company_name=(node.get("company") or {}).get("name") or "",
            url=OFFER_URL.format(job_id=node["id"]),
            published_at=(
                parse_iso_datetime(published_at) if published_at else None
            ),
            renewed_at=None,  # no renewal field exists on the Job type
            technology_stack=stack,
            description=self._description(node),
        )

    # Offer-page accordion section headings, localized per node locale —
    # fixed site chrome, live-verified 2026-12-06 (EN offer 270379, PL
    # offer 270380). Panels with no content are not rendered by the site.
    _DESC_HEADINGS = {
        "en": ("What you will do", "What we offer", "What we expect"),
        "pl": ("Co będziesz robić", "Co oferujemy", "Czego oczekujemy"),
    }

    def _description(self, node: dict) -> str:
        """Description mirroring the offer page's accordion sections:
        `details` under the what-you-will-do heading, the `offer` HTML
        field (nullable — the earlier recon saw it null; populated on
        e.g. 271572/270379) plus the `benefits` tag list under
        what-we-offer, and `requirements` under what-we-expect. Empty
        sections are skipped, like the site skips empty panels.
        recruitmentProcess/responsibilities (never populated) and
        consents (legal text) stay excluded."""
        headings = self._DESC_HEADINGS.get(
            node.get("locale"), self._DESC_HEADINGS["en"]
        )
        parts = []
        details = node.get("details") or ""
        if details:
            parts.append(f"<h2>{headings[0]}</h2>\n{details}")
        offer = node.get("offer") or ""
        benefits = [
            benefit.get("name")
            for benefit in (node.get("benefits") or [])
            if benefit.get("name")
        ]
        if offer or benefits:
            block = f"<h2>{headings[1]}</h2>"
            if offer:
                block += f"\n{offer}"
            if benefits:
                block += (
                    "\n<ul>"
                    + "".join(f"<li>{benefit}</li>" for benefit in benefits)
                    + "</ul>"
                )
            parts.append(block)
        requirements = node.get("requirements") or ""
        if requirements:
            parts.append(f"<h2>{headings[2]}</h2>\n{requirements}")
        return "\n".join(parts)