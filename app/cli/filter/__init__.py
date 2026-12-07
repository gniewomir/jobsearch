"""Offer-filtering specifications — one class per keyword config file.

Each specification is an acceptance criterion: `is_satisfied_by(offer)`
is True ⇔ the offer passes that filter, so the consumer combines them
with `all()`. Config syntax lives in config/AGENTS.md, package contract
in AGENTS.md; syntax violations fail fatally at construction time.
"""
from .base import KeywordSpec, TextualOffer, contains_keyword, offer_texts
from .rules import KeywordRule, parse_keyword_file
from .specs import (
    BlacklistCompany,
    BlacklistTech,
    BlacklistTitle,
    Seniority,
    Whitelist,
)

__all__ = [
    "BlacklistCompany",
    "BlacklistTech",
    "BlacklistTitle",
    "KeywordRule",
    "KeywordSpec",
    "Seniority",
    "TextualOffer",
    "Whitelist",
    "contains_keyword",
    "offer_texts",
    "parse_keyword_file",
]