"""bulldogjob.pl — GraphQL searchJobs listing.

Queries are generated from the canonical search config (ADR 0002):

    filters: {city: ["Kraków"], skills: ["JavaScript"], experienceLevel: [...]}
    filters: {city: ["Remote"], skills: ["JavaScript"], experienceLevel: [...]}

A config key left unset drops its filter key (an empty filters object
is the board's unfiltered default); an unrestricted city collapses
the city/Remote pair into one all-locations filter.

The public GraphQL endpoint returns every JobOffer field per listing
node — including publishedAt and description — so no per-offer fetches
are needed. See docs/hosts/bulldogjob.pl.md.
"""
from __future__ import annotations

import json
from typing import AsyncIterator

from . import http
from app.config import ensure_config

from . import seniority as sen
from . import vocab
from .base import JobBoard, JobOffer, parse_iso_datetime

GRAPHQL_URL = "https://bulldogjob.pl/graphql"
OFFER_URL = "https://bulldogjob.pl/companies/jobs/{job_id}"
PER_PAGE = 50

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
      experienceLevel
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
    parts = [f"{name}: {json.dumps(values)}" for name, values in filters.items()]
    return "{" + ", ".join(parts) + "}"


class BulldogJob(JobBoard):
    name = "bulldogjob.pl"

    def _filters(self, cfg, board_vocab: vocab.BoardVocab) -> list[dict[str, list[str]]]:
        levels: list = []
        if cfg.seniority is not None:
            levels = sen.expand(list(cfg.seniority), sen.BULLDOG_VALUES)
            for value in sen.unmappable(list(cfg.seniority), sen.BULLDOG_VALUES):
                vocab.warn_skip(self.name, "seniority", value)
        city: str | None = None
        if cfg.city is not None:
            city = board_vocab.resolve_city(cfg.city) or cfg.city
        # Unrestricted technologies → one filter without the skills key.
        if cfg.technologies is None:
            skills: list[str | None] = [None]
        else:
            skills = []
            for tech in cfg.technologies:
                skill = board_vocab.resolve_tech(tech)
                if skill is None and board_vocab.technologies:
                    vocab.warn_skip(self.name, "technology", tech)
                    continue
                skills.append(skill or tech)
        out: list[dict[str, list[str]]] = []
        for skill in skills:
            base: dict[str, list[str]] = {}
            if skill is not None:
                base["skills"] = [skill]
            if levels:
                base["experienceLevel"] = list(levels)
            # Unrestricted city → one all-locations filter (no city key —
            # every city set already contains the Remote offers, see the
            # host doc's city-multi-value oddity).
            if city is None:
                out.append(dict(base))
                continue
            out.append({**base, "city": [city]})
            out.append({**base, "city": ["Remote"]})
        return out

    async def offers(self) -> AsyncIterator[JobOffer]:
        cfg = ensure_config().search
        board_vocab = await vocab.for_host(self.name)
        for filters in self._filters(cfg, board_vocab):
            async for offer in self._offers_for_query(filters):
                yield offer

    async def _offers_for_query(
        self, filters: dict[str, list[str]]
    ) -> AsyncIterator[JobOffer]:
        seen: set[str] = set()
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
                ttl=http.LISTINGS_TTL,
            )
            search = response.get("data", {}).get("searchJobs")
            if search is None:
                raise RuntimeError(
                    f"bulldogjob.pl graphql error on page {page}: "
                    f"{response.get('errors')!r}"
                )
            nodes = search["nodes"]
            if not nodes:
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
        level = node.get("experienceLevel")
        return JobOffer(
            job_id=node["id"],
            jobboard_name=self.name,
            position_name=node.get("position") or "",
            company_name=(node.get("company") or {}).get("name") or "",
            url=OFFER_URL.format(job_id=node["id"]),
            published_at=(
                parse_iso_datetime(published_at) if published_at else None
            ),
            renewed_at=None,
            technology_stack=stack,
            seniority=sen.normalize_many([level] if level else []),
            description=self._description(node),
        )

    _DESC_HEADINGS = {
        "en": ("What you will do", "What we offer", "What we expect"),
        "pl": ("Co będziesz robić", "Co oferujemy", "Czego oczekujemy"),
    }

    def _description(self, node: dict) -> str:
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
