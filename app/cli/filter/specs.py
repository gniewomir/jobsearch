"""Concrete specifications — one class per keyword config section.

All of them are acceptance criteria (see base.py). The scanned text
scope follows each file's context:
    * *_title   → position_name
    * *_company → company_name
    * *_tech, whitelist → position_name + company_name + every technology

The keyword specs run over any TextualOffer (base.py) — scrape-time
JobOffers in the pipeline and stored OfferRecords in the pipeline's
retroactive re-filter of the database.

Parsed keyword rules come from app.config (ADR 0006): constructors
accept an optional rules tuple and default via ensure_config().

Seniority is the exception: it reads the canonical seniority list from
SearchConfig, not a keyword file, and needs offer.seniority — a field
only JobOffer carries — so it is not a KeywordSpec and stays
scrape-time-only (seniority is not persisted).
"""
from __future__ import annotations

from abc import abstractmethod
from typing import Iterable

from app.cli.jobboards import JobOffer
from app.config import KeywordRule, ensure_config

from .base import KeywordSpec, TextualOffer, offer_texts


class _Blacklist(KeywordSpec):
    """Shared blacklist behaviour: satisfied ⇔ NO rule matches."""

    NAME: str  # stats-friendly identifier

    def __init__(self, rules: tuple[KeywordRule, ...] | None = None) -> None:
        self.name = type(self).NAME
        self.rules = rules if rules is not None else getattr(ensure_config(), self.name)

    def is_satisfied_by(self, offer: TextualOffer) -> bool:
        return not any(rule.matches(self._texts(offer)) for rule in self.rules)

    @abstractmethod
    def _texts(self, offer: TextualOffer) -> Iterable[str]:
        """The text fields this blacklist scans."""


class BlacklistTitle(_Blacklist):
    """Satisfied when the position name contains no blacklisted keyword."""

    NAME = "blacklist_title"

    def _texts(self, offer: JobOffer) -> Iterable[str]:
        return (offer.position_name,)


class BlacklistCompany(_Blacklist):
    """Satisfied when the company name contains no blacklisted keyword."""

    NAME = "blacklist_company"

    def _texts(self, offer: JobOffer) -> Iterable[str]:
        return (offer.company_name,)


class BlacklistTech(_Blacklist):
    """Satisfied when no blacklisted tech keyword appears anywhere in the
    offer text (position name, company name, technology stack)."""

    NAME = "blacklist_tech"

    def _texts(self, offer: JobOffer) -> Iterable[str]:
        return offer_texts(offer)


class Whitelist(KeywordSpec):
    """Satisfied when at least one whitelist line matches the offer text
    (lines are alternatives; '|'/';' semantics within a line per
    config/AGENTS.md). An empty whitelist demands nothing."""

    NAME = "whitelist"

    def __init__(self, rules: tuple[KeywordRule, ...] | None = None) -> None:
        self.name = self.NAME
        self.rules = rules if rules is not None else ensure_config().whitelist

    def is_satisfied_by(self, offer: TextualOffer) -> bool:
        if not self.rules:
            return True  # an empty whitelist demands nothing
        return any(rule.matches(offer_texts(offer)) for rule in self.rules)


class Seniority:
    """Satisfied when the offer's canonical seniority intersects the
    configured list (ADR 0002). An unrestricted seniority (config key
    absent) demands nothing; an offer with empty seniority is dropped
    when the list is non-empty (deterministic filtering of unknown
    levels).

    Not a KeywordSpec: it reads SearchConfig.seniority rather than a
    keyword file and needs offer.seniority — a field only JobOffer
    carries — so it stays typed on JobOffer and takes no part in the
    retroactive re-filter of stored offers (which have no seniority
    persisted).
    """

    def __init__(self, allowed: Iterable[str] | None = None) -> None:
        self.name = "seniority"
        self.allowed = frozenset(
            allowed if allowed is not None else (ensure_config().search.seniority or ())
        )

    def is_satisfied_by(self, offer: JobOffer) -> bool:
        if not self.allowed:
            return True
        return bool(self.allowed.intersection(offer.seniority))
