"""Approximate per-1M-token USD pricing. These are *estimates* that may be out of date; override with
BLOGFLOW_PRICING_OVERRIDES (JSON). Unknown models are flagged cost_known=False rather than guessed."""
from __future__ import annotations

import json
import os

# (input_per_1M, output_per_1M)
_DEFAULT: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
}


def price_for(provider: str, model: str) -> tuple[float, float] | None:
    if provider == "ollama":
        return (0.0, 0.0)  # local inference: no API cost
    overrides = json.loads(os.environ.get("BLOGFLOW_PRICING_OVERRIDES", "{}") or "{}")
    table = {**_DEFAULT, **{k: tuple(v) for k, v in overrides.items()}}
    for key in sorted(table, key=len, reverse=True):
        if model.startswith(key):
            return table[key]
    return None


def estimate_cost(provider: str, model: str, in_tok: int, out_tok: int) -> tuple[float, bool]:
    p = price_for(provider, model)
    if p is None:
        return 0.0, False
    return (in_tok * p[0] + out_tok * p[1]) / 1_000_000, True
