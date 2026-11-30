"""Reminders xatolari. Xabarlarda foydalanuvchi matni YO'Q."""

from __future__ import annotations

from app.core.errors import AppError


class ReminderError(AppError):
    code = "reminder_error"


class ReminderNotFound(ReminderError):
    code = "reminder_not_found"


class InvalidReminder(ReminderError):
    """Vaqt o'tmishda, matn bo'sh, offset noto'g'ri va h.k."""

    code = "reminder_invalid"


class ReminderParseFailed(ReminderError):
    """`reason`: 'needs_time' (vaqt topilmadi) | 'unparseable' (tushunib bo'lmadi) | 'empty'."""

    code = "reminder_parse_failed"

    def __init__(self, reason: str) -> None:
        super().__init__(f"eslatmani parse qilib bo'lmadi: {reason}")
        self.reason = reason
