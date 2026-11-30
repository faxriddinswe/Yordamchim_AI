from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from app.core.clock import FixedClock
from app.core.db import session_scope
from app.core.repositories import UserRepository
from app.llm.budget import BudgetEvent, BudgetGuard
from app.llm.cache import LLMCacheStore
from app.llm.pricing import ModelPrice
from app.llm.providers.fake import FakeProvider
from app.llm.router import Router
from app.llm.service import LLMService
from app.llm.usage import UsageRecorder
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# Testda 1 token = 1 mikro-$ (1 $/MTok), hisoblash oson bo'lishi uchun
TEST_PRICING = {
    "claude-haiku-5-5": ModelPrice(Decimal(1), Decimal(1)),
    "claude-sonnet-5-5": ModelPrice(Decimal(10), Decimal(10)),
}


@dataclass
class Env:
    service: LLMService
    provider: FakeProvider
    usage: UsageRecorder
    budget: BudgetGuard
    cache: LLMCacheStore
    clock: FixedClock
    user_id: int
    events: list[BudgetEvent]
    session_factory: async_sessionmaker[AsyncSession]


async def make_env(
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    provider: FakeProvider,
    *,
    budget: str = "3",
    hard_cap: str = "5",
    retries: int = 1,
) -> Env:
    async with session_scope(session_factory) as s:
        user = await UserRepository(s, clock).ensure(42, tz="Asia/Tashkent", locale="uz")
        user_id = user.id
    events: list[BudgetEvent] = []

    async def notify(ev: BudgetEvent) -> None:
        events.append(ev)

    usage = UsageRecorder(session_factory, clock, TEST_PRICING)
    guard = BudgetGuard(
        session_factory,
        clock,
        usage,
        monthly_budget_usd=Decimal(budget),
        hard_cap_usd=Decimal(hard_cap),
        notify=notify,
    )
    cache = LLMCacheStore(session_factory, clock, timedelta(days=30))
    service = LLMService(
        provider=provider,
        router=Router("anthropic"),
        cache=cache,
        usage=usage,
        budget=guard,
        clock=clock,
        max_repair_retries=retries,
    )
    return Env(service, provider, usage, guard, cache, clock, user_id, events, session_factory)
