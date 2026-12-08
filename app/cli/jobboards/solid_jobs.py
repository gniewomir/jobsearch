"""solid.jobs board module.

solid.jobs is an Angular SPA behind an ASP.NET Core API. The listing
endpoint is gated by a vendor media type: GET /api/offers?division=it
returns the ENTIRE active IT offer list in one JSON array (filter
params are ignored server-side). Queries from the canonical search
config (ADR 0002) are applied as local predicates: tech → subCategory
(substring containment), city → companyCity, seniority → experienceLevel,
remote → the verified Zdalnie remotePossible set. A config key left
unset drops its predicate entirely (all locations / any technology /
any level).

The listing carries identity, dates and the technology stack, but no
description — each offer gets one detail fetch. See docs/scraping/solid.jobs.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, AsyncIterator

from . import seniority as sen
from . import vocab
from .base import JobBoard, JobOffer, parse_iso_datetime
from .http import LISTINGS_TTL

if TYPE_CHECKING:
    from .http import HttpClient

_API_LIST_URL = "https://solid.jobs/api/offers?division=it"
_LIST_HEADERS = {"Accept": "application/vnd.solidjobs.jobofferlist+json"}
_OFFER_URL = "https://solid.jobs/offer/{id}/{slug}"
_DETAILS_URL = "https://solid.jobs/api/offers/{id}/{slug}"
_DETAILS_HEADERS = {"Accept": "application/vnd.solidjobs.jobofferdetails+json"}

# Verified URL→data remotePossible mapping from the site's JS bundle
# (docs/scraping/solid.jobs.md, 2026-12-06 recon). Corrects the earlier
# incomplete table that omitted "Stacjonarnie lub zdalnie" from Zdalnie
# and misplaced it under Stacjonarnie.
_REMOTE_URL_TO_API = {
    "Zdalnie": frozenset({
        "W całości",
        "Możliwa w całości",
        "Stacjonarnie lub zdalnie",
        "Dowolnie",
    }),
    "Hybrydowo": frozenset({
        "Hybrydowo",
        "Możliwa częściowo",
        "Możliwa w całości",
        "Dowolnie",
    }),
    "Stacjonarnie": frozenset({
        "Możliwa częściowo",
        "Brak",
        "Stacjonarnie lub zdalnie",
        "Dowolnie",
    }),
}
_REMOTE_VALUES = _REMOTE_URL_TO_API["Zdalnie"]


@dataclass(frozen=True)
class _Predicate:
    """One local filter over the full listing array."""

    subcategory: str | None = None
    city: str | None = None
    remote: bool = False
    experience_levels: frozenset[str] = frozenset()


class SolidJobs(JobBoard):
    name = "solid.jobs"

    def _predicates(self, cfg, board_vocab: vocab.BoardVocab) -> list[_Predicate]:
        levels: frozenset[str] = frozenset()
        if cfg.seniority is not None:
            levels = frozenset(sen.expand(list(cfg.seniority), sen.SOLID_VALUES))
            for value in sen.unmappable(list(cfg.seniority), sen.SOLID_VALUES):
                vocab.warn_skip(self.name, "seniority", value)
        city: str | None = None
        if cfg.city is not None:
            city = board_vocab.resolve_city(cfg.city) or cfg.city
        # Unrestricted technologies → one predicate without the subcategory filter.
        if cfg.technologies is None:
            subs: list[str | None] = [None]
        else:
            subs = []
            for tech in cfg.technologies:
                sub = board_vocab.resolve_tech(tech)
                if sub is None:
                    vocab.warn_skip(self.name, "technology", tech)
                    continue
                subs.append(sub)
        out: list[_Predicate] = []
        for sub in subs:
            # Unrestricted city → a single all-locations predicate (the
            # full listing is already in memory; no city/remote split
            # needed — a no-city no-remote predicate matches everything).
            if city is None:
                out.append(_Predicate(
                    subcategory=sub, city=None, remote=False,
                    experience_levels=levels,
                ))
                continue
            out.append(_Predicate(
                subcategory=sub, city=city, remote=False,
                experience_levels=levels,
            ))
            out.append(_Predicate(
                subcategory=sub, city=None, remote=True,
                experience_levels=levels,
            ))
        return out

    async def offers(self) -> AsyncIterator[JobOffer]:
        cfg = self.search
        board_vocab = await vocab.for_host(self.name, self.http)
        listing = await self.http.get_json(
            _API_LIST_URL, headers=_LIST_HEADERS,
            ttl=LISTINGS_TTL,
        )
        for predicate in self._predicates(cfg, board_vocab):
            matches = [offer for offer in listing if _matches(offer, predicate)]
            matches.sort(
                key=lambda o: parse_iso_datetime(o["validFrom"]),
                reverse=True,
            )
            for offer in matches:
                yield await _to_job_offer(offer, self.http)


def _matches(offer: dict, predicate: _Predicate) -> bool:
    """Local replica of the SPA's filter — substring containment for
    subcategories (verified: subcategories=Java also matches JavaScript)."""
    if predicate.subcategory:
        sub = offer.get("subCategory") or ""
        if predicate.subcategory.casefold() not in sub.casefold():
            return False
    if predicate.experience_levels:
        if offer.get("experienceLevel") not in predicate.experience_levels:
            return False
    if predicate.remote:
        if offer.get("remotePossible") not in _REMOTE_VALUES:
            return False
    elif predicate.city:
        city = offer.get("companyCity") or ""
        if city.casefold() != predicate.city.casefold():
            return False
    return True


async def _to_job_offer(offer: dict, http: "HttpClient") -> JobOffer:
    skills = offer.get("requiredSkills") or []
    level = offer.get("experienceLevel")
    return JobOffer(
        job_id=str(offer["id"]),
        jobboard_name=SolidJobs.name,
        position_name=offer["jobTitle"],
        company_name=offer["companyName"],
        url=_OFFER_URL.format(id=offer["id"], slug=offer["jobOfferUrl"]),
        published_at=parse_iso_datetime(offer["validFrom"]),
        renewed_at=None,
        technology_stack=[skill["name"] for skill in skills],
        seniority=sen.normalize_many([level] if level else []),
        description=await _description(offer, http),
    )


async def _description(offer: dict, http: "HttpClient") -> str:
    detail = await http.get_json(
        _DETAILS_URL.format(id=offer["id"], slug=offer["jobOfferUrl"]),
        headers=_DETAILS_HEADERS,
    )
    if not detail.get("isFound") or detail.get("isExpired"):
        return ""
    details = detail.get("jobOfferDetails") or {}
    duties = details.get("jobDescription") or ""
    profile = details.get("candidateProfile") or ""
    if duties and profile:
        return duties + "<br/><br/><strong>Kogo poszukujemy?</strong><br/>" + profile
    return duties or profile
