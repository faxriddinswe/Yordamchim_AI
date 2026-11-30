from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest
from aiogram import Dispatcher
from app.bot.cost_reporter import LLMCostReporter, format_cost_report
from app.bot.handlers.cost import build_cost_router
from app.bot.i18n import UZ, t
from app.bot.middlewares.owner_only import OwnerOnlyMiddleware
from app.bot.notifications import format_budget_event, make_budget_hook
from app.bot.router import build_registry
from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.health import HealthService
from app.llm.budget import BudgetEvent
from app.llm.client import DisabledLLM
from app.llm.cost import CostReport, TaskCost
from app.main import build_dispatcher
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

CTX = UserContext(user_id=1, telegram_user_id=42, tz=ZoneInfo("Asia/Tashkent"))


def _report(by_task: list[TaskCost]) -> CostReport:
    return CostReport(
        month="2026-11",
        spent_usd=Decimal("1.5"),
        budget_usd=Decimal(3),
        hard_cap_usd=Decimal(5),
        percent_of_budget=Decimal("50.0"),
        calls=8,
        cache_hits=2,
        cache_hit_percent=Decimal("20.0"),
        projected_usd=Decimal("2.80"),
        by_task=by_task,
        since=datetime(2026, 11, 1, tzinfo=UTC),
    )


def test_format_report_full() -> None:
    out = format_cost_report(_report([TaskCost("finance_parse", 5, Decimal("0.0042"))]))
    assert "2026-11" in out
    assert "$1.50 / $3.00 (50.0%)" in out
    assert "$5.00" in out
    assert "$2.80" in out
    assert "20.0% hit" in out
    assert "- finance_parse: $0.0042 (5 chaqiruv)" in out


def test_format_report_empty_and_disabled() -> None:
    rep = _report([])
    out = format_cost_report(rep, llm_enabled=False)
    assert t("cost.no_usage") in out
    assert t("cost.llm_disabled") in out


async def test_reporter_works_without_usage(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    rep = LLMCostReporter(
        session_factory,
        clock,
        budget_usd=Decimal(3),
        hard_cap_usd=Decimal(5),
        llm_enabled=False,
    )
    out = await rep.render_summary(CTX)
    assert "$0 " not in out and "$0.00 / $3.00 (0.0%)" in out
    assert t("cost.llm_disabled") in out


@pytest.mark.parametrize("kind", ["warn", "soft_cap", "hard_cap"])
def test_budget_event_texts(kind: Any) -> None:
    ev = BudgetEvent(kind, 1, "2026-11", Decimal("2.5"), Decimal(3))
    text = format_budget_event(ev)
    assert "2026-11" in text and "$2.50" in text and "$3.00" in text
    assert f"budget.{kind}" in UZ


async def test_hook_sends_to_owner_and_propagates_failure() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock()
    hook = make_budget_hook(bot, 42)
    ev = BudgetEvent("warn", 1, "2026-11", Decimal("2.4"), Decimal(3))
    await hook(ev)
    bot.send_message.assert_awaited_once_with(42, format_budget_event(ev))
    # xato ko'tariladi: BudgetGuard ushlaydi va keyingi safar qayta urinadi
    bot.send_message.side_effect = RuntimeError("net")
    with pytest.raises(RuntimeError):
        await hook(ev)


def test_build_dispatcher_injects_llm_and_extra() -> None:
    registry = build_registry()
    rep = MagicMock()
    llm = DisabledLLM()
    usage, guard = MagicMock(), MagicMock()
    dp = build_dispatcher(
        OwnerOnlyMiddleware(42, CTX),
        HealthService(),
        registry,
        extra=[build_cost_router(rep, registry)],
        llm=llm,
        usage_recorder=usage,
        budget_guard=guard,
    )
    assert isinstance(dp, Dispatcher)
    assert dp.workflow_data["llm"] is llm
    assert dp.workflow_data["usage_recorder"] is usage
    assert dp.workflow_data["budget_guard"] is guard
    assert "cost" in [c.name for c in registry.all()]
