"""`CostReporter` adapteri: `app.llm.cost_report` -> o'zbekcha matn. Biznes logika yo'q."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.i18n import t
from app.core.clock import Clock
from app.core.context import UserContext
from app.llm.cost import CostReport, cost_report


def _usd(v: Decimal) -> str:
    return f"{v:.2f}" if v >= Decimal("0.01") or v == 0 else f"{v:.4f}"


def format_cost_report(report: CostReport, *, llm_enabled: bool = True, locale: str = "uz") -> str:
    lines = [
        t("cost.title", locale, month=report.month),
        t(
            "cost.spent",
            locale,
            spent=_usd(report.spent_usd),
            budget=_usd(report.budget_usd),
            percent=report.percent_of_budget,
        ),
        t("cost.hard_cap", locale, hard_cap=_usd(report.hard_cap_usd)),
    ]
    if not llm_enabled:
        lines.append(t("cost.llm_disabled", locale))
    if report.by_task:
        lines.append(t("cost.projected", locale, projected=_usd(report.projected_usd)))
        lines.append(
            t(
                "cost.cache",
                locale,
                hits=report.cache_hits,
                calls=report.calls,
                percent=report.cache_hit_percent,
            )
        )
        lines.append(t("cost.by_task_header", locale))
        lines.extend(
            t("cost.task_line", locale, task=x.task, cost=_usd(x.cost_usd), calls=x.calls)
            for x in report.by_task
        )
    else:
        lines.append(t("cost.no_usage", locale))
    return "\n".join(lines)


class LLMCostReporter:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        *,
        budget_usd: Decimal,
        hard_cap_usd: Decimal,
        llm_enabled: bool,
    ) -> None:
        self._sf = session_factory
        self._clock = clock
        self._budget = budget_usd
        self._hard = hard_cap_usd
        self._enabled = llm_enabled

    async def render_summary(self, user_ctx: UserContext) -> str:
        report = await cost_report(
            self._sf,
            self._clock,
            user_id=user_ctx.user_id,
            budget_usd=self._budget,
            hard_cap_usd=self._hard,
        )
        return format_cost_report(report, llm_enabled=self._enabled, locale=user_ctx.locale)
