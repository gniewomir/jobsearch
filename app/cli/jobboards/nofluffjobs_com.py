"""nofluffjobs.com — Angular SPA backed by a clean public JSON API.

Queries are generated from the canonical search config (ADR 0002) as
`rawSearch` criteria strings POSTed to /api/search/posting:

    city=<slug> requirement=<Tech> seniority=mid,senior   (city query)
    city=remote requirement=<Tech> seniority=mid,senior   (remote query)

A config key left unset drops its criterion from the string (the
all-absent `rawSearch` "" is the site's default unfiltered search);
an unrestricted city collapses the city/remote pair into one
all-locations search.

`sort=NEWEST` orders by coalesce(renewed, posted); early termination
stops when that composite falls outside depth_days. The listing carries
dates but no description and only a 3-item tech preview, so stack +
description share one detail fetch on /api/posting/{url} per offer.

Pitfalls (docs/hosts/nofluffjobs.com.md):
* `salaryCurrency=PLN&salaryPeriod=MONTH` query params are required.
* Identity comes from the listing `url` slug, NOT a slugified `id`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import AsyncIterator

from . import http
from app.config import ensure_config

from . import seniority as sen
from . import vocab
from .base import JobBoard, JobOffer, parse_epoch_ms

_API_URL = "https://nofluffjobs.com/api"
_SEARCH_URL = f"{_API_URL}/search/posting"
_PAGE_LIMIT = 30


def _clean_list(items) -> list[str]:
    return [
        item.strip()
        for item in items or []
        if isinstance(item, str) and item.strip()
    ]


def _html_list(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


class NoFluffJobs(JobBoard):
    """Scrape nofluffjobs.com via its public JSON search API."""

    name = "nofluffjobs.com"

    def _raw_searches(self, cfg, board_vocab: vocab.BoardVocab) -> list[str]:
        levels: list = []
        if cfg.seniority is not None:
            levels = sen.expand(list(cfg.seniority), sen.ELDO_NFJ_VALUES)
            for value in sen.unmappable(list(cfg.seniority), sen.ELDO_NFJ_VALUES):
                vocab.warn_skip(self.name, "seniority", value)
        city_slug: str | None = None
        if cfg.city is not None:
            city_slug = board_vocab.resolve_city(cfg.city) or cfg.city.casefold()
            # Kraków → krakow style if the vocab returned a display name
            if " " not in city_slug and any(c.isupper() for c in city_slug):
                city_slug = (
                    city_slug.casefold()
                    .replace("ó", "o").replace("ń", "n").replace("ł", "l")
                    .replace("ś", "s").replace("ź", "z").replace("ż", "z")
                    .replace("ć", "c").replace("ą", "a").replace("ę", "e")
                )
        # Unrestricted technologies → one search without the requirement criterion.
        if cfg.technologies is None:
            requirements: list[str | None] = [None]
        else:
            requirements = []
            for tech in cfg.technologies:
                requirement = board_vocab.resolve_tech(tech)
                if requirement is None:
                    vocab.warn_skip(self.name, "technology", tech)
                    continue
                requirements.append(requirement)
        out: list[str] = []
        for requirement in requirements:
            parts_base: list[str] = []
            if requirement is not None:
                parts_base.append(f"requirement={requirement}")
            if levels:
                parts_base.append(f"seniority={','.join(levels)}")
            # Unrestricted city → one all-locations search (no city=
            # criterion — the site default covers remote offers too).
            if city_slug is None:
                out.append(" ".join(parts_base))
                continue
            out.append(" ".join([f"city={city_slug}", *parts_base]))
            out.append(" ".join(["city=remote", *parts_base]))
        return out

    async def offers(self) -> AsyncIterator[JobOffer]:
        cfg = ensure_config().search
        board_vocab = await vocab.for_host(self.name)
        cutoff = datetime.now(timezone.utc) - timedelta(days=cfg.depth_days)
        for raw_search in self._raw_searches(cfg, board_vocab):
            async for offer in self._search(raw_search, cutoff):
                yield offer

    async def _search(
        self, raw_search: str, cutoff: datetime
    ) -> AsyncIterator[JobOffer]:
        page = 1
        while True:
            params = (
                f"page={page}&limit={_PAGE_LIMIT}"
                "&salaryCurrency=PLN&salaryPeriod=MONTH&sort=NEWEST"
            )
            data = await http.http_post_json(
                f"{_SEARCH_URL}?{params}",
                {"rawSearch": raw_search},
                headers={"Content-Type": "application/postingSearch+json"},
                ttl=http.LISTINGS_TTL,
            )
            postings = data.get("postings") or []
            if not postings:
                return
            for posting in postings:
                posted = posting["posted"]
                renewed = posting.get("renewed")
                effective_ms = renewed if renewed else posted
                effective = parse_epoch_ms(effective_ms)
                if effective < cutoff:
                    return  # NEWEST-ordered: the rest are older
                yield await self._offer(posting)
            if page >= data.get("totalPages", 0):
                return
            page += 1

    async def _offer(self, posting: dict) -> JobOffer:
        slug = posting["url"]
        posted = posting["posted"]
        renewed = posting.get("renewed")
        detail = await self._detail(slug)
        raw_levels = posting.get("seniority") or []
        if isinstance(raw_levels, str):
            raw_levels = [raw_levels]
        return JobOffer(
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
            technology_stack=self._stack(detail),
            seniority=sen.normalize_many(raw_levels),
            description=self._description(detail),
        )

    @staticmethod
    async def _detail(slug: str) -> dict:
        detail = await http.http_get_json(f"{_API_URL}/posting/{slug}")
        if detail.get("status") == "DOES_NOT_EXIST":
            raise ValueError(f"nofluffjobs.com: detail missing for {slug!r}")
        return detail

    @staticmethod
    def _stack(detail: dict) -> list[str]:
        requirements = detail.get("requirements") or {}
        return (
            [must["value"] for must in requirements.get("musts") or []]
            + [nice["value"] for nice in requirements.get("nices") or []]
        )

    @staticmethod
    def _description(detail: dict) -> str:
        daily_tasks = _clean_list(
            (detail.get("specs") or {}).get("dailyTasks")
        )
        perks = _clean_list((detail.get("benefits") or {}).get("officePerks"))
        benefits = _clean_list((detail.get("benefits") or {}).get("benefits"))
        methodology = [
            entry
            for entry in detail.get("methodology") or []
            if isinstance(entry, dict) and entry.get("name")
        ]
        parts = []
        requirements = (detail.get("requirements") or {}).get("description")
        if requirements:
            parts.append(f"<h2>Opis wymagań</h2>\n{requirements}")
        if daily_tasks:
            parts.append(
                "<h2>Zakres obowiązków</h2>\n" + _html_list(daily_tasks)
            )
        main = (detail.get("details") or {}).get("description")
        if main:
            parts.append(f"<h2>Opis oferty</h2>\n{main}")
        if methodology:
            items = []
            for entry in methodology:
                values = ", ".join(v for v in entry.get("values") or [] if v)
                items.append(
                    entry["name"] + f": {values}" if values else entry["name"]
                )
            parts.append("<h2>Metodologia</h2>\n" + _html_list(items))
        if perks:
            parts.append("<h2>Udogodnienia w biurze</h2>\n" + _html_list(perks))
        if benefits:
            parts.append("<h2>Benefity</h2>\n" + _html_list(benefits))
        return "\n".join(parts)
