"""Hisobot bo'limlari (`app.modules.reports.SectionProvider`): kecha xarajati (08:00), bugungi
xarajat va byudjet (20:00). Matnlarda izoh YO'Q, faqat jamilar va kategoriya nomi."""

from __future__ import annotations

from datetime import timedelta
from typing import ClassVar

from app.modules.finance.money import format_amount
from app.modules.finance.service import FinanceService
from app.modules.finance.texts import fmt_budget_line
from app.modules.reports.providers import ReportContext, Section

MAX_BUDGET_LINES = 5


class YesterdaySpendSection:
    key: ClassVar[str] = "finance_yesterday"
    kinds: ClassVar[frozenset[str]] = frozenset({"morning"})
    order: ClassVar[int] = 40

    def __init__(self, finance: FinanceService) -> None:
        self._svc = finance

    async def build(self, ctx: ReportContext) -> Section | None:
        s = await self._svc.day_summary(ctx.user, ctx.local_date - timedelta(days=1))
        if s is None:
            return None
        lines: list[str] = []
        if s.expense_minor:
            lines.append(
                f"Chiqim: {format_amount(s.expense_minor, s.currency)} ({s.count} ta yozuv)"
            )
            if s.top_category:
                lines.append(
                    f"Eng ko'p: {s.top_category} - "
                    f"{format_amount(s.top_category_minor, s.currency)}"
                )
        if s.income_minor:
            lines.append(f"Kirim: {format_amount(s.income_minor, s.currency)}")
        return Section("Kecha xarajati:", lines) if lines else None


class TodayBudgetSection:
    key: ClassVar[str] = "finance_today"
    kinds: ClassVar[frozenset[str]] = frozenset({"evening"})
    order: ClassVar[int] = 25

    def __init__(self, finance: FinanceService) -> None:
        self._svc = finance

    async def build(self, ctx: ReportContext) -> Section | None:
        s = await self._svc.day_summary(ctx.user, ctx.local_date)
        lines: list[str] = []
        if s is not None and s.expense_minor:
            lines.append(f"Bugun chiqim: {format_amount(s.expense_minor, s.currency)}")
        budgets = [b for b in await self._svc.budget_overview(ctx.user) if b.spent_minor > 0]
        lines.extend(f"Limit - {fmt_budget_line(b)}" for b in budgets[:MAX_BUDGET_LINES])
        return Section("Bugungi xarajat va byudjet:", lines) if lines else None
