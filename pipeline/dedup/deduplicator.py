"""Offer deduplication — grouping identical (company, position) pairs.

Identity is the (slugified company, slugified position) pair; lookup
goes through a dict keyed by that pair, so grouping n offers costs one
slugification of each field and an O(1) hash hit per offer. Each group
keeps the first occurrence's properties (input order) and collects
every unique url the job was encountered under.
"""
from __future__ import annotations

from typing import Iterable, Iterator

from pipeline.jobboards import JobOffer

from .base import DeduplicatedJobOffer, slugify

# dict value: the first occurrence plus every url of the set, in order
_Group = tuple[JobOffer, list[str]]


class OfferDeduplicator:
    """Groups JobOffers that advertise the same job at the same company.

    Contract:
    * deduplicate() consumes the whole input, then lazily yields one
      DeduplicatedJobOffer per duplicate set — a duplicate set is only
      final once every offer has been seen, so the generator emits
      results after grouping finishes
    * result order follows first occurrence
    * offers without duplicates are yielded too, as single-element sets
    """

    def deduplicate(
        self, offers: Iterable[JobOffer]
    ) -> Iterator[DeduplicatedJobOffer]:
        """Yield one DeduplicatedJobOffer per duplicate set in `offers`."""
        groups: dict[tuple[str, str], _Group] = {}
        for offer in offers:
            key = (slugify(offer.company_name), slugify(offer.position_name))
            group = groups.get(key)
            if group is None:
                groups[key] = (offer, [offer.url])
            elif offer.url not in group[1]:  # the same url twice is not a new duplicate
                group[1].append(offer.url)
        for first, urls in groups.values():
            yield DeduplicatedJobOffer.from_offer(first, urls)