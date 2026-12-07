"""Offer scoring — score stored offers by vote_up/vote_down keyword hits and recency.

The score calculator walks vote_up.txt (+1 per matching line) and vote_down.txt
(-1 per matching line) over position name, company name, every technology and
the description, and adds a recency component: +7 for an offer published (or
renewed) today, -1 per calendar day since publication. Package contract in
AGENTS.md.
"""
from .scorer import RECENCY_POINTS_PER_DAY, RECENCY_TODAY_POINTS, VOTE_UP, VOTE_DOWN, ScoreCalculator, recency_points

__all__ = [
    "RECENCY_POINTS_PER_DAY",
    "RECENCY_TODAY_POINTS",
    "VOTE_UP",
    "VOTE_DOWN",
    "ScoreCalculator",
    "recency_points",
]