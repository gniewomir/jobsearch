"""Offer scoring — rank deduplicated offers by vote_up/vote_down keyword hits.

The score calculator walks vote_up.txt (+1 per matching line) and vote_down.txt
(-1 per matching line) over position name, company name and every
technology, then yields offers highest score first. Package contract
in AGENTS.md.
"""
from .scorer import VOTE_UP, VOTE_DOWN, ScoreCalculator

__all__ = [
    "VOTE_UP",
    "VOTE_DOWN",
    "ScoreCalculator",
]