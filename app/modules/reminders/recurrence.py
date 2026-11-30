"""Takroriylik (sof kod, LLM yo'q). RFC 5545 qismi:
FREQ=DAILY|WEEKLY|MONTHLY|YEARLY[;INTERVAL=n][;BYDAY=MO,TU,...] (BYDAY faqat WEEKLY).

Hisob mahalliy devor soatida, `series_start` ankeriga nisbatan (k-chi occurrence); oy oxiri
clamp qilinadi (31-yanvar -> 28/29-fevral, keyin yana 31-mart: siljish yo'q). DST: gap'da vaqt
oldinga siljiydi, fold'da birinchi (`app.core.tz.local_to_utc`).
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.core.errors import ValidationFailed
from app.core.tz import ensure_aware, local_to_utc, to_local

Freq = Literal["DAILY", "WEEKLY", "MONTHLY", "YEARLY"]
_FREQS: tuple[Freq, ...] = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
_LLM_FREQ: dict[str, Freq] = {
    "daily": "DAILY",
    "weekly": "WEEKLY",
    "monthly": "MONTHLY",
    "yearly": "YEARLY",
}
_BYDAY = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
_LLM_DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
_MAX_INTERVAL = 365
_MAX_ITER = 100_000


@dataclass(frozen=True, slots=True)
class Recurrence:
    freq: Freq
    interval: int = 1
    byday: tuple[int, ...] = ()  # 0=dushanba..6; faqat WEEKLY

    def format(self) -> str:
        base = f"FREQ={self.freq}"
        if self.interval != 1:
            base += f";INTERVAL={self.interval}"
        if self.byday:
            base += ";BYDAY=" + ",".join(_BYDAY[d] for d in self.byday)
        return base

    @classmethod
    def from_llm(cls, value: str, interval: int = 1, weekdays: Sequence[str] = ()) -> Recurrence:
        """LLM chiqishi (`daily|weekly|monthly|yearly`, interval, ['mon', ...]) -> Recurrence."""
        try:
            freq = _LLM_FREQ[value]
            days = tuple(sorted({_LLM_DAYS[d] for d in weekdays}))
        except KeyError:
            raise ValidationFailed(f"noma'lum takrorlanish: {value!r}") from None
        if not 1 <= interval <= _MAX_INTERVAL or (days and freq != "WEEKLY"):
            raise ValidationFailed("noto'g'ri takrorlanish parametrlari")
        return cls(freq, interval, days)

    @classmethod
    def parse(cls, rrule: str) -> Recurrence:
        parts = dict(p.split("=", 1) for p in rrule.split(";") if "=" in p)
        freq = next((f for f in _FREQS if f == parts.get("FREQ")), None)
        if freq is None or not set(parts) <= {"FREQ", "INTERVAL", "BYDAY"}:
            raise ValidationFailed("qo'llab-quvvatlanmaydigan rrule")
        byday: tuple[int, ...] = ()
        if "BYDAY" in parts:
            names = parts["BYDAY"].split(",")
            if freq != "WEEKLY" or not all(n in _BYDAY for n in names):
                raise ValidationFailed("noto'g'ri BYDAY")
            byday = tuple(sorted({_BYDAY.index(n) for n in names}))
        raw = parts.get("INTERVAL", "1")
        if not re.fullmatch(r"\d{1,3}", raw) or not 1 <= int(raw) <= _MAX_INTERVAL:
            raise ValidationFailed("noto'g'ri INTERVAL")
        return cls(freq, int(raw), byday)


def _add_months(anchor: datetime, months: int) -> datetime:
    total = anchor.year * 12 + (anchor.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return anchor.replace(year=year, month=month, day=day)


def _occurrence_local(anchor: datetime, rec: Recurrence, k: int) -> datetime:
    n = k * rec.interval
    if rec.freq == "DAILY":
        return anchor + timedelta(days=n)
    if rec.freq == "WEEKLY":
        return anchor + timedelta(weeks=n)
    if rec.freq == "MONTHLY":
        return _add_months(anchor, n)
    return _add_months(anchor, 12 * n)


def occurrence_utc(series_start: datetime, rec: Recurrence, tz: ZoneInfo, k: int) -> datetime:
    anchor = to_local(ensure_aware(series_start), tz).replace(tzinfo=None)
    return local_to_utc(_occurrence_local(anchor, rec, k), tz)


def next_occurrence(
    series_start: datetime, rec: Recurrence | str, tz: ZoneInfo, after: datetime
) -> datetime:
    """`after` dan KEYINGI (qat'iy katta) occurrence, UTC."""
    r = Recurrence.parse(rec) if isinstance(rec, str) else rec
    after = ensure_aware(after)
    if r.byday:
        return _next_weekly_byday(series_start, r, tz, after)
    start_local = to_local(series_start, tz)
    after_local = to_local(after, tz)
    days = (after_local.date() - start_local.date()).days
    if days < 0:
        k = 0
    elif r.freq == "DAILY":
        k = days // r.interval
    elif r.freq == "WEEKLY":
        k = days // (7 * r.interval)
    elif r.freq == "MONTHLY":
        k = (
            (after_local.year - start_local.year) * 12 + after_local.month - start_local.month
        ) // (r.interval)
    else:
        k = (after_local.year - start_local.year) // r.interval
    k = max(0, k - 1)  # xavfsiz pastki chegara, keyin oldinga yuramiz
    for _ in range(_MAX_ITER):
        cand = occurrence_utc(series_start, r, tz, k)
        if cand > after:
            return cand
        k += 1
    raise ValidationFailed("keyingi occurrence topilmadi")  # pragma: no cover


def _next_weekly_byday(
    series_start: datetime, rec: Recurrence, tz: ZoneInfo, after: datetime
) -> datetime:
    """Haftalik, bir nechta kun (masalan seshanba+payshanba). Hafta dushanbadan boshlanadi;
    INTERVAL=n har n-chi hafta. Boshlanish momentidan oldingi kunlar o'tkazib yuboriladi."""
    anchor = to_local(series_start, tz).replace(tzinfo=None)
    monday = anchor.date() - timedelta(days=anchor.weekday())
    weeks_since = (to_local(after, tz).date() - monday).days // 7
    w = max(0, weeks_since // rec.interval - 1)
    for _ in range(_MAX_ITER):
        week_monday = monday + timedelta(weeks=w * rec.interval)
        for d in rec.byday:
            local = datetime.combine(week_monday + timedelta(days=d), anchor.time())
            if local < anchor:
                continue
            cand = local_to_utc(local, tz)
            if cand > after:
                return cand
        w += 1
    raise ValidationFailed("keyingi occurrence topilmadi")  # pragma: no cover
