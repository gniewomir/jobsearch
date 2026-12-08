"""Keyword-file parsing — config/AGENTS.md is the single source of truth
for the syntax; every rule described there is enforced as a fatal error
carrying `file:line` context, so a malformed config fails loudly at
load time instead of silently passing offers.

Line grammar (blank/# lines are skipped):
    value  = word | '"' anything '"'      # whitespace needs the quotes
    line   = value (('|' | ';') value)*   # '|' = OR, ';' = AND, never both

Whole-word matching semantics (also per config/AGENTS.md) live here
alongside the parser: a value matches when it appears as a whole word
(whitespace/punctuation-delimited), case-insensitive.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable

ANY = "any"  # values joined with '|'
ALL = "all"  # values joined with ';'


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


@lru_cache(maxsize=None)
def _any_pattern(values: tuple[str, ...]) -> re.Pattern[str]:
    """Relaxed alternation over all of a rule's values: any branch plus
    the right whole-word boundary; _whole_word_search verifies the left
    boundary per candidate. A match here is exactly "some value occurs
    whole-word" — at each position the engine backtracks through
    branches until one fits its right boundary (so 'java' still never
    matches inside 'javascript'). The values come from one parsed
    rule, so the cache stays bounded by the keyword config files."""
    branches = "|".join(re.escape(value) for value in values)
    return re.compile(rf"(?:{branches})(?![^\W_])", re.IGNORECASE)


@dataclass(frozen=True)
class KeywordRule:
    """One parsed line: values combined by `any` ('|') or `all` (';')."""

    relation: str  # ANY or ALL
    values: tuple[str, ...]

    def matches(self, texts: Iterable[str]) -> bool:
        """True when the rule is present in `texts`.

        Each text is scanned separately, so a phrase can never span two
        fields. For AND-lines every value just has to appear somewhere
        (each in its own field, independently of the others).

        Implementation note: `texts` are joined with "\\n" into one
        haystack and scanned once with precompiled relaxed patterns
        instead of once per value per text — matching is the hot loop
        over every stored offer, so this matters. The join is invisible
        to semantics: a keyword value cannot contain a newline (values
        are single config-file lines) and "\\n" is a word delimiter
        exactly like a string edge, so no match can span two fields and
        the whole-word boundary check behaves at the join as it does at
        string edges.
        """
        haystack = "\n".join(texts)
        if self.relation == ANY:
            return _whole_word_search(_any_pattern(self.values), haystack)
        return all(
            contains_keyword(haystack, value) for value in self.values
        )


def parse_keyword_file(path: Path) -> tuple[KeywordRule, ...]:
    """Parse a keyword config file, in file order.

    Raises FileNotFoundError when the file is missing and ValueError on
    the first syntax violation (both fatal per config/AGENTS.md).
    """
    if not path.is_file():
        raise FileNotFoundError(f"missing keyword config: {path}")
    rules: list[KeywordRule] = []
    for lineno, raw in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        rules.append(_parse_line(path, lineno, line))
    return tuple(rules)


def _parse_line(path: Path, lineno: int, line: str) -> KeywordRule:
    if "|" in line and ";" in line:
        raise ValueError(f"{path.name}:{lineno}: line cannot mix '|' and ';': {line!r}")
    if "|" in line:
        return KeywordRule(ANY, _parse_values(path, lineno, line, "|"))
    if ";" in line:
        return KeywordRule(ALL, _parse_values(path, lineno, line, ";"))
    return KeywordRule(ANY, (_parse_value(path, lineno, line),))


def _parse_values(path: Path, lineno: int, line: str, separator: str) -> tuple[str, ...]:
    tokens = _split_outside_quotes(line, separator)
    return tuple(_parse_value(path, lineno, token) for token in tokens)


def _split_outside_quotes(line: str, separator: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    in_quotes = False
    for char in line:
        if char == '"':
            in_quotes = not in_quotes
            current.append(char)
        elif char == separator and not in_quotes:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def _parse_value(path: Path, lineno: int, token: str) -> str:
    where = f"{path.name}:{lineno}"
    value = token.strip()
    if not value:
        raise ValueError(f"{where}: empty value in {token!r}")
    if '"' in value:
        if (
            len(value) < 2
            or value[0] != '"'
            or value[-1] != '"'
            or '"' in value[1:-1]
        ):
            raise ValueError(
                f"{where}: misquoted value {value!r}"
                " (wrap the whole value in double quotes)"
            )
        value = value[1:-1]
        if not value:
            raise ValueError(f"{where}: empty value in {token!r}")
        return value
    if any(char.isspace() for char in value):
        raise ValueError(
            f"{where}: unquoted value contains whitespace: {value!r}"
            " (wrap it in double quotes)"
        )
    return value
