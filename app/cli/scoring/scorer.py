"""Offer scoring — vote_up keywords up, vote_down keywords down.

Each vote_up.txt/vote_down.txt line is one scoring rule (syntax and
matching semantics per config/AGENTS.md, parsed by app.cli.filter.rules): a
line that matches the offer text adds +1 (vote_up) or -1 (vote_down), and a
line counts once no matter how many of its values appear. The scanned
text scope is the filter package's scope (position name, company name
and every technology) plus the offer description (markdown by scoring
time — descriptions are normalized before they are stored).

Scoring runs over stored offers after every scraping run, so a change
to the keyword files propagates to offers from earlier runs too;
best-first ordering happens in SQL (ORDER BY score DESC) when offers
are listed, not here.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.cli.filter import KeywordRule, parse_keyword_file
from app.cli.filter.rules import CONFIG_DIR

VOTE_UP = CONFIG_DIR / "vote_up.txt"
VOTE_DOWN = CONFIG_DIR / "vote_down.txt"


class Scorable(Protocol):
    """The fields score matching is defined over.

    Structural: any object with these attributes scores — the pipeline
    scores stored OfferRecords, and nothing in app/db needs to know.
    """

    position_name: str
    company_name: str
    technology_stack: list[str]
    description: str


def score_texts(offer: Scorable) -> list[str]:
    """Every text field score matching is defined over."""
    return [offer.position_name, offer.company_name, *offer.technology_stack, offer.description]


class ScoreCalculator:
    """Scores offers against vote_up/vote_down keyword lines.

    Contract:
    * score() returns +1 per matching vote_up line, -1 per matching
      vote_down line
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

    def score(self, offer: Scorable) -> int:
        """+1 per matching vote_up line, -1 per matching vote_down line."""
        texts = score_texts(offer)
        return sum(rule.matches(texts) for rule in self.vote_up_rules) - sum(
            rule.matches(texts) for rule in self.vote_down_rules
        )