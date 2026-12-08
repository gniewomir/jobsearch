"""Central configuration package — one ingestion mechanism, immutable result.

ensure_config() is the only entry point (ADR 0006): it creates missing
config files by copying templates from config/example/, then parses and
validates every file into a frozen Config DTO. A malformed file is a
fatal error; creation-if-missing only softens the missing case.

The package imports nothing from its consumers (ADR 0003 discipline).
"""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.config.keywords import KeywordRule, parse_keyword_file
from app.config.paths import CONFIG_DIR, EXAMPLE_DIR, PROJECT_ROOT
from app.config.search import CANONICAL, SearchConfig, load as load_search

# Files ensure_config() manages — each must have a counterpart in EXAMPLE_DIR.
_CONFIG_FILES = (
    "config.yaml",
    "blacklist_title.txt",
    "blacklist_company.txt",
    "blacklist_tech.txt",
    "whitelist.txt",
    "vote_up.txt",
    "vote_down.txt",
)

# Stdlib logger (the app/db trick): CLI runs render '[config] ...' via the
# root handler app.log installs; TUI runs never call get_logger, so this
# stays silent and never garbles the Textual screen.
_log = logging.getLogger("config")


@dataclass(frozen=True)
class Config:
    """Immutable aggregate of every config file the app reads."""

    search: SearchConfig
    blacklist_title: tuple[KeywordRule, ...]
    blacklist_company: tuple[KeywordRule, ...]
    blacklist_tech: tuple[KeywordRule, ...]
    whitelist: tuple[KeywordRule, ...]
    vote_up: tuple[KeywordRule, ...]
    vote_down: tuple[KeywordRule, ...]


def ensure_config(config_dir: Path = CONFIG_DIR) -> Config:
    """Open configuration, creating missing files from example templates.

    Idempotent: existing files are never touched. A missing file is
    copied from config/example/ and a warning is emitted. Malformed
    files stay fatal. Fresh DTO every call — no caching (ADR 0006).
    """
    config_dir.mkdir(parents=True, exist_ok=True)
    for name in _CONFIG_FILES:
        target = config_dir / name
        if target.is_file():
            continue
        source = EXAMPLE_DIR / name
        if not source.is_file():
            raise FileNotFoundError(
                f"missing example config template: {source}"
            )
        shutil.copyfile(source, target)
        _log.warning(f"created missing {name} from example template")

    return Config(
        search=load_search(config_dir / "config.yaml"),
        blacklist_title=parse_keyword_file(config_dir / "blacklist_title.txt"),
        blacklist_company=parse_keyword_file(config_dir / "blacklist_company.txt"),
        blacklist_tech=parse_keyword_file(config_dir / "blacklist_tech.txt"),
        whitelist=parse_keyword_file(config_dir / "whitelist.txt"),
        vote_up=parse_keyword_file(config_dir / "vote_up.txt"),
        vote_down=parse_keyword_file(config_dir / "vote_down.txt"),
    )


__all__ = [
    "CANONICAL",
    "CONFIG_DIR",
    "Config",
    "KeywordRule",
    "PROJECT_ROOT",
    "SearchConfig",
    "ensure_config",
]
