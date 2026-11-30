"""Hisobot matnlari (o'zbekcha, oddiy matn)."""

from __future__ import annotations

from datetime import date

from app.modules.reminders.texts import MONTHS_UZ, WEEKDAYS_UZ


def fmt_header(kind: str, d: date) -> str:
    greet = "Xayrli tong!" if kind == "morning" else "Xayrli kech! Kun xulosasi."
    return f"{greet}\n{WEEKDAYS_UZ[d.weekday()]}, {d.day}-{MONTHS_UZ[d.month - 1]}"
