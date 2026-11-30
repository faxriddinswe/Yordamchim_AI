"""Occurrence hayot sikli: fire'lar tugagach keyingisiga o'tish yoki 'fired' holati."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.modules.reminders.models import Reminder
from app.modules.reminders.planning import normalize_offsets, plan_fires
from app.modules.reminders.recurrence import next_occurrence
from app.modules.reminders.repository import ReminderRepository


async def advance_series(repo: ReminderRepository, reminder: Reminder, now: datetime) -> datetime:
    """Takroriy: `max(now, joriy due)` dan keyingi occurrence'ga o'tadi (o'tib ketganlar
    coalesce: restartdan keyin 5 ta eslatma ketma-ket kelmaydi), fire'larini yaratadi."""
    if reminder.rrule is None or reminder.series_start_at is None:
        raise ValueError("advance_series faqat takroriy eslatma uchun")
    tz = ZoneInfo(reminder.tz)
    after = max(now, reminder.due_at)
    nxt = next_occurrence(reminder.series_start_at, reminder.rrule, tz, after)
    reminder.due_at = nxt
    reminder.status = "active"
    reminder.updated_at = now
    await repo.add_fires(reminder.id, plan_fires(nxt, normalize_offsets(reminder.offsets), tz, now))
    return nxt


async def finalize_occurrence(repo: ReminderRepository, reminder: Reminder, now: datetime) -> None:
    """Fire terminal holatga (sent/skipped/failed) o'tgandan keyin chaqiriladi."""
    if reminder.rrule is not None:
        # snooze fire'lari qatorni (seriyani) bloklamaydi
        if await repo.count_pending(reminder.id, include_snooze=False) == 0:
            await advance_series(repo, reminder, now)
        return
    if await repo.count_pending(reminder.id, include_snooze=True) == 0:
        reminder.status = "fired"
        reminder.updated_at = now
