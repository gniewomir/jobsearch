"""Config directory paths — single resolution for the whole package."""
from __future__ import annotations

from pathlib import Path

# Package-anchored: parents[2] from app/config/paths.py → project root.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"
# Templates always come from the package-anchored example/, even when
# ensure_config() is pointed at a custom config_dir (tests).
EXAMPLE_DIR = CONFIG_DIR / "example"
