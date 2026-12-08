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

The file also carries two optional infrastructure paths,
database_path and migrations_dir (ADR 0007) — resolved here, applied
by app/db. They are not search dimensions: "absent = unrestricted"
does not apply, absent means the package default instead.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from app.config.paths import PROJECT_ROOT

# Canonical seniority ladder (ADR 0002) — config vocabulary, not
# board-specific. Board modules expand/normalize against this set.
CANONICAL = frozenset({
    "junior",
    "mid",
    "senior",
    "lead",
    "manager",
    "head",
    "executive",
})

_ALLOWED_KEYS = frozenset({
    "depth_days",
    "city",
    "technologies",
    "seniority",
    "database_path",
    "migrations_dir",
})


@dataclass(frozen=True)
class SearchConfig:
    """Validated canonical search definition.

    city / technologies / seniority are None when the config leaves the
    key unset — None means "unrestricted" (ADR 0002): the board modules
    drop that facet from their queries, and an unset city additionally
    collapses the city ∪ remote query pair into a single all-locations
    query.

    database_path / migrations_dir are infrastructure paths (ADR 0007),
    not search dimensions: None means the package default applied by
    app/db (DB_PATH / MIGRATIONS_DIR there), never "unrestricted".
    """

    depth_days: int
    city: str | None
    technologies: tuple[str, ...] | None
    seniority: tuple[str, ...] | None
    database_path: Path | None
    migrations_dir: Path | None


def load(path: Path) -> SearchConfig:
    """Parse and validate config.yaml. Fatal on malformed input."""
    if not path.is_file():
        raise FileNotFoundError(f"missing search config: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path.name}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name}: expected a mapping at the top level")

    unknown = set(raw) - _ALLOWED_KEYS
    if unknown:
        raise ValueError(
            f"{path.name}: unknown keys: {sorted(unknown)}"
        )

    depth_days = raw.get("depth_days", 7)
    if not isinstance(depth_days, int) or isinstance(depth_days, bool) or depth_days < 1:
        raise ValueError(
            f"{path.name}: depth_days must be a positive integer, "
            f"got {depth_days!r}"
        )

    city = raw.get("city")
    if city is not None:
        if not isinstance(city, str) or not city.strip():
            raise ValueError(
                f"{path.name}: city must be a non-empty string, got {city!r}"
            )
        city = city.strip()

    technologies = _string_list(
        raw.get("technologies"), "technologies", path, optional=True
    )
    seniority = _string_list(
        raw.get("seniority"), "seniority", path, optional=True
    )
    if seniority is not None:
        bad = [value for value in seniority if value not in CANONICAL]
        if bad:
            raise ValueError(
                f"{path.name}: unknown seniority values {bad}; "
                f"allowed: {sorted(CANONICAL)}"
            )

    database_path = _resolved_path(raw.get("database_path"), "database_path", path)
    if database_path is not None and database_path.is_dir():
        raise ValueError(
            f"{path.name}: database_path must be a file path, "
            f"got a directory: {database_path}"
        )

    migrations_dir = _resolved_path(raw.get("migrations_dir"), "migrations_dir", path)
    if migrations_dir is not None and not migrations_dir.is_dir():
        raise ValueError(
            f"{path.name}: migrations_dir must be an existing directory, "
            f"got {migrations_dir}"
        )

    return SearchConfig(
        depth_days=depth_days,
        city=city,
        technologies=tuple(technologies) if technologies is not None else None,
        seniority=tuple(seniority) if seniority is not None else None,
        database_path=database_path,
        migrations_dir=migrations_dir,
    )


def _resolved_path(value, name: str, config_path: Path) -> Path | None:
    """Absolute Path for an optional config path key; None when unset.

    Relative paths anchor to the project root (PROJECT_ROOT), ~ in a
    user-provided path expands. A present-but-empty or non-string
    value is fatal, like any other present-but-invalid key.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{config_path.name}: {name} must be a non-empty path string, "
            f"got {value!r}"
        )
    resolved = Path(value.strip()).expanduser()
    if not resolved.is_absolute():
        resolved = PROJECT_ROOT / resolved
    return resolved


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
