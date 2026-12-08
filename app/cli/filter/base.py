"""Shared specification interface for offer filtering.

A specification is an *acceptance criterion*: `is_satisfied_by(offer)`
is True exactly when the offer passes that filter — blacklist specs are
satisfied by clean offers, whitelist specs by offers that mention a
required keyword. Combining specs with `all()` therefore yields the
final keep/skip decision.

Keyword specs are typed against TextualOffer — the three text fields
keyword matching is defined over — not against a concrete offer type:
scrape-time JobOffers and stored OfferRecords (the pipeline re-filters
stored offers after every run, like it re-scores them) satisfy it
structurally, same trick as Scorable in app/cli/scoring.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Protocol


class TextualOffer(Protocol):
    """The text fields keyword matching is defined over.

    Structural, so both pipeline DTOs (JobOffer) and stored records
    (app/db OfferRecord) qualify — the pipeline re-applies keyword
    specs to offers already in the database.
    """

    position_name: str
    company_name: str
    technology_stack: list[str]


class KeywordSpec(ABC):
    """A keyword-config-driven acceptance criterion for a TextualOffer."""

    @abstractmethod
    def is_satisfied_by(self, offer: TextualOffer) -> bool:
        """True when the offer passes this filter."""


def offer_texts(offer: TextualOffer) -> list[str]:
    """Every text field keyword matching is defined over."""
    return [offer.position_name, offer.company_name, *offer.technology_stack]
