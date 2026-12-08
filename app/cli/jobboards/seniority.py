"""Canonical seniority ladder and silent folds (ADR 0002).

Config vocabulary:
  junior | mid | senior | lead | manager | head | executive

Silent folds (no warnings):
  junior    ← trainee, intern, Staż, assistant
  senior    ← expert
  executive ← c_level
  mid       ← Regular (solid.jobs), medium (bulldogjob)

Query-side expansion maps a config value to the board-specific values
that should be requested; data-side normalization maps board offer
data back onto the canonical ladder for the post-scrape filter.
"""
from __future__ import annotations

import re

# Re-exported from app.config so board modules keep using sen.CANONICAL.
from app.config import CANONICAL

__all__ = ["CANONICAL"]

# Board/data aliases → canonical value (case-insensitive lookup keys).
_DATA_TO_CANONICAL: dict[str, str] = {
    "junior": "junior",
    "trainee": "junior",
    "intern": "junior",
    "staż": "junior",
    "staz": "junior",
    "assistant": "junior",
    "mid": "mid",
    "medium": "mid",
    "regular": "mid",
    "senior": "senior",
    "expert": "senior",
    "lead": "lead",
    "manager": "manager",
    "head": "head",
    "executive": "executive",
    "c_level": "executive",
    "c-level": "executive",
}

# Config value → theprotocol.it positionLevelIds (incl. silent folds).
THEPROTOCOL_IDS: dict[str, list[int]] = {
    "junior": [1, 3, 17],       # trainee, assistant, junior
    "mid": [4],
    "senior": [18, 19],         # senior, expert
    "lead": [5],
    "manager": [20],
    "head": [6],
    "executive": [21],
}

# Config value → justjoin.it experienceLevels (incl. silent folds).
JUSTJOIN_VALUES: dict[str, list[str]] = {
    "junior": ["intern", "junior"],
    "mid": ["mid"],
    "senior": ["senior"],
    "lead": [],                 # unmappable
    "manager": ["manager"],
    "head": [],                 # unmappable
    "executive": ["c_level"],
}

# Config value → nofluffjobs / eldorado query values.
# Eldorado closed set: junior|mid|senior|lead|c_level|intern|other
# NFJ reads its set from autocomplete at runtime; same fold rules.
ELDO_NFJ_VALUES: dict[str, list[str]] = {
    "junior": ["intern", "junior"],
    "mid": ["mid"],
    "senior": ["senior"],
    "lead": ["lead"],
    "manager": [],              # unmappable on eldorado
    "head": [],                 # unmappable
    "executive": ["c_level"],
}

# Config value → solid.jobs experienceLevel values.
SOLID_VALUES: dict[str, list[str]] = {
    "junior": ["Junior", "Staż"],
    "mid": ["Regular"],
    "senior": ["Senior"],
    "lead": [],
    "manager": [],
    "head": [],
    "executive": [],
}

# Config value → bulldogjob experienceLevel values.
BULLDOG_VALUES: dict[str, list[str]] = {
    "junior": ["junior", "intern"],
    "mid": ["medium"],
    "senior": ["senior"],
    "lead": ["lead"],
    "manager": [],
    "head": [],
    "executive": [],
}


def normalize(value: str) -> str | None:
    """Map a board-side seniority string onto the canonical ladder, or
    None when the value falls outside the ladder (e.g. 'other', 'blue
    collar'). Matching is case-insensitive; also accepts parenthetical
    tokens inside localized labels (pracuj: 'Senior specialist (Senior)')."""
    text = value.strip()
    if not text:
        return None
    direct = _DATA_TO_CANONICAL.get(text.lower())
    if direct is not None:
        return direct
    # Parenthetical canonical token, e.g. "(Senior)" / "(mid)".
    match = re.search(r"\(([^)]+)\)", text)
    if match:
        inner = _DATA_TO_CANONICAL.get(match.group(1).strip().lower())
        if inner is not None:
            return inner
    # Whole-word scan for known aliases inside longer labels.
    lowered = text.lower()
    for alias, canonical in sorted(
        _DATA_TO_CANONICAL.items(), key=lambda kv: -len(kv[0])
    ):
        if re.search(rf"(?<![^\W_]){re.escape(alias)}(?![^\W_])", lowered):
            return canonical
    return None


def normalize_many(values) -> list[str]:
    """Normalize an iterable of board-side seniority values; preserve
    order, drop unknowns and duplicates."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in values or []:
        if not isinstance(raw, str):
            continue
        canonical = normalize(raw)
        if canonical is None or canonical in seen:
            continue
        seen.add(canonical)
        out.append(canonical)
    return out


def expand(config_values: list[str], table: dict[str, list]) -> list:
    """Expand canonical config values through a board-specific table.

    Returns the flat list of board values to request. Values that map
    to an empty list are unmappable on that board — callers should warn
    and skip them (the post-filter still enforces the full config list).
    """
    out: list = []
    seen: set = set()
    for value in config_values:
        for board_value in table.get(value, []):
            if board_value in seen:
                continue
            seen.add(board_value)
            out.append(board_value)
    return out


def unmappable(config_values: list[str], table: dict[str, list]) -> list[str]:
    """Config values that have no board-side representation in `table`."""
    return [value for value in config_values if not table.get(value)]
