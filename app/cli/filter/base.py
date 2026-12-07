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

import re
from abc import ABC, abstractmethod
from functools import lru_cache
from typing import Iterable, Protocol

from app.cli.jobboards import JobOffer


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


def contains_keyword(text: str, keyword: str) -> bool:
    """True when `keyword` occurs in `text` as a whole word, case-insensitive.

    A match must be delimited by whitespace/punctuation (or the string
    edges) on both sides, so "java" matches "Senior Java Developer" but
    not "javascript". Underscore counts as a delimiter (it is
    punctuation); letters/digits — Unicode-aware, Polish diacritics
    included — do not.

    Implementation: scans with a relaxed pattern (the literal plus the
    right boundary only — it starts with the keyword literal, keeping
    re's literal-prefix fast scan enabled, ~3.5x faster than scanning
    with a leading lookbehind) and verifies the left boundary per
    candidate, see _prepattern/_whole_word_search.
    """
    return _whole_word_search(_prepattern(keyword), text)


@lru_cache(maxsize=None)
def _prepattern(keyword: str) -> re.Pattern[str]:
    """Relaxed whole-word pattern for one keyword: the literal plus the
    right whole-word boundary, no left boundary — _whole_word_search
    verifies it per candidate.

    Starting with the literal (instead of the equivalent leading
    lookbehind) keeps re's literal-prefix fast scan enabled; keywords
    come only from the bounded keyword config files, so the cache
    never grows without bound."""
    return re.compile(rf"{re.escape(keyword)}(?![^\W_])", re.IGNORECASE)


# a letter or a digit — exactly the chars [^\W_] that must NOT surround
# a whole-word match (underscore does not count: it is a delimiter)
_WORD_CHAR = re.compile(r"[^\W_]")


def _whole_word_search(pattern: re.Pattern[str], text: str) -> bool:
    """True when `pattern` — a relaxed _prepattern-style pattern (a
    literal or an alternation of literals plus the right whole-word
    boundary, IGNORECASE) — matches somewhere in `text` whose left
    whole-word boundary also holds.

    Every position a fully-guarded two-sided pattern would match at is
    found by the relaxed scan (it drops guards only), and every
    candidate found here is either genuinely whole-word (verified
    against text[start - 1] with the very same word-character class)
    or skipped, with the scan resuming one character later — no genuine
    occurrence can start inside a skipped candidate's first position,
    so nothing is missed."""
    search = pattern.search
    position = 0
    while (match := search(text, position)) is not None:
        start = match.start()
        if start == 0 or _WORD_CHAR.fullmatch(text[start - 1]) is None:
            return True
        position = start + 1
    return False