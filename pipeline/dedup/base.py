"""Shared dedup primitives: the merged-offer dataclass and slugify.

slugify defines offer identity for deduplication: trimmed text with
Polish diacritics transliterated to ASCII, case-folded, and every run
of non-alphanumerics collapsed to a single hyphen ("Żubr" -> "zubr"),
so the same name rendered differently by two boards compares equal.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime

from pipeline.jobboards import JobOffer

# ł/Ł are the only Polish letters NFKD cannot decompose, so they need an
# explicit map; the rest (ą, ę, ś, ...) lose their combining marks below.
_TRANSLIT = str.maketrans("Łł", "Ll")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    """Trimmed, ASCII-normalized identity form of `text`.

    Transliterates Polish diacritics (plus anything NFKD-decomposable,
    e.g. ü -> u), case-folds, and collapses each run of non-alphanumerics
    into one hyphen: "Zühlke Sp. z o.o." -> "zuhlke-sp-z-o-o".
    """
    decomposed = unicodedata.normalize("NFKD", text.strip().translate(_TRANSLIT))
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM.sub("-", ascii_only.casefold()).strip("-")


@dataclass(frozen=True)
class DeduplicatedJobOffer:
    """One duplicate set: the first occurrence's properties with every
    unique url the offer was encountered under (first occurrence first)."""

    # jobboard id for the first occurrence of the job offer
    job_id: str
    # name of the jobboard of the first occurrence
    jobboard_name: str
    position_name: str
    company_name: str
    # every url this offer was encountered under, unique, first occurrence first
    urls: list[str]
    # first publication, if it can be established
    published_at: datetime | None = None
    # renewal date, if it can be established
    renewed_at: datetime | None = None
    # technology stack, if it can be established - both required and optional technologies
    technology_stack: list[str] = field(default_factory=list)
    # job description, if it can be established - raw HTML for some hosts,
    # empty when not extracted (first occurrence's description)
    description: str = ""
    score: int = 0

    @classmethod
    def from_offer(cls, offer: JobOffer, urls: list[str]) -> DeduplicatedJobOffer:
        """First occurrence `offer` extended with every duplicate url."""
        return cls(
            job_id=offer.job_id,
            jobboard_name=offer.jobboard_name,
            position_name=offer.position_name,
            company_name=offer.company_name,
            urls=urls,
            published_at=offer.published_at,
            renewed_at=offer.renewed_at,
            technology_stack=list(offer.technology_stack),
            description=offer.description,
            score=offer.score,
        )