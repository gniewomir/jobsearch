"""theprotocol.it — Grupa Pracuj's tech job board.

The public site sits behind a Cloudflare JS challenge, but the real
backend lives on the unchallenged `apus-api.theprotocol.it` host
(see docs/hosts/theprotocol.it.md):

* listings come from `POST /offers/_search?pageNumber=N&pageSize=50`
  with a JSON filter body generated from the canonical search config
  (ADR 0002: city query + remote query per technology; a config key
  left unset drops its facet — empty arrays mean "no filter");
* the POST is antiforgery-gated: a `GET /csrf-token` hands out the
  `_stemantiforgery` + `XSRF-TOKEN` cookies that must accompany every
  search request (401 without them);
* full technology stacks (expected + optional), the renewal date and
  the description are listing-insufficient, so each offer gets a
  cookie-less `GET /offers/{id}` detail fetch.
"""
from __future__ import annotations

import json
from html import escape
from urllib.parse import unquote

import httpx

from . import http
from app.config import ensure_config

from . import seniority as sen
from . import vocab
from .base import JobBoard, JobOffer, parse_iso_datetime, render_section_model

API_BASE = "https://apus-api.theprotocol.it"
SEARCH_URL = API_BASE + "/offers/_search"
CSRF_URL = API_BASE + "/csrf-token"
OFFER_URL_TEMPLATE = API_BASE + "/offers/{}"
SITE_URL_TEMPLATE = "https://theprotocol.it/szczegoly/praca/{}"

PAGE_SIZE = 50

# Explicit order for KNOWN description sections — textSections array
# order is not stable across offers, so known types are sorted into
# this sequence; any other non-skipped type is appended after them.
_DESC_SECTION_ORDER = (
    "about-project",
    "responsibilities",
    "requirements-expected",
    "requirements-optional",
    "offered",
    "benefits",
    "about-us",
    "about-us-description",
    "development-practices",
)
_DESC_SKIP_TYPES = frozenset({"recruitment-stages", "about-us-gallery"})
_DESC_PAGE_ORDER = (
    "requirements",
    "responsibilities",
    "about-project",
    "work-organization",
    "development-practices",
    "additional-module",
    "offered",
    "training-space",
    "benefits",
    "work-time",
    "about-hr-consulting-agency-client",
    "about-us",
    "about-us-extended",
)


def _empty_body() -> dict:
    return {
        "typesOfContractIds": [],
        "positionLevelIds": [],
        "cities": [],
        "workModeCodes": [],
        "onlyWithProjectDescription": False,
        "expectedTechnologies": [],
        "niceToHaveTechnologies": [],
        "excludedTechnologies": [],
        "regionsOfWorld": [],
        "keywords": [],
        "specializationsCodes": [],
        "isSupportingUkraine": False,
        "fromExternalLocations": False,
    }


class TheProtocolIt(JobBoard):
    name = "theprotocol.it"

    def __init__(self):
        self._cookie: str | None = None
        self._xsrf_token: str | None = None

    async def _refresh_csrf(self) -> None:
        """GET /csrf-token and remember the antiforgery pair."""
        _, headers = await http.http_get_with_headers(CSRF_URL)
        cookies = {}
        for set_cookie in headers.get_list("Set-Cookie"):
            first = set_cookie.split(";", 1)[0]
            if "=" in first:
                cookie_name, value = first.split("=", 1)
                cookies[cookie_name.strip()] = unquote(value.strip())
        self._cookie = (
            f"_stemantiforgery={cookies['_stemantiforgery']}; "
            f"XSRF-TOKEN={cookies['XSRF-TOKEN']}"
        )
        self._xsrf_token = cookies["XSRF-TOKEN"]

    def _search_headers(self) -> dict:
        return {"Cookie": self._cookie, "X-XSRF-TOKEN": self._xsrf_token}

    def _bodies(self, cfg, board_vocab: vocab.BoardVocab) -> list[dict]:
        """Query bodies — city + remote per resolvable technology; an
        unrestricted config dimension drops its facet (empty arrays
        mean "no filter" on this API)."""
        level_ids: list = []
        if cfg.seniority is not None:
            level_ids = sen.expand(list(cfg.seniority), sen.THEPROTOCOL_IDS)
            for value in sen.unmappable(list(cfg.seniority), sen.THEPROTOCOL_IDS):
                vocab.warn_skip(self.name, "seniority", value)
        # Unrestricted technologies → one body without the technology facet.
        if cfg.technologies is None:
            resolved_techs: list[str | None] = [None]
        else:
            resolved_techs = []
            for tech in cfg.technologies:
                resolved = board_vocab.resolve_tech(tech)
                if resolved is None:
                    vocab.warn_skip(self.name, "technology", tech)
                    continue
                resolved_techs.append(resolved)
        # Unrestricted city → a single all-locations body (no cities /
        # workModeCodes facets — it already contains every remote offer).
        if cfg.city is None:
            scopes = ("all",)
            city_value: str | None = None
        else:
            scopes = ("city", "remote")
            city = board_vocab.resolve_city(cfg.city) or cfg.city
            # API accepts urlName or display name; prefer lowercase urlName.
            city_value = city.casefold().replace("ó", "o").replace("ń", "n")
            city_value = (
                city_value.replace("ł", "l").replace("ś", "s")
                .replace("ź", "z").replace("ż", "z").replace("ć", "c").replace("ą", "a").replace("ę", "e")
            )
        bodies: list[dict] = []
        for resolved in resolved_techs:
            for scope in scopes:
                body = _empty_body()
                if resolved is not None:
                    body["expectedTechnologies"] = [resolved]
                body["positionLevelIds"] = list(level_ids)
                if scope == "city":
                    body["cities"] = [city_value]
                elif scope == "remote":
                    body["workModeCodes"] = ["home-office"]
                bodies.append(body)
        return bodies

    async def _search_page(self, body: dict, page_number: int) -> dict:
        url = f"{SEARCH_URL}?pageNumber={page_number}&pageSize={PAGE_SIZE}"
        if self._cookie is None:
            await self._refresh_csrf()
        try:
            return await http.http_post_json(
                url, body, headers=self._search_headers(),
                ttl=http.LISTINGS_TTL,
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 401:
                raise
            await self._refresh_csrf()
            return await http.http_post_json(
                url, body, headers=self._search_headers(),
                ttl=http.LISTINGS_TTL,
            )

    @staticmethod
    async def _offer_detail(offer_id: str) -> dict:
        url = OFFER_URL_TEMPLATE.format(offer_id)
        try:
            return await http.http_get_json(url)
        except httpx.HTTPStatusError as exc:
            if (
                exc.response.status_code != 403
                or b"error code: 1010" not in exc.response.content
            ):
                raise
            return await http.cffi_get_json(url)

    async def offers(self):
        cfg = ensure_config().search
        board_vocab = await vocab.for_host(self.name)
        for body in self._bodies(cfg, board_vocab):
            page_number = 1
            while True:
                page = await self._search_page(body, page_number)
                page_offers = page.get("offers") or []
                if not page_offers:
                    break
                for listing in page_offers:
                    yield await self._to_job_offer(listing)
                if page_number >= (page.get("page") or {}).get("count", 0):
                    break
                page_number += 1

    @classmethod
    async def _to_job_offer(cls, listing: dict) -> JobOffer:
        detail = await cls._offer_detail(listing["id"])
        technologies = detail.get("technologies") or {}
        technology_stack = [
            entry["name"]
            for group in ("expected", "optional")
            for entry in technologies.get(group) or []
        ]
        publication_details = detail.get("publicationDetails") or {}
        renewed_at = None
        last_published = publication_details.get("lastPublishedUtc")
        initially_published = publication_details.get("dateOfInitialPublicationUtc")
        if last_published and last_published != initially_published:
            renewed_at = parse_iso_datetime(last_published)
        published_at = listing.get("publicationDateUtc")
        # listing positionLevels is [{value: 'mid'|'senior'|...}] (verified
        # 2026-12-06) — fall back to name/urlName/code for resilience.
        raw_levels = listing.get("positionLevels") or []
        level_names = []
        for level in raw_levels:
            if isinstance(level, str):
                level_names.append(level)
            elif isinstance(level, dict):
                name = (
                    level.get("value")
                    or level.get("name")
                    or level.get("urlName")
                    or level.get("code")
                )
                if name:
                    level_names.append(str(name))
        return JobOffer(
            job_id=listing["id"],
            jobboard_name=cls.name,
            position_name=listing["title"],
            company_name=listing["employer"],
            url=SITE_URL_TEMPLATE.format(listing["offerUrlName"]),
            published_at=parse_iso_datetime(published_at) if published_at else None,
            renewed_at=renewed_at,
            technology_stack=technology_stack,
            seniority=sen.normalize_many(level_names),
            description=cls._description(detail),
        )

    @staticmethod
    def _description(detail: dict) -> str:
        try:
            sections = json.loads("".join(detail.get("jsonSections") or []))
        except (TypeError, ValueError):
            sections = []
        if not isinstance(sections, list) or not sections:
            return TheProtocolIt._flat_description(detail)
        plain_by_type = {
            section.get("type"): section.get("plainText", "")
            for section in detail.get("textSections") or []
        }

        def block(section: dict, depth: int = 0) -> str:
            pieces: list[str] = []
            title = (section.get("title") or "").strip()
            if title:
                tag = f"h{min(depth + 2, 6)}"
                pieces.append(f"<{tag}>{escape(title)}</{tag}>")
            text = render_section_model(section.get("model") or {})
            if not text:
                text = plain_by_type.get(section.get("sectionType") or "", "")
            if text:
                pieces.append(escape(text))
            for sub in section.get("subSections") or []:
                if sub.get("sectionType") in _DESC_SKIP_TYPES:
                    continue
                pieces.append(block(sub, depth + 1))
            return "\n".join(pieces)

        included = [
            section
            for section in sections
            if section.get("sectionType") not in _DESC_SKIP_TYPES
            and not str(section.get("sectionType") or "").startswith("technologies")
        ]
        order = {t: i for i, t in enumerate(_DESC_PAGE_ORDER)}
        included.sort(key=lambda s: order.get(s.get("sectionType"), len(order)))
        blocks = [block(section) for section in included]
        return "\n\n".join(text for text in blocks if text)

    @staticmethod
    def _flat_description(detail: dict) -> str:
        known = {t: i for i, t in enumerate(_DESC_SECTION_ORDER)}
        sections = [
            section
            for section in detail.get("textSections") or []
            if section.get("type") not in _DESC_SKIP_TYPES
            and not str(section.get("type") or "").startswith("technologies")
        ]
        sections.sort(key=lambda s: known.get(s.get("type"), len(known)))
        parts = []
        for section in sections:
            elements = section.get("elements") or []
            text = "\n".join(element for element in elements if element)
            if text:
                parts.append(f"<p>{escape(text)}</p>")
        return "\n".join(parts)
