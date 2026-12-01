"""Pre-run cost ESTIMATES (not billing values). Token envelopes per depth are heuristics, documented as such."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import utcnow
from app.models import UsageRecord
from app.providers.pricing import estimate_cost

# (input_tokens, output_tokens) rough envelopes for a whole run, by depth. Heuristic.
ENVELOPE = {"quick": (60_000, 12_000), "standard": (140_000, 25_000), "deep": (320_000, 50_000)}


def estimate_run_cost(provider: str, model: str, depth: str, words: int) -> dict:
    i, o = ENVELOPE[depth]
    o += int(words * 1.6)
    cost, known = estimate_cost(provider, model, i, o)
    return {"provider": provider, "model": model, "estimated_input_tokens": i, "estimated_output_tokens": o, "estimated_cost_usd": round(cost, 4),
            "pricing_known": known, "disclaimer": "Heuristic estimate; actual usage and billing will differ."}


async def month_spend(db: AsyncSession, user_id: str) -> float:
    start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return float((await db.execute(select(func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0)).where(
        UsageRecord.user_id == user_id, UsageRecord.created_at >= start))).scalar_one())
