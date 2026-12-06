"""Offer scoring — vote_up keywords up, vote_down keywords down.

Each vote_up.txt/vote_down.txt line is one scoring rule (syntax and
matching semantics per config/AGENTS.md, parsed by pipeline.filter.rules): a
line that matches the offer text adds +1 (vote_up) or -1 (vote_down), and a
line counts once no matter how many of its values appear. The scanned
text scope is the filter package's scope (position name, company name
and every technology) plus the offer description (markdown by scoring
time — cli.py normalizes descriptions before dedup).
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Iterable, Iterator

from pipeline.dedup import DeduplicatedJobOffer
from pipeline.filter import KeywordRule, parse_keyword_file
from pipeline.filter.rules import CONFIG_DIR

VOTE_UP = CONFIG_DIR / "vote_up.txt"
VOTE_DOWN = CONFIG_DIR / "vote_down.txt"


def score_texts(offer: DeduplicatedJobOffer) -> list[str]:
    """Every text field score matching is defined over."""
    return [offer.position_name, offer.company_name, *offer.technology_stack, offer.description]


class ScoreCalculator:
    """Scores DeduplicatedJobOffers and yields them best-first.

    Contract:
    * sort_by_score() consumes the whole input, then lazily yields one
      DeduplicatedJobOffer per input offer, highest score first — a
      global order is only known once every offer has been seen, so the
      generator emits results after scoring finishes
    * every yielded offer carries its score in the score field
    * ties keep input (first-occurrence) order — the sort is stable
    * no offer is dropped: scores can be zero or negative
    """

    def __init__(
        self,
        vote_up_path: Path | None = None,
        vote_down_path: Path | None = None,
    ) -> None:
        self.vote_up_path = vote_up_path if vote_up_path is not None else VOTE_UP
        self.vote_down_path = vote_down_path if vote_down_path is not None else VOTE_DOWN
        self.vote_up_rules: tuple[KeywordRule, ...] = parse_keyword_file(self.vote_up_path)
        self.vote_down_rules: tuple[KeywordRule, ...] = parse_keyword_file(self.vote_down_path)

    def score(self, offer: DeduplicatedJobOffer) -> int:
        """+1 per matching vote_up line, -1 per matching vote_down line."""
        texts = score_texts(offer)
        return sum(rule.matches(texts) for rule in self.vote_up_rules) - sum(
            rule.matches(texts) for rule in self.vote_down_rules
        )

    def sort_by_score(
        self, offers: Iterable[DeduplicatedJobOffer]
    ) -> Iterator[DeduplicatedJobOffer]:
        """Yield every offer with its score set, highest score first."""
        scored = (replace(offer, score=self.score(offer)) for offer in offers)
        yield from sorted(scored, key=lambda offer: offer.score, reverse=True)