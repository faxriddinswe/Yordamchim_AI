"""`/wipe`: eslatmalar va ularning fire qatorlari."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import session_scope
from app.core.models import LlmCache, PendingAction
from app.core.wipe import WipeRegistry
from app.modules.reminders.models import Reminder, ReminderFire

WIPE_NAME = "reminders"


def register_wipe(
    registry: WipeRegistry, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async def _wipe(user_id: int) -> int:
        async with session_scope(session_factory) as s:
            ids = select(Reminder.id).where(Reminder.user_id == user_id)
            # FK CASCADE'ga tayanmaymiz (SQLite pragma o'chiq bo'lishi mumkin)
            await s.execute(delete(ReminderFire).where(ReminderFire.reminder_id.in_(ids)))
            res = await s.execute(delete(Reminder).where(Reminder.user_id == user_id))
            # P2-L1: eslatma matni boshqa jadvallarda nusxa: kutilayotgan tasdiqlar va LLM keshi.
            # llm_cache user-scoped emas va kalit xesh (matn bo'yicha tanlab bo'lmaydi), shuning
            # uchun reminder_parse vazifasining BUTUN keshi o'chiriladi.
            await s.execute(
                delete(PendingAction).where(
                    PendingAction.user_id == user_id, PendingAction.kind.like("reminder.%")
                )
            )
            await s.execute(delete(LlmCache).where(LlmCache.task == "reminder_parse"))
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    registry.register(WIPE_NAME, _wipe)
