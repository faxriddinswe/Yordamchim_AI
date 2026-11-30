"""Token + narx logi (`llm_usage`). Mazmun (prompt/javob) HECH QACHON yozilmaydi."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import session_scope
from app.core.models import LlmUsage
from app.core.tz import month_start_utc
from app.llm.pricing import PRICING, ModelPrice, cost_micros, estimate_cost_micros
from app.llm.types import TokenUsage

UsageStatus = Literal["ok", "invalid_json", "error", "budget_blocked"]


class UsageRecorder:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        pricing: Mapping[str, ModelPrice] = PRICING,
    ) -> None:
        self._sf = session_factory
        self._clock = clock
        self._pricing = pricing

    async def record(
        self,
        *,
        user_id: int,
        provider: str,
        model: str,
        task: str,
        tier: str,
        usage: TokenUsage,
        status: UsageStatus,
        cache_hit: bool = False,
        latency_ms: int = 0,
        cost_override_micros: int | None = None,
    ) -> int:
        """Yozuv narxini (mikro-$) qaytaradi. Kesh hit va bloklangan chaqiruv narxi 0.

        `cost_override_micros`: token ma'lumoti yo'q xatoda konservativ taxminiy narx (L-2)."""
        if cache_hit or status == "budget_blocked":
            cost = 0
        elif cost_override_micros is not None:
            cost = cost_override_micros
        else:
            cost = cost_micros(model, usage, self._pricing)
        async with session_scope(self._sf) as s:
            s.add(
                LlmUsage(
                    user_id=user_id,
                    at=self._clock.now_utc(),
                    provider=provider,
                    model=model,
                    task=task,
                    tier=tier,
                    input_tokens=usage.input_tokens + usage.cache_write_tokens,
                    output_tokens=usage.output_tokens,
                    cached_input_tokens=usage.cached_input_tokens,
                    cost_usd_micros=cost,
                    cache_hit=cache_hit,
                    latency_ms=latency_ms,
                    status=status,
                )
            )
        return cost

    def estimate_micros(self, model: str, *, input_chars: int, max_output_tokens: int) -> int:
        return estimate_cost_micros(
            model,
            input_chars=input_chars,
            max_output_tokens=max_output_tokens,
            pricing=self._pricing,
        )

    async def month_spend_micros(self, user_id: int) -> int:
        """Joriy oy (Asia/Tashkent kalendar oyi) sarfi."""
        start = month_start_utc(self._clock.now_utc())
        async with session_scope(self._sf) as s:
            total = await s.scalar(
                select(func.coalesce(func.sum(LlmUsage.cost_usd_micros), 0)).where(
                    LlmUsage.user_id == user_id, LlmUsage.at >= start
                )
            )
        return int(total or 0)
