"""UTC <-> Asia/Tashkent yordamchilari. DBda UTC, foydalanuvchiga mahalliy vaqt."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

TASHKENT = ZoneInfo("Asia/Tashkent")  # UTC+5, DST yo'q


def ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("naive datetime qabul qilinmaydi")
    return dt


def to_utc(dt: datetime) -> datetime:
    return ensure_aware(dt).astimezone(UTC)


def to_local(dt: datetime, tz: ZoneInfo = TASHKENT) -> datetime:
    return ensure_aware(dt).astimezone(tz)


def local_to_utc(naive_local: datetime, tz: ZoneInfo = TASHKENT) -> datetime:
    """Mahalliy (naive) devor vaqtini UTC'ga o'tkazadi (foydalanuvchi kiritgan '09:00')."""
    if naive_local.tzinfo is not None:
        raise ValueError("naive mahalliy vaqt kutilgan")
    return naive_local.replace(tzinfo=tz).astimezone(UTC)


def local_date(dt: datetime, tz: ZoneInfo = TASHKENT) -> date:
    return to_local(dt, tz).date()


def local_day_bounds_utc(day: date, tz: ZoneInfo = TASHKENT) -> tuple[datetime, datetime]:
    """Mahalliy kunning [boshi, keyingi kun boshi) oralig'i, UTC'da."""
    start = datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)
    end = datetime.combine(date.fromordinal(day.toordinal() + 1), time.min, tzinfo=tz).astimezone(
        UTC
    )
    return start, end


def month_start_utc(dt: datetime, tz: ZoneInfo = TASHKENT) -> datetime:
    """dt joylashgan mahalliy oyning boshi (UTC'da); LLM oylik budget hisobi uchun."""
    loc = to_local(dt, tz)
    return datetime(loc.year, loc.month, 1, tzinfo=tz).astimezone(UTC)


def format_local(dt: datetime, tz: ZoneInfo = TASHKENT) -> str:
    return to_local(dt, tz).strftime("%Y-%m-%d %H:%M")
