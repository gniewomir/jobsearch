"""Offer scoring — vote_up keywords up, vote_down keywords down.

Each vote_up/vote_down keyword line is one scoring rule (syntax and
matching semantics per config/AGENTS.md, parsed by app.config): a
line that matches the offer text adds +1 (vote_up) or -1 (vote_down), and a
line counts once no matter how many of its values appear. The scanned
text scope is the filter package's scope (position name, company name
and every technology) plus the offer description (markdown by scoring
time — descriptions are normalized before they are stored).

Parsed keyword rules come from app.config (ADR 0006): constructors
accept optional rule tuples and default via ensure_config().

Scoring runs over stored offers after every scraping run, so a change
to the keyword files propagates to offers from earlier runs too;
best-first ordering happens in SQL (ORDER BY score DESC) when offers
are listed, not here.

Besides the keyword lines, every score carries a recency component:
an offer published (or renewed) today scores +7 and loses 1 point per
day since publication — 7 - age in calendar days, negative once the
offer is older than a week (renewal re-anchors freshness, mirroring
the pipeline's effective date). Offers with no known publication or
renewal date get no recency component.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, Protocol

from app.config import KeywordRule, ensure_config

# recency component: +7 for an offer published (or renewed) today,
# -1 per calendar day since publication
RECENCY_TODAY_POINTS = 7
RECENCY_POINTS_PER_DAY = 1


class Scorable(Protocol):
    """The fields score matching is defined over.

    Structural: any object with these attributes scores — the pipeline
    scores stored OfferRecords, and nothing in app/db needs to know.
    """

    position_name: str
    company_name: str
    technology_stack: list[str]
    description: str
    # first publication, if it can be established — recency is scored over it
    published_at: datetime | None
    # renewal date, if it can be established — a renewed offer counts as re-published
    renewed_at: datetime | None


def score_texts(offer: Scorable) -> list[str]:
    """Every text field score matching is defined over."""
    return [offer.position_name, offer.company_name, *offer.technology_stack, offer.description]


def recency_points(offer: Scorable, now: datetime) -> int:
    """+7 if published (or renewed) today, -1 per day since publication.

    Age is measured in calendar days off the effective date — renewed_at
    when the offer was renewed, else published_at, mirroring the
    pipeline's effective date: renewal re-anchors freshness, so a
    re-published offer counts as fresh again. Offers with no known
    date get 0. Can go negative once the offer is older than a week —
    no offer is dropped and stale offers sort last.
    """
    effective_at = offer.renewed_at if offer.renewed_at is not None else offer.published_at
    if effective_at is None:
        return 0
    days_since_publication = (now.date() - effective_at.date()).days
    return RECENCY_TODAY_POINTS - RECENCY_POINTS_PER_DAY * days_since_publication


class ScoreCalculator:
    """Scores offers against vote_up/vote_down keyword lines and recency.

    Contract:
    * score() returns +1 per matching vote_up line, -1 per matching
      vote_down line, plus the recency component (+7 published today,
      -1 per day since; 0 when no date is known)
    * no offer is dropped: scores can be zero or negative
    """

    def __init__(
        self,
        vote_up_rules: tuple[KeywordRule, ...] | None = None,
        vote_down_rules: tuple[KeywordRule, ...] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        if vote_up_rules is None or vote_down_rules is None:
            cfg = ensure_config()
            if vote_up_rules is None:
                vote_up_rules = cfg.vote_up
            if vote_down_rules is None:
                vote_down_rules = cfg.vote_down
        self.vote_up_rules: tuple[KeywordRule, ...] = vote_up_rules
        self.vote_down_rules: tuple[KeywordRule, ...] = vote_down_rules
        # clock for recency scoring, injectable for deterministic tests
        self.now = now if now is not None else datetime.now

    def score(self, offer: Scorable) -> int:
        """+1 per matching vote_up line, -1 per matching vote_down line, plus recency."""
        texts = score_texts(offer)
        return (
            sum(rule.matches(texts) for rule in self.vote_up_rules)
            - sum(rule.matches(texts) for rule in self.vote_down_rules)
            + recency_points(offer, self.now())
        )
