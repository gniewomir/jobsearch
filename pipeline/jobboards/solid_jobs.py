"""solid.jobs board module.

solid.jobs is an Angular SPA behind an ASP.NET Core API. The listing
endpoint is gated by a vendor media type: GET /api/offers?division=it
returns the ENTIRE active IT offer list (~1300 offers) in one JSON
array, but only with `Accept: application/vnd.solidjobs.jobofferlist+json`
(plain `Accept: */*` gets 404 "Endpoint not found"). The backend ignores
filter parameters — the SPA applies the URL's route matrix params
(`/offers/it;subcategories=JavaScript;remotePossible=Zdalnie`) entirely
client-side — so this module fetches the list once per offers() call
and replicates the filtering locally, per query. The listing carries
identity, dates and the technology stack, but no description field at
all — so each offer additionally gets one detail fetch on
/api/offers/{id}/{jobOfferUrl} with the `jobofferdetails` vendor
Accept header (flags-not-status semantics: isFound/isExpired arrive
with HTTP 200). See docs/hosts/solid.jobs.md.
"""
from __future__ import annotations

from typing import AsyncIterator
from urllib.parse import unquote, urlsplit

from . import http
from .base import JobBoard, JobOffer, parse_iso_datetime
from .searches import urls_for

_API_LIST_URL = "https://solid.jobs/api/offers?division=it"
# Without the vendor media type the endpoint 404s (ASP.NET content
# negotiation) — verified in docs/hosts/solid.jobs.md.
_LIST_HEADERS = {"Accept": "application/vnd.solidjobs.jobofferlist+json"}
_OFFER_URL = "https://solid.jobs/offer/{id}/{slug}"
# Details endpoint: same vendor-header gate, one request per offer.
_DETAILS_URL = "https://solid.jobs/api/offers/{id}/{slug}"
_DETAILS_HEADERS = {"Accept": "application/vnd.solidjobs.jobofferdetails+json"}

# URL-side remotePossible vocabulary (Zdalnie/Hybrydowo/Stacjonarnie)
# → API-side values the filter should match. The offer objects carry a
# finer vocabulary ("W całości", "Możliwa częściowo", "Brak", ...);
# "Dowolnie" (any work mode) satisfies every URL filter.
_REMOTE_URL_TO_API = {
    "Zdalnie": frozenset({"W całości", "Możliwa w całości", "Dowolnie"}),
    "Hybrydowo": frozenset({"Hybrydowo", "Możliwa częściowo", "Dowolnie"}),
    "Stacjonarnie": frozenset(
        {"Brak", "Stacjonarnie lub zdalnie", "Dowolnie"}
    ),
}


class SolidJobs(JobBoard):
    name = "solid.jobs"

    async def offers(self) -> AsyncIterator[JobOffer]:
        # Fetched lazily on the first pull (generators defer until the
        # consumer asks) and cached across the query loop: one request
        # per offers() call covers every query.
        listing: list | None = None
        for url in urls_for(self.name):
            if listing is None:
                listing = await http.http_get_json(
                    _API_LIST_URL, headers=_LIST_HEADERS,
                    ttl=http.LISTINGS_TTL,  # listing: fresh within the hour
                )
            params = _matrix_params(url)
            matches = [offer for offer in listing if _matches(offer, params)]
            # The array arrives sorted by last activity (~validTo desc),
            # not first publication — re-sort on validFrom.
            matches.sort(key=lambda o: parse_iso_datetime(o["validFrom"]),
                         reverse=True)
            for offer in matches:
                yield await _to_job_offer(offer)


def _matrix_params(url: str) -> dict[str, list[str]]:
    """Extract route matrix params (`/offers/it;k=v1,v2;...`) from a URL.

    Values are comma-separated and URL-decoded (`Krak%C3%B3w` → Kraków).
    """
    params: dict[str, list[str]] = {}
    path = urlsplit(url).path
    for segment in path.split(";")[1:]:
        key, sep, value = segment.partition("=")
        if sep:
            params[key] = [unquote(part) for part in value.split(",")]
    return params


def _matches(offer: dict, params: dict[str, list[str]]) -> bool:
    """Local replica of the SPA's client-side filter over the list."""
    if "categories" in params:
        if offer.get("mainCategory") not in params["categories"]:
            return False
    if "subcategories" in params:
        if offer.get("subCategory") not in params["subcategories"]:
            return False
    if "experiences" in params:
        if offer.get("experienceLevel") not in params["experiences"]:
            return False
    if "cities" in params:
        if offer.get("companyCity") not in params["cities"]:
            return False
    if "remotePossible" in params:
        allowed: set[str] = set()
        for value in params["remotePossible"]:
            # Unknown URL values fall back to a literal API-value match.
            allowed |= _REMOTE_URL_TO_API.get(value, frozenset({value}))
        if offer.get("remotePossible") not in allowed:
            return False
    return True


async def _to_job_offer(offer: dict) -> JobOffer:
    skills = offer.get("requiredSkills") or []
    return JobOffer(
        job_id=str(offer["id"]),
        jobboard_name=SolidJobs.name,
        position_name=offer["jobTitle"],
        company_name=offer["companyName"],
        url=_OFFER_URL.format(id=offer["id"], slug=offer["jobOfferUrl"]),
        published_at=parse_iso_datetime(offer["validFrom"]),
        # No renewal field exists anywhere on this host — verified in
        # docs/hosts/solid.jobs.md (listing + detail key sets).
        renewed_at=None,
        # All skill types count (expert/advanced/basic/nice-to-have);
        # requiredLanguages are excluded from the stack.
        technology_stack=[skill["name"] for skill in skills],
        description=await _description(offer),
    )


async def _description(offer: dict) -> str:
    """One detail fetch per offer — the listing has no description field.

    Flags arrive with HTTP 200 (flags-not-status semantics): not-found
    and expired offers carry isFound:false / isExpired:true with
    jobOfferDetails possibly null/empty."""
    detail = await http.http_get_json(
        _DETAILS_URL.format(id=offer["id"], slug=offer["jobOfferUrl"]),
        headers=_DETAILS_HEADERS,
    )
    if not detail.get("isFound") or detail.get("isExpired"):
        return ""
    details = detail.get("jobOfferDetails") or {}
    duties = details.get("jobDescription") or ""
    profile = details.get("candidateProfile") or ""
    if duties and profile:
        # the site's own JSON-LD composition (byte-identical, verified
        # 5/5 sampled offers) — the Polish joiner heading is hardcoded
        # by the site even on language:en offers
        return duties + "<br/><br/><strong>Kogo poszukujemy?</strong><br/>" + profile
    return duties or profile