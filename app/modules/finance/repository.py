"""Moliya SQL so'rovlari. Har metod `user_id` oladi (izolyatsiya). Faqat DB, biznes qoida yo'q."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.repositories import dialect_insert
from app.modules.finance.defaults import DEFAULT_CATEGORIES
from app.modules.finance.models import Budget, BudgetAlert, FinanceCategory, FinanceEntry


class FinanceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    # --- kategoriyalar ---
    async def ensure_defaults(self, user_id: int, now: datetime) -> bool:
        """Foydalanuvchida kategoriya yo'q bo'lsa standart ro'yxatni yaratadi (idempotent)."""
        n = (
            await self._s.execute(
                select(func.count())
                .select_from(FinanceCategory)
                .where(FinanceCategory.user_id == user_id)
            )
        ).scalar_one()
        if n:
            return False
        for c in DEFAULT_CATEGORIES:
            self._s.add(
                FinanceCategory(
                    user_id=user_id,
                    name=c.name,
                    kind=c.kind,
                    code=c.code,
                    archived=False,
                    created_at=now,
                )
            )
        await self._s.flush()
        return True

    async def categories(
        self, user_id: int, *, kind: str | None = None, include_archived: bool = False
    ) -> list[FinanceCategory]:
        stmt = select(FinanceCategory).where(FinanceCategory.user_id == user_id)
        if kind is not None:
            stmt = stmt.where(FinanceCategory.kind == kind)
        if not include_archived:
            stmt = stmt.where(FinanceCategory.archived.is_(False))
        return list((await self._s.execute(stmt.order_by(FinanceCategory.id))).scalars())

    async def category(self, user_id: int, category_id: int) -> FinanceCategory | None:
        res = await self._s.execute(
            select(FinanceCategory).where(
                FinanceCategory.user_id == user_id, FinanceCategory.id == category_id
            )
        )
        return res.scalar_one_or_none()

    async def category_by_name(self, user_id: int, name: str, kind: str) -> FinanceCategory | None:
        res = await self._s.execute(
            select(FinanceCategory).where(
                FinanceCategory.user_id == user_id,
                func.lower(FinanceCategory.name) == name.lower(),
                FinanceCategory.kind == kind,
            )
        )
        return res.scalar_one_or_none()

    async def category_names(self, user_id: int) -> dict[int, str]:
        res = await self._s.execute(
            select(FinanceCategory.id, FinanceCategory.name).where(
                FinanceCategory.user_id == user_id
            )
        )
        return {int(r[0]): str(r[1]) for r in res.all()}

    def add_category(self, user_id: int, name: str, kind: str, now: datetime) -> FinanceCategory:
        cat = FinanceCategory(
            user_id=user_id, name=name, kind=kind, code=None, archived=False, created_at=now
        )
        self._s.add(cat)
        return cat

    # --- yozuvlar ---
    def add_entry(self, entry: FinanceEntry) -> None:
        self._s.add(entry)

    async def entry(self, user_id: int, entry_id: int) -> FinanceEntry | None:
        res = await self._s.execute(
            select(FinanceEntry).where(
                FinanceEntry.user_id == user_id,
                FinanceEntry.id == entry_id,
                FinanceEntry.deleted_at.is_(None),
            )
        )
        return res.scalar_one_or_none()

    async def entry_by_key(self, user_id: int, key: str) -> FinanceEntry | None:
        res = await self._s.execute(
            select(FinanceEntry).where(
                FinanceEntry.user_id == user_id, FinanceEntry.idempotency_key == key
            )
        )
        return res.scalar_one_or_none()

    def _filters(
        self,
        user_id: int,
        start: datetime | None,
        end: datetime | None,
        kind: str | None,
        category_id: int | None,
    ) -> list[object]:
        conds: list[object] = [FinanceEntry.user_id == user_id, FinanceEntry.deleted_at.is_(None)]
        if start is not None:
            conds.append(FinanceEntry.occurred_at >= start)
        if end is not None:
            conds.append(FinanceEntry.occurred_at < end)
        if kind is not None:
            conds.append(FinanceEntry.kind == kind)
        if category_id is not None:
            conds.append(FinanceEntry.category_id == category_id)
        return conds

    async def list_entries(
        self,
        user_id: int,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        kind: str | None = None,
        category_id: int | None = None,
        limit: int | None = 20,
        offset: int = 0,
    ) -> tuple[list[FinanceEntry], int]:
        conds = self._filters(user_id, start, end, kind, category_id)
        total = (
            await self._s.execute(select(func.count()).select_from(FinanceEntry).where(*conds))  # type: ignore[arg-type]
        ).scalar_one()
        stmt = (
            select(FinanceEntry)
            .where(*conds)  # type: ignore[arg-type]
            .order_by(FinanceEntry.occurred_at.desc(), FinanceEntry.id.desc())
            .offset(offset)
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        return list((await self._s.execute(stmt)).scalars()), int(total)

    async def sum_expenses(
        self,
        user_id: int,
        start: datetime,
        end: datetime,
        currency: str,
        category_id: int | None,
    ) -> int:
        stmt = select(func.coalesce(func.sum(FinanceEntry.amount_minor), 0)).where(
            FinanceEntry.user_id == user_id,
            FinanceEntry.deleted_at.is_(None),
            FinanceEntry.kind == "expense",
            FinanceEntry.currency == currency,
            FinanceEntry.occurred_at >= start,
            FinanceEntry.occurred_at < end,
        )
        if category_id is not None:
            stmt = stmt.where(FinanceEntry.category_id == category_id)
        return int((await self._s.execute(stmt)).scalar_one())

    async def purge_deleted(self, before: datetime) -> int:
        res = await self._s.execute(
            delete(FinanceEntry)
            .where(FinanceEntry.deleted_at.is_not(None), FinanceEntry.deleted_at < before)
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    # --- byudjetlar ---
    async def budgets(self, user_id: int) -> list[Budget]:
        res = await self._s.execute(
            select(Budget).where(Budget.user_id == user_id).order_by(Budget.id)
        )
        return list(res.scalars())

    async def budget(self, user_id: int, category_id: int | None) -> Budget | None:
        cond = (
            Budget.category_id.is_(None)
            if category_id is None
            else (Budget.category_id == category_id)
        )
        res = await self._s.execute(
            select(Budget).where(Budget.user_id == user_id, Budget.period == "month", cond)
        )
        return res.scalar_one_or_none()

    async def budgets_for(
        self, user_id: int, *, category_id: int | None, currency: str, budget_id: int | None
    ) -> list[Budget]:
        if budget_id is not None:
            res = await self._s.execute(
                select(Budget).where(Budget.user_id == user_id, Budget.id == budget_id)
            )
            return list(res.scalars())
        cond = (
            Budget.category_id.is_(None)
            if category_id is None
            else or_(Budget.category_id.is_(None), Budget.category_id == category_id)
        )
        res = await self._s.execute(
            select(Budget).where(Budget.user_id == user_id, Budget.currency == currency, cond)
        )
        return list(res.scalars())

    async def claim_alert(
        self, budget_id: int, period_start: date, pct: int, now: datetime
    ) -> bool:
        """UNIQUE(budget, oy, chegara) ustida INSERT .. DO NOTHING: True = yangi (biz yuboramiz)."""
        res = await self._s.execute(
            dialect_insert(self._s, BudgetAlert.__table__)
            .values(budget_id=budget_id, period_start=period_start, threshold_pct=pct, sent_at=now)
            .on_conflict_do_nothing(index_elements=["budget_id", "period_start", "threshold_pct"])
            .returning(BudgetAlert.id)
        )
        return res.first() is not None

    async def release_alerts(self, budget_id: int, period_start: date, pcts: Sequence[int]) -> None:
        await self._s.execute(
            delete(BudgetAlert).where(
                BudgetAlert.budget_id == budget_id,
                BudgetAlert.period_start == period_start,
                BudgetAlert.threshold_pct.in_(list(pcts)),
            )
        )

    async def clear_alerts(self, budget_id: int, period_start: date) -> None:
        await self._s.execute(
            delete(BudgetAlert).where(
                BudgetAlert.budget_id == budget_id, BudgetAlert.period_start == period_start
            )
        )
