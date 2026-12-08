"""it.pracuj.pl — Grupa Pracuj's IT vertical, scraped through its JSON
gateway, never through the HTML site.

Queries are generated from the canonical search config (ADR 0002):

* GET /jobOffers/listing/grouped?... — city query uses wp=<city display
  name> + itth=<tech id>; remote query uses wm=home-office + itth.
  Seniority is NOT expressible in the API — enforced only by the
  post-scrape Seniority filter. depth_days snaps to p∈{1,3,7,14,30}.
  A config key left unset drops its facet: no city → a single
  all-locations query (no wp/wm — the filter-less baseline is
  live-verified on the count endpoint, the listing follows the site's
  all-Poland default), no technologies → no itth.
* GET /offer/{offerId}/composed?languageCode=en — full offer detail
  (TLS-fingerprint-gated; curl_cffi Chrome impersonation).

See docs/hosts/it.pracuj.pl.md for verified endpoints and field mappings.
"""
from __future__ import annotations

import re
from html import escape
from typing import AsyncIterator
from urllib.parse import quote, urlencode

from app.config import ensure_config

from . import http
from . import seniority as sen
from . import vocab
from .base import JobBoard, JobOffer, parse_iso_datetime, render_section_model

API_BASE = "https://massachusetts.pracuj.pl"
LISTING_URL = API_BASE + "/jobOffers/listing/grouped"
DETAIL_URL = API_BASE + "/offer/{job_id}/composed?languageCode=en"


def _snap_pracuj_depth(days: int) -> int:
    """Snap depth_days to pracuj's supported windows (1|3|7|14|30)."""
    windows = (1, 3, 7, 14, 30)
    for window in windows:
        if days <= window:
            return window
    return 30

_ROWS_PER_PAGE = 50
_FIXED_PARAMS = [
    ("languageCode", "en"),
    ("rop", str(_ROWS_PER_PAGE)),
    ("iwhpl", "true"),
    ("subservice", "1"),
]
_OFFER_ID_RE = re.compile(r"oferta,(\d+)")
_DESC_SKIP_SECTION_TYPES = frozenset({
    "technologies-expected",
    "technologies-optional",
    "technologies-os",
    "recruitment-stages",
    "about-us-gallery",
})
_DESC_SKIP_SECTIONS = frozenset({"technologies", "recruitment-stages"})
_DESC_SKIP_SUBSECTIONS = frozenset({"about-us-gallery"})


class ItPracujPl(JobBoard):
    """it.pracuj.pl via the massachusetts JSON gateway."""

    name = "it.pracuj.pl"

    def _queries(self, cfg, board_vocab: vocab.BoardVocab) -> list[list[tuple[str, str]]]:
        depth = _snap_pracuj_depth(cfg.depth_days)
        # Unrestricted technologies → one query without the itth facet.
        if cfg.technologies is None:
            tech_ids: list[str | None] = [None]
        else:
            tech_ids = []
            for tech in cfg.technologies:
                tech_id = board_vocab.resolve_tech_id(tech)
                if tech_id is None:
                    # fall back to name-only dictionary; still need an id
                    vocab.warn_skip(self.name, "technology", tech)
                    continue
                tech_ids.append(tech_id)
        out: list[list[tuple[str, str]]] = []
        for tech_id in tech_ids:
            tech_params = [("itth", tech_id)] if tech_id is not None else []
            # Unrestricted city → one all-locations query (no wp/wm
            # facets); `rd` is documented as ignored without `wp`.
            if cfg.city is None:
                out.append([*tech_params, ("p", str(depth))])
                continue
            # city-scoped (any work mode)
            out.append([
                ("wp", cfg.city),
                *tech_params,
                ("p", str(depth)),
                ("rd", "30"),
            ])
            # remote-scoped
            out.append([
                ("wm", "home-office"),
                *tech_params,
                ("p", str(depth)),
            ])
        return out

    async def offers(self) -> AsyncIterator[JobOffer]:
        cfg = ensure_config().search
        board_vocab = await vocab.for_host(self.name)
        for params in self._queries(cfg, board_vocab):
            async for offer in self._offers_for_query(params):
                yield offer

    async def _offers_for_query(
        self, params: list[tuple[str, str]]
    ) -> AsyncIterator[JobOffer]:
        page = 1
        while True:
            query = params + [("pn", str(page))] + _FIXED_PARAMS
            listing = await http.http_get_json(
                f"{LISTING_URL}?{urlencode(query, quote_via=quote)}",
                ttl=http.LISTINGS_TTL,
            )
            groups = listing.get("groupedOffers") or []
            if not groups:
                return
            for group in groups:
                async for offer in self._offers_from_group(group):
                    yield offer
            page += 1

    async def _offers_from_group(self, group: dict) -> AsyncIterator[JobOffer]:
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
        raw_levels = group.get("positionLevels") or []
        level_names = []
        for level in raw_levels:
            if isinstance(level, str):
                level_names.append(level)
            elif isinstance(level, dict):
                name = level.get("name") or level.get("code")
                if name:
                    level_names.append(str(name))
        seniority = sen.normalize_many(level_names)
        for offer in group.get("offers") or []:
            job_id = self._offer_id(offer)
            if job_id is None:
                continue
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
                seniority=seniority,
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
        return await http.cffi_get_json(DETAIL_URL.format(job_id=job_id))

    @staticmethod
    def _technology_stack(detail: dict) -> list[str]:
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
        offer = detail.get("offer") or {}
        sections = offer.get("sections") or []
        if not sections:
            return ItPracujPl._flat_description(offer)
        plain_by_type = {
            section.get("sectionType"): section.get("plainText", "")
            for section in offer.get("textSections") or []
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
        sections = offer.get("textSections") or []
        return "\n".join(
            f"<p>{escape(section['plainText'])}</p>"
            for section in sections
            if section.get("sectionType") not in _DESC_SKIP_SECTION_TYPES
            and section.get("plainText")
        )
