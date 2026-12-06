"""theprotocol.it — Grupa Pracuj's tech job board.

The public site sits behind a Cloudflare JS challenge, but the real
backend lives on the unchallenged `apus-api.theprotocol.it` host
(see docs/hosts/theprotocol.it.md):

* listings come from `POST /offers/_search?pageNumber=N&pageSize=50`
  with a JSON filter body (the site's `/filtry/...` URLs are SEO
  packaging of that same filter model — see `_filter_body` for the
  verified segment grammar);
* the POST is antiforgery-gated: a `GET /csrf-token` hands out the
  `_stemantiforgery` + `XSRF-TOKEN` cookies that must accompany every
  search request (401 without them);
* full technology stacks (expected + optional), the renewal date and
  the description are listing-insufficient, so each offer gets a
  cookie-less `GET /offers/{id}` detail fetch.
"""
from __future__ import annotations

import json
import re
from html import escape
from urllib.parse import parse_qsl, unquote, urlsplit

import httpx

from . import http
from .base import JobBoard, JobOffer, parse_iso_datetime, render_section_model
from .searches import urls_for

API_BASE = "https://apus-api.theprotocol.it"
SEARCH_URL = API_BASE + "/offers/_search"
CSRF_URL = API_BASE + "/csrf-token"
OFFER_URL_TEMPLATE = API_BASE + "/offers/{}"
SITE_URL_TEMPLATE = "https://theprotocol.it/szczegoly/praca/{}"

PAGE_SIZE = 50

# Site dictionary ids (docs/hosts/theprotocol.it.md) for the position
# levels the /filtry URL grammar can carry in the `;t/{levels}` segment.
POSITION_LEVEL_IDS = {
    "trainee": 1,
    "assistant": 3,
    "junior": 17,
    "mid": 4,
    "senior": 18,
    "expert": 19,
    "lead": 5,
    "manager": 20,
    "head": 6,
    "executive": 21,
}

# URL slugs -> API display names for well-known technologies; unknown
# slugs fall back to capitalize() (or upper() for short acronyms).
_TECH_DISPLAY_NAMES = {
    ".net": ".NET",
    "c#": "C#",
    "c++": "C++",
    "java": "Java",
    "javascript": "JavaScript",
    "php": "PHP",
    "python": "Python",
    "typescript": "TypeScript",
}

# /filtry/{tech} — the path's first segment; the rest of the grammar
# (segments separated by ';') is parsed in _filter_body:
#   ;t/{levels}        -> positionLevelIds
#   ;p/{city|zdalna}   -> cities, or workModeCodes for the 'zdalna' slug
#   ;wp/{workmodes}    -> workModeCodes
#   ;rw (bare segment) -> fromExternalLocations: true
_FILTER_URL_RE = re.compile(r"^/filtry/(?P<tech>[^;/]+)$")

# Explicit order for KNOWN description sections — textSections array
# order is not stable across offers, so known types are sorted into
# this sequence; any other non-skipped type (work-organization-*,
# training-space, additional-module, about-hr-*, ... — offers vary)
# is appended after them, greedily, in response order.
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
# Sections that are never description prose: technologies-* (duplicated
# by technology_stack), recruitment-stages (hiring process, not the job)
# and about-us-gallery (boilerplate gallery caption, always empty).
_DESC_SKIP_TYPES = frozenset({"recruitment-stages", "about-us-gallery"})
# Page layout order of the render model (jsonSections) — the site's
# FIXED section order, live-verified 2026-12-06 across four offer pages
# (the jsonSections ARRAY order does not match the rendered page: e.g.
# the Wymagania block renders first, offered precedes training-space).
# additional-module may repeat; repeated instances keep array order.
# Rare types with unverified slots and unknown types go last, in array order.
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

# Work-mode urlName -> API `workModeCodes` value (site dictionary,
# docs/hosts/theprotocol.it.md).
WORK_MODE_CODES = {
    "zdalna": "home-office",
    "hybrydowa": "hybrid",
    "stacjonarna": "full-office",
}


def _tech_display_name(slug: str) -> str:
    """URL technology slug -> API display name (e.g. 'javascript' ->
    'JavaScript', '.net' -> '.NET')."""
    key = slug.strip().lower()
    if key in _TECH_DISPLAY_NAMES:
        return _TECH_DISPLAY_NAMES[key]
    return key.upper() if len(key) <= 3 else key.capitalize()


class TheProtocolIt(JobBoard):
    name = "theprotocol.it"

    def __init__(self):
        self._cookie: str | None = None
        self._xsrf_token: str | None = None

    # -- antiforgery ---------------------------------------------------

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

    # -- URL grammar -> API filter body ----------------------------------

    @staticmethod
    def _filter_body(url: str) -> dict:
        """Translate a /filtry/... search URL into the _search filter body.

        Segment grammar (live-verified 2026-12-04, see
        docs/hosts/theprotocol.it.md): `/filtry/{tech}` followed by
        ';'-separated segments `t/{levels}`, `p/{city-or-zdalna}`,
        `wp/{workmodes}` and the bare `rw` marker. `?et=` query params
        map to excludedTechnologies; everything else in the query
        (e.g. `sort=date`, a no-op at the API) is ignored.
        """
        parts = urlsplit(url)
        segments = parts.path.split(";")
        match = _FILTER_URL_RE.match(segments[0])
        if match is None:
            raise ValueError(f"unrecognized theprotocol.it URL: {url}")
        levels = None
        place = None
        work_modes = []
        from_external_locations = False
        for segment in segments[1:]:
            if segment == "rw":
                from_external_locations = True
                continue
            if "/" not in segment:
                raise ValueError(f"bad filter segment {segment!r} in {url!r}")
            key, _, value = segment.partition("/")
            if key == "t":
                levels = value
            elif key == "p":
                place = value
            elif key == "wp":
                work_modes = value.split(",")
            else:
                raise ValueError(
                    f"unknown filter segment {segment!r} in {url!r}"
                )
        if levels:
            try:
                position_level_ids = [
                    POSITION_LEVEL_IDS[level.strip().lower()]
                    for level in levels.split(",")
                ]
            except KeyError as exc:
                raise ValueError(
                    f"unknown position level in {url!r}"
                ) from exc
        else:
            position_level_ids = []
        # `;p/` holds either a city urlName (the API resolves slugs like
        # 'krakow' to the city) or a work-mode urlName such as 'zdalna'.
        cities = []
        if place:
            place = place.strip().lower()
            if place in WORK_MODE_CODES:
                work_modes.append(place)
            else:
                cities = [place]
        try:
            work_mode_codes = [
                WORK_MODE_CODES[mode.strip().lower()]
                for mode in work_modes
            ]
        except KeyError as exc:
            raise ValueError(f"unknown work mode in {url!r}") from exc
        excluded = [
            _tech_display_name(value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key == "et"
        ]
        return {
            "typesOfContractIds": [],
            "positionLevelIds": position_level_ids,
            "cities": cities,
            "workModeCodes": work_mode_codes,
            "onlyWithProjectDescription": False,
            "expectedTechnologies": [_tech_display_name(match.group("tech"))],
            "niceToHaveTechnologies": [],
            "excludedTechnologies": excluded,
            "regionsOfWorld": [],
            "keywords": [],
            "specializationsCodes": [],
            "isSupportingUkraine": False,
            "fromExternalLocations": from_external_locations,
        }

    # -- API calls -------------------------------------------------------

    async def _search_page(self, body: dict, page_number: int) -> dict:
        """POST one _search page; a 401 means stale antiforgery — refresh
        the CSRF pair and retry once, then raise.

        No `orderby.field`: only `Relevance` is a distinct API value and
        any other name is silently remapped to the server default
        `LastRefreshDateUtc` descending (docs/hosts/theprotocol.it.md),
        which sorts by the internal refresh (publication/renewal)
        timestamp — the freshest offers first."""
        url = (
            f"{SEARCH_URL}?pageNumber={page_number}&pageSize={PAGE_SIZE}"
        )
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
        """GET /offers/{id} (no cookies). Cloudflare's transient 1010
        browser-signature ban (403) falls back to Chrome-impersonated
        curl_cffi — documented behavior for detail fetches."""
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

    # -- JobBoard --------------------------------------------------------

    async def offers(self):
        for url in urls_for(self.name):
            body = self._filter_body(url)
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
        return JobOffer(
            job_id=listing["id"],
            jobboard_name=cls.name,
            position_name=listing["title"],
            company_name=listing["employer"],
            url=SITE_URL_TEMPLATE.format(listing["offerUrlName"]),
            published_at=parse_iso_datetime(published_at) if published_at else None,
            renewed_at=renewed_at,
            technology_stack=technology_stack,
            description=cls._description(detail),
        )

    @staticmethod
    def _description(detail: dict) -> str:
        """Description rebuilt from the detail's jsonSections — the same
        render model the offer page uses — so section order matches the
        page's fixed layout (the jsonSections ARRAY order does not match
        the rendered page) and each section is headed by its per-offer
        title (titles are localized by the offer's language and
        employer-customized; sections are identified by sectionType,
        never by matching title strings). Titles are emitted as HTML
        <h2>/<h3> tags and content is HTML-escaped, so the consumer's
        markdownify pass renders them as markdown headings — the flat
        plain-text composition lost section separation there.
        `technologies` (technology_stack), recruitment-stages and
        about-us-gallery are skipped. Falls back to the flat
        textSections composition when the render model is absent or
        unparseable (jsonSections arrives as stringified JSON split
        into single characters)."""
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
            """Heading + own content + subsection blocks of one section,
            '' when nothing renderable survived (gallery-only, ...)."""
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
        # stable sort: repeated additional-modules and unknown types keep
        # array order; known types follow the page layout
        included.sort(key=lambda s: order.get(s.get("sectionType"), len(order)))
        blocks = [block(section) for section in included]
        return "\n\n".join(text for text in blocks if text)

    @staticmethod
    def _flat_description(detail: dict) -> str:
        """Greedy plain-text description from the detail's textSections:
        each section's elements joined with newlines (plainText is
        comma-mush, elements are the clean source). Known section types
        are ordered explicitly; every other non-skipped type is appended
        in response order — sections of a repeated type (e.g.
        additional-module) are all kept, since the array is iterated
        rather than dict-keyed."""
        known = {t: i for i, t in enumerate(_DESC_SECTION_ORDER)}
        sections = [
            section
            for section in detail.get("textSections") or []
            if section.get("type") not in _DESC_SKIP_TYPES
            and not str(section.get("type") or "").startswith("technologies")
        ]
        # stable sort: unknown types keep response order after the knowns
        sections.sort(key=lambda s: known.get(s.get("type"), len(known)))
        parts = []
        for section in sections:
            elements = section.get("elements") or []
            text = "\n".join(element for element in elements if element)
            if text:
                # one HTML paragraph per section, so the consumer's
                # markdown pass keeps sections separated by blank lines
                parts.append(f"<p>{escape(text)}</p>")
        return "\n".join(parts)