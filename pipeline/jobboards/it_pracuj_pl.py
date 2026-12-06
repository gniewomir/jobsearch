"""it.pracuj.pl — Grupa Pracuj's IT vertical, scraped through its JSON
gateway, never through the HTML site.

it.pracuj.pl is a Cloudflare-gated Next.js app (plain HTTP clients get
a TLS-fingerprint-based 403 challenge), but the real data plane is the
JSON API gateway at https://massachusetts.pracuj.pl (verified endpoints
and field mappings in docs/hosts/it.pracuj.pl.md):

* GET /jobOffers/listing/grouped?... — grouped listing, plain HTTP,
  page-numbered (pn, 50 rows per page). An empty groupedOffers array
  marks the end (too-high pages return 200 + empty, never an error).
  One grouped offer holds the data shared by all its locations plus
  offers[] (the same job in several workplaces) — each inner offer is
  a distinct job offer.
* GET /offer/{offerId}/composed?languageCode=en — full offer detail.
  This one path IS TLS-fingerprint-gated (403 for urllib even with
  browser headers) and goes through curl_cffi Chrome impersonation.
  The full technology stack (required + optional) and the full
  description live there; the description is rebuilt from
  offer.sections[] — the same render model the offer page uses — so
  section order and headings match the page. The listing only exposes
  the required technologies and 246-char description teasers.

Search URLs use pracuj's mixed path+query grammar, e.g.
https://it.pracuj.pl/praca/krakow;wp/ostatnich%207%20dni;p,7?rd=30&wm=home-office,full-office,hybrid&itth=40
which means: path segment `krakow;wp` → wp=Krak%C3%B3w, path segment
`ostatnich 7 dni;p,7` → p=7, query rd=30 → radius, comma-joined wm →
repeatable params, itth → technology filter id. Note the workplace
slug itself ("krakow") is NOT what the API expects ("Kraków"): the
ASCII form silently matches a wrong subset (verified live: 4 offers
vs 11), so slugs are resolved through the SSR listing page's own
dehydrated state (its __NEXT_DATA__ embeds the frontend's fully
resolved filters), cached per slug.
"""
from __future__ import annotations

import json
import re
from html import escape
from typing import AsyncIterator
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

from . import http
from .base import JobBoard, JobOffer, parse_iso_datetime, render_section_model
from .searches import urls_for

API_BASE = "https://massachusetts.pracuj.pl"
LISTING_URL = API_BASE + "/jobOffers/listing/grouped"
DETAIL_URL = API_BASE + "/offer/{job_id}/composed?languageCode=en"
# bare listing page used to resolve a workplace slug to its API name
CITY_PAGE_URL = "https://it.pracuj.pl/praca/{slug};wp"

_ROWS_PER_PAGE = 50
# appended to every listing query (it.pracuj.pl is subservice=1).
# languageCode=en is the English-preference knob (docs "English locale"):
# a content selector, not a filter — where the board has English
# variants (jobTitle "(m/k)"→"(m/f)", "Deweloper/… ServiceNow"→
# "ServiceNow Developer", labels, salaryDisplayText) it serves them,
# and it never changes employer-authored description text.
_FIXED_PARAMS = [
    ("languageCode", "en"),
    ("rop", str(_ROWS_PER_PAGE)),
    ("iwhpl", "true"),
    ("subservice", "1"),
]
# URL query params the site joins with commas but sends as separate
# repeatable params to the API
_LIST_PARAMS = {"wm", "itth"}
# params owned by this module — never copied from a search URL
_OWN_PARAMS = {"pn", "rop", "iwhpl", "subservice", "languageCode"}

_OFFER_ID_RE = re.compile(r"oferta,(\d+)")
_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.S,
)
# sectionTypes of the flat textSections fallback that are not prose:
# technologies-* are covered by technology_stack, recruitment-stages is
# process meta, about-us-gallery is a photo-gallery stub
# (docs/hosts/it.pracuj.pl.md)
_DESC_SKIP_SECTION_TYPES = frozenset({
    "technologies-expected",
    "technologies-optional",
    "technologies-os",
    "recruitment-stages",
    "about-us-gallery",
})
# sectionTypes of the offer.sections[] render model that never belong
# in the description: `technologies` (the whole parent — technology_stack)
# and `recruitment-stages` (hiring process, not the job)
_DESC_SKIP_SECTIONS = frozenset({"technologies", "recruitment-stages"})
# subsection types skipped inside a kept section (photo gallery)
_DESC_SKIP_SUBSECTIONS = frozenset({"about-us-gallery"})


# resolved workplace slug -> API name; a plain dict because the
# resolver is async (lru_cache can't memoize coroutines), filled at
# most once per slug per run.
_resolved_cities: dict[str, str] = {}


async def _resolve_city(slug: str) -> str:
    """Resolve a workplace slug from a search URL ("krakow") to the name
    the listing API expects ("Kraków").

    The API silently under-matches ASCII slugs (wp=Krakow returns a
    wrong 4-offer subset where wp=Krak%C3%B3w returns 11), so the slug
    cannot be passed through. The Cloudflare-gated SSR listing page
    embeds the frontend's fully resolved filters (dehydrated React
    Query state in __NEXT_DATA__, queryHash '["jobOffers",{...}]') —
    exactly what the site itself sends to the API. Cached per slug:
    queries sharing a city pay for one page fetch. A slug the frontend
    cannot resolve is echoed verbatim; that is treated as an error
    rather than scraped as a silently wrong subset."""
    if slug in _resolved_cities:
        return _resolved_cities[slug]
    page = await http.cffi_get_text(CITY_PAGE_URL.format(slug=quote(slug)))
    match = _NEXT_DATA_RE.search(page)
    if not match:
        raise ValueError(
            f"cannot resolve workplace slug {slug!r}: no __NEXT_DATA__"
        )
    queries = (
        json.loads(match.group(1))
        .get("props", {})
        .get("pageProps", {})
        .get("dehydratedState", {})
        .get("queries", [])
    )
    for query in queries:
        try:
            parts = json.loads(query.get("queryHash", ""))
        except (TypeError, ValueError):
            continue
        if parts and parts[0] == "jobOffers" and isinstance(parts[1], dict):
            wp = parts[1].get("wp")
            if isinstance(wp, list) and wp:
                resolved = str(wp[0])
            elif isinstance(wp, str) and wp:
                resolved = wp
            else:
                continue
            if resolved.lower() != slug.lower():
                _resolved_cities[slug] = resolved
                return resolved
            break  # verbatim echo: the frontend could not resolve it
    raise ValueError(f"cannot resolve workplace slug {slug!r} to its API name")


async def _translate_url(url: str) -> list[tuple[str, str]]:
    """Translate one search URL into listing-API query params.

    Path segments carry pracuj's `label;code` grammar: `krakow;wp` means
    the label is the wp (workplace) value, `...;p,7` means the code part
    itself carries the value. Query-string params pass through, except
    comma-joined list params which split into repeatable params
    (wm=home-office,hybrid → wm=home-office&wm=hybrid) and the
    pagination/vertical params owned by this module."""
    parts = urlsplit(url)
    params: list[tuple[str, str]] = []
    for segment in parts.path.split("/"):
        if not segment or segment == "praca":
            continue
        pieces = unquote(segment).split(";")
        label, codes = pieces[0], pieces[1:]
        for code in codes:
            if "," in code:
                key, _, value = code.partition(",")
                params.append((key, value))  # e.g. p,7 → p=7
            elif code == "wp":
                params.append(("wp", await _resolve_city(label)))
            else:
                params.append((code, label))
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key in _OWN_PARAMS:
            continue
        if key in _LIST_PARAMS:
            params.extend((key, v) for v in value.split(",") if v)
        else:
            params.append((key, value))
    return params


class ItPracujPl(JobBoard):
    """it.pracuj.pl via the massachusetts JSON gateway."""

    name = "it.pracuj.pl"

    async def offers(self) -> AsyncIterator[JobOffer]:
        for search_url in urls_for(self.name):
            async for offer in self._offers_for_query(search_url):
                yield offer

    async def _offers_for_query(self, search_url: str) -> AsyncIterator[JobOffer]:
        params = await _translate_url(search_url)
        page = 1
        while True:
            query = params + [("pn", str(page))] + _FIXED_PARAMS
            listing = await http.http_get_json(
                f"{LISTING_URL}?{urlencode(query, quote_via=quote)}",
                ttl=http.LISTINGS_TTL,  # listing: fresh within the hour
            )
            groups = listing.get("groupedOffers") or []
            if not groups:
                return
            for group in groups:
                async for offer in self._offers_from_group(group):
                    yield offer
            page += 1

    async def _offers_from_group(self, group: dict) -> AsyncIterator[JobOffer]:
        # all inner offers of a group share the group's data
        published_raw = group.get("initialPublicated")
        published_at = (
            parse_iso_datetime(published_raw) if published_raw else None
        )
        renewed_raw = group.get("lastPublicated")
        renewed_at = (
            parse_iso_datetime(renewed_raw)
            if renewed_raw and renewed_raw != published_raw
            else None
        )
        position_name = group.get("jobTitle") or ""
        company_name = group.get("companyName") or ""
        for offer in group.get("offers") or []:
            job_id = self._offer_id(offer)
            if job_id is None:
                continue
            # one detail fetch shared by the technology stack and the
            # description (both are listing-insufficient)
            detail = await self._detail(job_id)
            yield JobOffer(
                job_id=job_id,
                jobboard_name=self.name,
                position_name=position_name,
                company_name=company_name,
                url=offer.get("offerAbsoluteUri") or "",
                published_at=published_at,
                renewed_at=renewed_at,
                technology_stack=self._technology_stack(detail),
                description=self._description(detail),
            )

    @staticmethod
    def _offer_id(offer: dict) -> str | None:
        partition_id = offer.get("partitionId")
        if partition_id:
            return str(partition_id)
        match = _OFFER_ID_RE.search(offer.get("offerAbsoluteUri") or "")
        return match.group(1) if match else None

    @staticmethod
    async def _detail(job_id: str) -> dict:
        """Full offer detail — the listing carries only the required
        technologies and 246-char description teasers, so every offer
        needs this fetch (the endpoint is TLS-gated, hence
        cffi_get_json)."""
        return await http.cffi_get_json(DETAIL_URL.format(job_id=job_id))

    @staticmethod
    def _technology_stack(detail: dict) -> list[str]:
        """Full required+optional technologies from the detail's
        textSections. An absent technologies-optional section simply
        means no optional techs."""
        sections = (detail.get("offer") or {}).get("textSections") or []
        stack: list[str] = []
        for section in sections:
            if section.get("sectionType") not in (
                "technologies-expected",
                "technologies-optional",
            ):
                continue
            for element in section.get("textElements") or []:
                name = (
                    element.get("name") or element.get("plainText")
                    if isinstance(element, dict)
                    else element
                )
                if name and name not in stack:
                    stack.append(str(name))
        return stack

    @staticmethod
    def _description(detail: dict) -> str:
        """Description rebuilt from offer.sections[] — the same model the
        offer page renders from: sections in page order, each headed by
        the employer's own title (title texts are per-offer; sections are
        identified by sectionType, never by matching title strings) with
        its subsections inline. Titles are emitted as HTML <h2>/<h3>
        tags and content is HTML-escaped, so the consumer's markdownify
        pass renders them as markdown headings — the flat plain-text
        composition lost section separation there. `technologies`
        (technology_stack) and `recruitment-stages` are skipped. Falls
        back to the flat textSections walk if the render model is ever
        absent."""
        offer = detail.get("offer") or {}
        sections = offer.get("sections") or []
        if not sections:
            return ItPracujPl._flat_description(offer)
        plain_by_type = {
            section.get("sectionType"): section.get("plainText", "")
            for section in offer.get("textSections") or []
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
                if sub.get("sectionType") in _DESC_SKIP_SUBSECTIONS:
                    continue
                pieces.append(block(sub, depth + 1))
            return "\n".join(pieces)

        blocks = [
            block(section)
            for section in sections
            if section.get("sectionType") not in _DESC_SKIP_SECTIONS
        ]
        return "\n\n".join(text for text in blocks if text)

    @staticmethod
    def _flat_description(offer: dict) -> str:
        """Fallback composition from the flat textSections: plainText of
        every non-skipped sectionType, response order — used only if the
        sections[] render model is absent (never seen in samples). Each
        section becomes one HTML paragraph, so the consumer's markdown
        pass keeps sections separated by blank lines."""
        sections = offer.get("textSections") or []
        return "\n".join(
            f"<p>{escape(section['plainText'])}</p>"
            for section in sections
            if section.get("sectionType") not in _DESC_SKIP_SECTION_TYPES
            and section.get("plainText")
        )