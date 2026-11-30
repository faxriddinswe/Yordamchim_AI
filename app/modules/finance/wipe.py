"""`/wipe finance`: yozuvlar, kategoriyalar, byudjetlar (+alertlar), kutilayotgan tasdiqlar,
hisobot belgilari va LLM keshidagi `finance_parse` yozuvlari."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import session_scope
from app.core.models import LlmCache, PendingAction, Setting
from app.core.wipe import WipeRegistry
from app.modules.finance.models import Budget, BudgetAlert, FinanceCategory, FinanceEntry

WIPE_NAME = "finance"


def register_wipe(
    registry: WipeRegistry, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async def _wipe(user_id: int) -> int:
        async with session_scope(session_factory) as s:
            budget_ids = select(Budget.id).where(Budget.user_id == user_id)
            # FK CASCADE'ga tayanmaymiz (SQLite pragma o'chiq bo'lishi mumkin): tartib bo'yicha
            await s.execute(delete(BudgetAlert).where(BudgetAlert.budget_id.in_(budget_ids)))
            await s.execute(delete(Budget).where(Budget.user_id == user_id))
            res = await s.execute(delete(FinanceEntry).where(FinanceEntry.user_id == user_id))
            await s.execute(delete(FinanceCategory).where(FinanceCategory.user_id == user_id))
            await s.execute(
                delete(PendingAction).where(
                    PendingAction.user_id == user_id, PendingAction.kind.like("finance.%")
                )
            )
            await s.execute(
                delete(Setting).where(Setting.user_id == user_id, Setting.key.like("finance.%"))
            )
            # llm_cache user-scoped emas va kalit xesh: finance_parse'ning BUTUN keshi o'chadi
            await s.execute(delete(LlmCache).where(LlmCache.task == "finance_parse"))
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    registry.register(WIPE_NAME, _wipe)
