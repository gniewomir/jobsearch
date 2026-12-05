"""Offer deduplication — collapse the same job posted across boards.

The deduplicator groups offers by trimmed-and-slugified (company,
position) identity, keeps the first occurrence's properties (input
order) and collects every unique url the job was encountered under.
Package contract in AGENTS.md.
"""
from .base import DeduplicatedJobOffer, slugify
from .deduplicator import OfferDeduplicator

__all__ = [
    "DeduplicatedJobOffer",
    "OfferDeduplicator",
    "slugify",
]