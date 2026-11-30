"""Servis DTO'lari (handlerlar ORM obyektini ko'rmaydi)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.tz import to_local
from app.modules.reminders.models import Reminder
from app.modules.reminders.parser import ParsedReminder


@dataclass(frozen=True, slots=True)
class ReminderView:
    id: int
    text: str
    due_at: datetime  # UTC
    tz: str
    rrule: str | None
    status: str  # active | fired | done
    offsets: tuple[int, ...]

    @property
    def due_local(self) -> datetime:
        return to_local(self.due_at, ZoneInfo(self.tz))

    @property
    def recurring(self) -> bool:
        return self.rrule is not None

    @classmethod
    def of(cls, r: Reminder) -> ReminderView:
        return cls(r.id, r.text, r.due_at, r.tz, r.rrule, r.status, tuple(r.offsets))


@dataclass(frozen=True, slots=True)
class CreateOutcome:
    """`reminder` None bo'lsa yaratilmadi: egasidan tasdiq kerak (`parsed.needs_confirmation`).
    Bot `parsed`ni pending_actions'ga yozadi, [Confirm] da `service.create(...)` chaqiradi."""

    parsed: ParsedReminder
    reminder: ReminderView | None


@dataclass(frozen=True, slots=True)
class DoneResult:
    reminder: ReminderView
    next_due_at: datetime | None  # takroriy bo'lsa keyingi occurrence (UTC)
