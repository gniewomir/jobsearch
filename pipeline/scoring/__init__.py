"""Offer scoring — rank deduplicated offers by green/red keyword hits.

The score calculator walks green.txt (+1 per matching line) and red.txt
(-1 per matching line) over position name, company name and every
technology, then yields offers highest score first. Package contract
in AGENTS.md.
"""
from .scorer import GREEN, RED, ScoreCalculator

__all__ = [
    "GREEN",
    "RED",
    "ScoreCalculator",
]