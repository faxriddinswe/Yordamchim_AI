"""Hozirgi bo'limlar: eslatmalar (bugun / ertaga / bajarilmagan) va ob-havo."""

from __future__ import annotations

from datetime import timedelta
from typing import ClassVar

from app.core.context import UserContext
from app.core.tz import to_local
from app.modules.reminders.api import ReminderService, ReminderView, format_reminder_line
from app.modules.reports.providers import ReportContext, Section
from app.modules.reports.settings import ReportSettings
from app.modules.reports.weather import WeatherService

MAX_LINES = 15


def _lines(items: list[ReminderView], ctx: UserContext) -> list[str]:
    out = [format_reminder_line(r.text, r.due_at, ctx.tz, r.rrule) for r in items[:MAX_LINES]]
    if len(items) > MAX_LINES:
        out.append(f"... va yana {len(items) - MAX_LINES} ta")
    return out


class TodayRemindersSection:
    key: ClassVar[str] = "reminders_today"
    kinds: ClassVar[frozenset[str]] = frozenset({"morning"})
    order: ClassVar[int] = 20

    def __init__(self, reminders: ReminderService) -> None:
        self._svc = reminders

    async def build(self, ctx: ReportContext) -> Section | None:
        items = await self._svc.due_on(ctx.user, ctx.local_date)
        return Section("Bugungi eslatmalar:", _lines(items, ctx.user)) if items else None


class TomorrowRemindersSection:
    key: ClassVar[str] = "reminders_tomorrow"
    kinds: ClassVar[frozenset[str]] = frozenset({"evening"})
    order: ClassVar[int] = 30

    def __init__(self, reminders: ReminderService) -> None:
        self._svc = reminders

    async def build(self, ctx: ReportContext) -> Section | None:
        items = await self._svc.due_on(ctx.user, ctx.local_date + timedelta(days=1))
        return Section("Ertangi eslatmalar:", _lines(items, ctx.user)) if items else None


class UnfinishedRemindersSection:
    """Yuborilgan, lekin bajarildi deb belgilanmagan eslatmalar (kechki hisobot)."""

    key: ClassVar[str] = "reminders_unfinished"
    kinds: ClassVar[frozenset[str]] = frozenset({"evening"})
    order: ClassVar[int] = 20

    def __init__(self, reminders: ReminderService) -> None:
        self._svc = reminders

    async def build(self, ctx: ReportContext) -> Section | None:
        items = await self._svc.unfinished(ctx.user)
        return Section("Bajarilmagan eslatmalar:", _lines(items, ctx.user)) if items else None


class WeatherSection:
    key: ClassVar[str] = "weather"
    kinds: ClassVar[frozenset[str]] = frozenset({"morning"})
    order: ClassVar[int] = 10

    def __init__(self, weather: WeatherService, settings: ReportSettings) -> None:
        self._weather = weather
        self._settings = settings

    async def build(self, ctx: ReportContext) -> Section | None:
        cfg = await self._settings.weather_config(ctx.user)
        if not cfg.enabled:
            return None
        w = await self._weather.day(
            cfg.lat, cfg.lon, str(ctx.user.tz), to_local(ctx.now, ctx.user.tz).date()
        )
        if w is None:
            return None
        parts = [f"{w.description}, {w.tmin:+.0f}..{w.tmax:+.0f} C"]
        if w.precip_prob is not None:
            parts.append(f"yog'in ehtimoli {w.precip_prob}%")
        return Section("Ob-havo:", [", ".join(parts)], footer="(Ob-havo: Open-Meteo.com)")
