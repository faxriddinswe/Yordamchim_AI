"""`/cost` buyrug'i uchun xizmat funksiyasi (handlerni bot-ux yozadi): faqat ma'lumot qaytaradi."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import session_scope
from app.core.models import LlmUsage
from app.core.tz import month_start_utc, to_local


@dataclass(frozen=True, slots=True)
class TaskCost:
    task: str
    calls: int
    cost_usd: Decimal


@dataclass(frozen=True, slots=True)
class CostReport:
    month: str  # "YYYY-MM" (Asia/Tashkent)
    spent_usd: Decimal
    budget_usd: Decimal
    hard_cap_usd: Decimal
    percent_of_budget: Decimal
    calls: int  # provayderga haqiqiy chaqiruvlar (kesh hit'siz)
    cache_hits: int
    cache_hit_percent: Decimal  # kesh hit / (kesh hit + haqiqiy chaqiruv)
    projected_usd: Decimal  # oy oxirigacha chiziqli prognoz
    by_task: list[TaskCost]
    since: datetime


async def cost_report(
    session_factory: async_sessionmaker[AsyncSession],
    clock: Clock,
    *,
    user_id: int,
    budget_usd: Decimal,
    hard_cap_usd: Decimal,
) -> CostReport:
    now = clock.now_utc()
    start = month_start_utc(now)
    async with session_scope(session_factory) as s:
        rows = (
            await s.execute(
                select(
                    LlmUsage.task,
                    func.count(),
                    func.sum(case((LlmUsage.cache_hit.is_(True), 1), else_=0)),
                    func.coalesce(func.sum(LlmUsage.cost_usd_micros), 0),
                )
                .where(
                    LlmUsage.user_id == user_id,
                    LlmUsage.at >= start,
                    LlmUsage.status != "budget_blocked",
                )
                .group_by(LlmUsage.task)
                .order_by(func.sum(LlmUsage.cost_usd_micros).desc())
            )
        ).all()
    by_task: list[TaskCost] = []
    total_micros = hits = total_rows = 0
    for task, n, n_hits, micros in rows:
        n_hits = int(n_hits or 0)
        by_task.append(TaskCost(task, int(n) - n_hits, Decimal(int(micros)) / 1_000_000))
        total_micros += int(micros)
        hits += n_hits
        total_rows += int(n)
    spent = Decimal(total_micros) / 1_000_000
    local = to_local(now)
    days_in_month = calendar.monthrange(local.year, local.month)[1]
    elapsed_days = Decimal(max((now - start).total_seconds(), 3600)) / 86400
    projected = spent / elapsed_days * days_in_month if spent else Decimal(0)
    return CostReport(
        month=local.strftime("%Y-%m"),
        spent_usd=spent,
        budget_usd=budget_usd,
        hard_cap_usd=hard_cap_usd,
        percent_of_budget=(spent / budget_usd * 100).quantize(Decimal("0.1")),
        calls=total_rows - hits,
        cache_hits=hits,
        cache_hit_percent=(Decimal(hits) / total_rows * 100).quantize(Decimal("0.1"))
        if total_rows
        else Decimal(0),
        projected_usd=projected.quantize(Decimal("0.01")),
        by_task=by_task,
        since=start,
    )
