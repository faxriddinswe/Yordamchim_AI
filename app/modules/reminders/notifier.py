"""Eslatma yuborish porti (adapter: `app/bot/scheduler_notifier.py`; testda fake)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class FireMessage:
    reminder_id: int
    fire_id: int
    user_id: int
    telegram_user_id: int
    text: str
    due_at: datetime  # UTC (shu occurrence)
    tz: str
    offset_minutes: int  # 0 = vaqtida; -60 = 1 soat oldin
    late: bool  # kechikib yuborilmoqda
    is_snooze: bool
    recurring: bool


class ReminderNotifier(Protocol):
    async def send_reminder(self, msg: FireMessage) -> int | None:
        """Telegram message_id qaytaradi. Xatoda istisno ko'taradi (scheduler retry qiladi).
        Snooze/Done tugmalari: `callback_data` ichida faqat reminder_id (maxfiy payload yo'q)."""
        ...
