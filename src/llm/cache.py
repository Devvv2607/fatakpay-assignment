"""On-disk LLM response cache keyed by (model, prompt version, input hash) so reruns are free."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Optional

CACHE_DIR = Path("data/cache/llm")


def cache_key(model: str, prompt_version: str, payload: str) -> str:
    """Stable hash of the request."""
    return hashlib.sha256(f"{model}\x00{prompt_version}\x00{payload}".encode("utf-8")).hexdigest()


def get(key: str) -> Optional[dict[str, Any]]:
    """Return a cached record or None."""
    p = CACHE_DIR / f"{key}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def put(key: str, record: dict[str, Any]) -> None:
    """Store a record (no secrets are ever stored: only model, prompt version, output, usage)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (CACHE_DIR / f"{key}.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
