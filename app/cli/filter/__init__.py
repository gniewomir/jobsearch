"""Offer-filtering specifications — one class per keyword config section.

Each specification is an acceptance criterion: `is_satisfied_by(offer)`
is True ⇔ the offer passes that filter, so the consumer combines them
with `all()`. Keyword rules come from app.config (ADR 0006); config
syntax lives in config/AGENTS.md, package contract in AGENTS.md.
"""
from .base import KeywordSpec, TextualOffer, offer_texts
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
    "KeywordSpec",
    "Seniority",
    "TextualOffer",
    "Whitelist",
    "offer_texts",
]
