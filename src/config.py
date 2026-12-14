"""Configuration loading. All thresholds, flags and lexicons live in ``config/``."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"


@lru_cache(maxsize=None)
def load_yaml(rel_path: str) -> Any:
    """Load a YAML file relative to ``config/`` (cached)."""
    with open(CONFIG_DIR / rel_path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def settings() -> dict[str, Any]:
    """Return ``config/settings.yaml`` as a dict."""
    return load_yaml("settings.yaml")
