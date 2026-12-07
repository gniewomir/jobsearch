"""Canonical search config — config/config.yaml is the single source
of truth for what each board scrapes (ADR 0002).

The file is board-agnostic: depth_days, city, technologies, seniority.
Every criterion key is optional — an absent key means "unrestricted"
for that dimension (ADR 0002, amended 2026-12-07); a key that is
present must be valid and non-empty (an empty list is a fatal error,
not "unrestricted"). Each board module resolves these values against
its own vocabularies and generates its queries. A malformed file or
unknown canonical seniority value is a fatal error; board-specific
tech skips are reported as warnings by the board modules, never
silent.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from .seniority import CANONICAL

CONFIG_YAML = Path(__file__).resolve().parent.parent.parent.parent / "config" / "config.yaml"

_ALLOWED_KEYS = frozenset({"depth_days", "city", "technologies", "seniority"})

_loaded: SearchConfig | None = None


@dataclass(frozen=True)
class SearchConfig:
    """Validated canonical search definition.

    city / technologies / seniority are None when the config leaves the
    key unset — None means "unrestricted" (ADR 0002): the board modules
    drop that facet from their queries, and an unset city additionally
    collapses the city ∪ remote query pair into a single all-locations
    query.
    """

    depth_days: int
    city: str | None
    technologies: tuple[str, ...] | None
    seniority: tuple[str, ...] | None


def load(path: Path | None = None) -> SearchConfig:
    """Parse and validate config/config.yaml. Fatal on malformed input."""
    config_path = path if path is not None else CONFIG_YAML
    if not config_path.is_file():
        raise FileNotFoundError(f"missing search config: {config_path}")
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{config_path.name}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"{config_path.name}: expected a mapping at the top level")

    unknown = set(raw) - _ALLOWED_KEYS
    if unknown:
        raise ValueError(
            f"{config_path.name}: unknown keys: {sorted(unknown)}"
        )

    depth_days = raw.get("depth_days", 7)
    if not isinstance(depth_days, int) or isinstance(depth_days, bool) or depth_days < 1:
        raise ValueError(
            f"{config_path.name}: depth_days must be a positive integer, "
            f"got {depth_days!r}"
        )

    city = raw.get("city")
    if city is not None:
        if not isinstance(city, str) or not city.strip():
            raise ValueError(
                f"{config_path.name}: city must be a non-empty string, got {city!r}"
            )
        city = city.strip()

    technologies = _string_list(
        raw.get("technologies"), "technologies", config_path, optional=True
    )
    seniority = _string_list(
        raw.get("seniority"), "seniority", config_path, optional=True
    )
    if seniority is not None:
        bad = [value for value in seniority if value not in CANONICAL]
        if bad:
            raise ValueError(
                f"{config_path.name}: unknown seniority values {bad}; "
                f"allowed: {sorted(CANONICAL)}"
            )

    return SearchConfig(
        depth_days=depth_days,
        city=city,
        technologies=tuple(technologies) if technologies is not None else None,
        seniority=tuple(seniority) if seniority is not None else None,
    )


def _string_list(
    value, name: str, config_path: Path, *, optional: bool = False
) -> list[str] | None:
    if value is None and optional:
        return None  # key unset — "unrestricted" (ADR 0002)
    if not isinstance(value, list) or not value:
        raise ValueError(
            f"{config_path.name}: {name} must be a non-empty list, got {value!r}"
        )
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(
                f"{config_path.name}: {name} entries must be non-empty "
                f"strings, got {item!r}"
            )
        out.append(item.strip())
    return out


def get() -> SearchConfig:
    """Process-wide cached config — loaded once, shared by every board."""
    global _loaded
    if _loaded is None:
        _loaded = load()
    return _loaded


def reset() -> None:
    """Drop the cached config (tests / reload)."""
    global _loaded
    _loaded = None


def snap_pracuj_depth(days: int) -> int:
    """Snap depth_days to pracuj's supported windows (1|3|7|14|30)."""
    windows = (1, 3, 7, 14, 30)
    for window in windows:
        if days <= window:
            return window
    return 30


def justjoin_published_since_days(days: int) -> int:
    """Widen justjoin's first-publication window so renewed-old offers
    the consumer accepts are not lost (ADR 0002). Cap at 30 (API max
    for the publishedSinceDays facet buckets; API accepts 1..90)."""
    return min(90, max(1, days * 2))
