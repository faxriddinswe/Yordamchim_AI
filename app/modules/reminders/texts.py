"""Eslatma matnlari (o'zbekcha, oddiy matn; parse_mode yo'q -> foydalanuvchi matni xavfsiz)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.tz import to_local
from app.modules.reminders.notifier import FireMessage

WEEKDAYS_UZ = ("Dushanba", "Seshanba", "Chorshanba", "Payshanba", "Juma", "Shanba", "Yakshanba")
MONTHS_UZ = (
    "yanvar", "fevral", "mart", "aprel", "may", "iyun",
    "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr",
)  # fmt: skip
RECURRENCE_UZ = {
    "DAILY": "har kuni",
    "WEEKLY": "har hafta",
    "MONTHLY": "har oy",
    "YEARLY": "har yili",
}


def fmt_when(dt: datetime, tz: ZoneInfo) -> str:
    loc = to_local(dt, tz)
    return f"{loc.day}-{MONTHS_UZ[loc.month - 1]} {loc:%H:%M}"


def _offset_label(offset: int) -> str:
    if offset == 0:
        return "Eslatma"
    mins = -offset
    if mins % 1440 == 0:
        n = mins // 1440
        return "Ertaga" if n == 1 else f"{n} kundan keyin"
    if mins % 60 == 0:
        return f"{mins // 60} soatdan keyin"
    return f"{mins} daqiqadan keyin"


def format_fire(msg: FireMessage) -> str:
    tz = ZoneInfo(msg.tz)
    head = _offset_label(msg.offset_minutes)
    if msg.offset_minutes != 0:
        line = f"{head}: {msg.text}\n({fmt_when(msg.due_at, tz)})"
    else:
        line = f"{head}: {msg.text}"
    if msg.late:
        line += "\n(kechikib yuborildi: bot ishlamay turgan edi)"
    return line


def format_reminder_line(text: str, due_at: datetime, tz: ZoneInfo, rrule: str | None) -> str:
    rec = ""
    if rrule:
        freq = rrule.split(";")[0].removeprefix("FREQ=")
        rec = f" ({RECURRENCE_UZ.get(freq, 'takroriy')})"
    return f"{fmt_when(due_at, tz)}{rec} - {text}"
