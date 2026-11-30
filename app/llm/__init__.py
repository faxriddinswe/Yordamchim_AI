"""LLM wrapper (ADR-0004). Feature modullari faqat `LLMClient` va task sxemalarini ishlatadi."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.config import Settings
from app.llm.budget import BudgetEvent, BudgetGuard, NotifyHook
from app.llm.cache import LLMCacheStore, derive_cache_salt, purge_expired_llm_cache
from app.llm.client import DisabledLLM, LLMClient
from app.llm.cost import CostReport, cost_report
from app.llm.errors import (
    BudgetExceeded,
    InvalidLLMOutput,
    LLMDisabled,
    LLMError,
    LLMProviderError,
    LLMRateLimited,
)
from app.llm.providers.factory import create_provider
from app.llm.router import Router
from app.llm.service import LLMService
from app.llm.types import TaskName, Tier
from app.llm.usage import UsageRecorder

__all__ = [
    "BudgetEvent",
    "BudgetExceeded",
    "BudgetGuard",
    "CostReport",
    "InvalidLLMOutput",
    "LLMClient",
    "LLMDisabled",
    "LLMError",
    "LLMProviderError",
    "LLMRateLimited",
    "LLMService",
    "TaskName",
    "Tier",
    "build_llm",
    "cost_report",
    "purge_expired_llm_cache",
]


def build_llm(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    clock: Clock,
    *,
    notify: NotifyHook | None = None,
) -> tuple[LLMClient, UsageRecorder, BudgetGuard]:
    """Composition root uchun. LLM sozlanmagan bo'lsa `DisabledLLM` qaytadi.

    `UsageRecorder` va `BudgetGuard` STT modulida ham ishlatiladi (umumiy byudjet).
    """
    usage = UsageRecorder(session_factory, clock)
    budget = BudgetGuard(
        session_factory,
        clock,
        usage,
        monthly_budget_usd=settings.llm_monthly_budget_usd,
        hard_cap_usd=settings.llm_hard_cap_usd,
        notify=notify,
    )
    if settings.llm_provider is None:
        return DisabledLLM(), usage, budget
    ttl = timedelta(days=settings.llm_cache_ttl_days)
    service = LLMService(
        provider=create_provider(settings),
        router=Router(settings.llm_provider, settings.llm_model_cheap, settings.llm_model_strong),
        cache=LLMCacheStore(session_factory, clock, ttl),
        usage=usage,
        budget=budget,
        clock=clock,
        max_repair_retries=settings.llm_max_repair_retries,
        cache_ttl=ttl,
        key_salt=derive_cache_salt(settings.app_encryption_key.get_secret_value()),
    )
    return service, usage, budget
