"""Keyword-file parsing — config/AGENTS.md is the single source of truth
for the syntax; every rule described there is enforced as a fatal error
carrying `file:line` context, so a malformed config fails loudly at
specification-construction time instead of silently passing offers.

Line grammar (blank/# lines are skipped):
    value  = word | '"' anything '"'      # whitespace needs the quotes
    line   = value (('|' | ';') value)*   # '|' = OR, ';' = AND, never both
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .base import contains_keyword

CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"

ANY = "any"  # values joined with '|'
ALL = "all"  # values joined with ';'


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
        """
        present = (any(contains_keyword(text, value) for text in texts) for value in self.values)
        return any(present) if self.relation == ANY else all(present)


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