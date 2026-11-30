"""Fire'larni rejalash: sof funksiyalar (offset hisobi, DST) — I/O yo'q."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.tz import local_to_utc, to_local
from app.modules.reminders.errors import InvalidReminder

DEFAULT_OFFSETS: tuple[int, ...] = (-1440, -60, 0)  # S2: 1 kun, 1 soat, vaqtida
MAX_OFFSETS = 5
MAX_OFFSET_MINUTES = 14 * 1440


def normalize_offsets(offsets: Iterable[int] | None) -> list[int]:
    """Tekshiradi, takrorni olib tashlaydi, eng erta (eng katta manfiy) birinchi."""
    if offsets is None:
        return list(DEFAULT_OFFSETS)
    result = sorted({int(o) for o in offsets})
    if not result or len(result) > MAX_OFFSETS:
        raise InvalidReminder(f"offsetlar soni 1..{MAX_OFFSETS} bo'lishi kerak")
    if result[-1] > 0 or result[0] < -MAX_OFFSET_MINUTES:
        raise InvalidReminder("offset 0 dan kichik yoki teng va 14 kundan oshmasligi kerak")
    return result


def fire_time(due_at: datetime, offset_minutes: int, tz: ZoneInfo) -> datetime:
    """Kun karrali offset (-1440, -2880...) MAHALLIY devor soatida ("kecha shu vaqtda"),
    qolganlari mutlaq daqiqa ("1 soat oldin" DST'da ham aynan 60 daqiqa)."""
    if offset_minutes == 0:
        return due_at
    if offset_minutes % 1440 == 0:
        local = to_local(due_at, tz).replace(tzinfo=None)
        return local_to_utc(local - timedelta(days=-offset_minutes // 1440), tz)
    return due_at + timedelta(minutes=offset_minutes)


def plan_fires(
    due_at: datetime, offsets: Sequence[int], tz: ZoneInfo, now: datetime
) -> list[tuple[int, datetime]]:
    """(offset, fire_at) — o'tib ketgan offsetlar yaratilmaydi (ARCHITECTURE 6.2).
    Hech biri qolmasa va due_at hali kelmagan bo'lsa vaqtida (0) fire qo'shiladi; due_at ham
    o'tib ketgan bo'lsa bo'sh ro'yxat (o'tmishdagi fire yaratilmaydi)."""
    planned = [(o, fire_time(due_at, o, tz)) for o in offsets]
    future = [(o, t) for o, t in planned if t > now]
    if not future and due_at > now:
        future = [(0, due_at)]
    return future
