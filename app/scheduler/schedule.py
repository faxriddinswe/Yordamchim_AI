"""Jadval hisoblash (cron o'rniga oddiy parser; croniter kerak emas).

Format: "HH:MM" (har kuni) yoki "HH:MM@mon,thu" (haftalik). Mahalliy vaqt `tz` bo'yicha
talqin qilinadi, natija UTC. DST: gap (soat oldinga) -> oldinga siljiydi, fold -> birinchi
marta (`app.core.tz.local_to_utc`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.errors import ValidationFailed
from app.core.tz import ensure_aware, local_to_utc

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_SPEC_RE = re.compile(
    r"^(?P<h>[01]\d|2[0-3]):(?P<m>[0-5]\d)(?:@(?P<days>[a-z]{3}(?:,[a-z]{3})*))?$"
)
_MAX_SCAN_DAYS = 8


@dataclass(frozen=True, slots=True)
class CronSpec:
    at: time
    weekdays: frozenset[int]  # 0=mon .. 6=sun; bo'sh = har kuni

    def format(self) -> str:
        base = f"{self.at:%H:%M}"
        if not self.weekdays:
            return base
        return base + "@" + ",".join(_WEEKDAYS[d] for d in sorted(self.weekdays))


def parse_cron(spec: str) -> CronSpec:
    m = _SPEC_RE.match(spec)
    if m is None:
        raise ValidationFailed(f"noto'g'ri jadval formati: {spec!r} (kutilgan 'HH:MM[@mon,thu]')")
    days: set[int] = set()
    if m["days"]:
        for name in m["days"].split(","):
            if name not in _WEEKDAYS:
                raise ValidationFailed(f"noma'lum hafta kuni: {name!r}")
            days.add(_WEEKDAYS.index(name))
    return CronSpec(time(int(m["h"]), int(m["m"])), frozenset(days))


def valid_hhmm(value: str) -> str:
    """'7:30' / '07:30' -> '07:30'; aks holda ValidationFailed."""
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", value)
    if m is None or int(m[1]) > 23 or int(m[2]) > 59:
        raise ValidationFailed("vaqt formati noto'g'ri (masalan 07:30)")
    return f"{int(m[1]):02d}:{m[2]}"


def next_cron_run(spec: str | CronSpec, after: datetime, tz: ZoneInfo) -> datetime:
    """`after` dan KEYINGI (qat'iy katta) occurrence, UTC."""
    cs = parse_cron(spec) if isinstance(spec, str) else spec
    local_after = ensure_aware(after).astimezone(tz)
    day = local_after.date()
    for k in range(_MAX_SCAN_DAYS + 1):
        d = day + timedelta(days=k)
        if cs.weekdays and d.weekday() not in cs.weekdays:
            continue
        cand = local_to_utc(datetime.combine(d, cs.at), tz)
        if cand > after:
            return cand
    raise ValidationFailed("keyingi bajarilish vaqtini hisoblab bo'lmadi")  # pragma: no cover


def next_interval_run(scheduled: datetime, interval_seconds: int, now: datetime) -> datetime:
    """Kadans saqlanadi (drift yo'q), lekin o'tib ketgan davrlar coalesce: natija > now."""
    step = timedelta(seconds=interval_seconds)
    if now < scheduled:
        return scheduled + step
    k = int((now - scheduled) / step) + 1
    return scheduled + k * step
