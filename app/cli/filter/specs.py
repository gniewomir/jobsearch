"""Concrete specifications — one class per keyword config file.

All of them are acceptance criteria (see base.py). The scanned text
scope follows each file's context:
    * *_title   → position_name
    * *_company → company_name
    * *_tech, whitelist → position_name + company_name + every technology

The keyword specs run over any TextualOffer (base.py) — scrape-time
JobOffers in the pipeline and stored OfferRecords in the pipeline's
retroactive re-filter of the database.

Seniority is the exception: it reads the canonical seniority list from
config/config.yaml (ADR 0002), not a keyword txt file, and needs
offer.seniority — a field only JobOffer carries — so it is not a
KeywordSpec and stays scrape-time-only (seniority is not persisted).

Score-affecting vote_up.txt/vote_down.txt are out of scope for now.
"""
from __future__ import annotations

from abc import abstractmethod
from pathlib import Path
from typing import Iterable

from app.cli.jobboards import JobOffer

from .base import KeywordSpec, TextualOffer, offer_texts
from .rules import CONFIG_DIR, parse_keyword_file

BLACKLIST_TITLE = CONFIG_DIR / "blacklist_title.txt"
BLACKLIST_COMPANY = CONFIG_DIR / "blacklist_company.txt"
BLACKLIST_TECH = CONFIG_DIR / "blacklist_tech.txt"
WHITELIST = CONFIG_DIR / "whitelist.txt"


class _Blacklist(KeywordSpec):
    """Shared blacklist behaviour: satisfied ⇔ NO rule matches."""

    DEFAULT_PATH: Path  # the file this spec is built from

    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else type(self).DEFAULT_PATH
        self.name = self.path.stem  # stats-friendly identifier
        self.rules = parse_keyword_file(self.path)

    def is_satisfied_by(self, offer: TextualOffer) -> bool:
        return not any(rule.matches(self._texts(offer)) for rule in self.rules)

    @abstractmethod
    def _texts(self, offer: TextualOffer) -> Iterable[str]:
        """The text fields this blacklist scans."""


class BlacklistTitle(_Blacklist):
    """Satisfied when the position name contains no blacklisted keyword."""

    DEFAULT_PATH = BLACKLIST_TITLE

    def _texts(self, offer: JobOffer) -> Iterable[str]:
        return (offer.position_name,)


class BlacklistCompany(_Blacklist):
    """Satisfied when the company name contains no blacklisted keyword."""

    DEFAULT_PATH = BLACKLIST_COMPANY

    def _texts(self, offer: JobOffer) -> Iterable[str]:
        return (offer.company_name,)


class BlacklistTech(_Blacklist):
    """Satisfied when no blacklisted tech keyword appears anywhere in the
    offer text (position name, company name, technology stack)."""

    DEFAULT_PATH = BLACKLIST_TECH

    def _texts(self, offer: JobOffer) -> Iterable[str]:
        return offer_texts(offer)


class Whitelist(KeywordSpec):
    """Satisfied when at least one whitelist line matches the offer text
    (lines are alternatives; '|'/';' semantics within a line per
    config/AGENTS.md). An empty whitelist file demands nothing."""

    DEFAULT_PATH = WHITELIST

    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else self.DEFAULT_PATH
        self.name = self.path.stem  # stats-friendly identifier
        self.rules = parse_keyword_file(self.path)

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

    Not a KeywordSpec: it reads config.yaml rather than a keyword
    file and needs offer.seniority — a field only JobOffer carries —
    so it stays typed on JobOffer and takes no part in the
    retroactive re-filter of stored offers (which have no seniority
    persisted).
    """

    def __init__(self, allowed: Iterable[str] | None = None) -> None:
        from app.cli.jobboards.queries import get

        self.name = "seniority"
        self.allowed = frozenset(
            allowed if allowed is not None else (get().seniority or ())
        )

    def is_satisfied_by(self, offer: JobOffer) -> bool:
        if not self.allowed:
            return True
        return bool(self.allowed.intersection(offer.seniority))