"""Shared specification interface for offer filtering.

A specification is an *acceptance criterion*: `is_satisfied_by(offer)`
is True exactly when the offer passes that filter — blacklist specs are
satisfied by clean offers, whitelist specs by offers that mention a
required keyword. Combining specs with `all()` therefore yields the
final keep/skip decision.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Iterable

from pipeline.jobboards import JobOffer


class KeywordSpec(ABC):
    """A keyword-config-driven acceptance criterion for a JobOffer."""

    @abstractmethod
    def is_satisfied_by(self, offer: JobOffer) -> bool:
        """True when the offer passes this filter."""


def offer_texts(offer: JobOffer) -> list[str]:
    """Every text field keyword matching is defined over."""
    return [offer.position_name, offer.company_name, *offer.technology_stack]


def contains_keyword(text: str, keyword: str) -> bool:
    """True when `keyword` occurs in `text` as a whole word, case-insensitive.

    A match must be delimited by whitespace/punctuation (or the string
    edges) on both sides, so "java" matches "Senior Java Developer" but
    not "javascript". Underscore counts as a delimiter (it is
    punctuation); letters/digits — Unicode-aware, Polish diacritics
    included — do not.
    """
    pattern = rf"(?<![^\W_]){re.escape(keyword)}(?![^\W_])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None