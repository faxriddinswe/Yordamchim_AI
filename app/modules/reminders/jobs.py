"""Scheduler ulanish joylari: fire poller va retention."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import UnitOfWork
from app.modules.reminders.repository import ReminderRepository

REMINDER_RETENTION_DAYS = 90  # tugallangan (done/fired) eslatmalar va eski fire'lar


async def purge_old_reminders(
    session_factory: async_sessionmaker[AsyncSession],
    clock: Clock,
    *,
    retention_days: int = REMINDER_RETENTION_DAYS,
) -> int:
    before = clock.now_utc() - timedelta(days=retention_days)
    async with UnitOfWork(session_factory) as uow:
        repo = ReminderRepository(uow.session, clock)
        fires = await repo.purge_old_fires(before)
        reminders = await repo.purge_finished(before)
    return fires + reminders
