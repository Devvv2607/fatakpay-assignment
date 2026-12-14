"""Token cost from measured usage and the list prices in config/settings.yaml."""
from __future__ import annotations

from src.config import settings


def cost_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    """USD cost of one call; 0.0 if the model has no configured price."""
    p = settings().get("llm_pricing", {}).get(model)
    if not p:
        return 0.0
    return tokens_in / 1e6 * p["input"] + tokens_out / 1e6 * p["output"]
