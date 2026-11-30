"""`/wipe`: eslatmalar va ularning fire qatorlari."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import session_scope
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
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    registry.register(WIPE_NAME, _wipe)
