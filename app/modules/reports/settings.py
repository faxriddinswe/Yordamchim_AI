"""Hisobot sozlamalari (`settings` jadvali) va `scheduled_jobs` bilan sinxronlash."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import delete, or_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.context import UserContext
from app.core.db import UnitOfWork
from app.core.errors import ValidationFailed
from app.core.models import Setting, User
from app.core.repositories import SettingsRepository
from app.modules.reports.weather import DEFAULT_LAT, DEFAULT_LON
from app.scheduler.repository import JobRepository
from app.scheduler.schedule import next_cron_run, valid_hhmm

Kind = Literal["morning", "evening"]
DEFAULT_TIMES: dict[str, str] = {"morning": "08:00", "evening": "20:00"}  # S3
REPORT_GRACE_SECONDS = 3 * 3600  # ADR-0001: kechikkan hisobot 3 soatgacha yuboriladi
JOB_KIND = {"morning": "reports.morning", "evening": "reports.evening"}


def time_key(kind: str) -> str:
    return f"report.{kind}_time"


def enabled_key(kind: str) -> str:
    return f"report.{kind}_enabled"


def last_sent_key(kind: str) -> str:
    return f"report.last_sent.{kind}"


@dataclass(frozen=True, slots=True)
class WeatherConfig:
    enabled: bool
    lat: float
    lon: float


class ReportSettings:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        jobs: JobRepository,
    ) -> None:
        self._factory = session_factory
        self._clock = clock
        self._jobs = jobs

    @staticmethod
    def _check_kind(kind: str) -> None:
        if kind not in DEFAULT_TIMES:
            raise ValidationFailed("hisobot turi 'morning' yoki 'evening'")

    async def get_time(self, ctx: UserContext, kind: str) -> str:
        self._check_kind(kind)
        async with UnitOfWork(self._factory) as uow:
            value = await SettingsRepository(uow.session, self._clock).get(
                ctx.user_id, time_key(kind), DEFAULT_TIMES[kind]
            )
        return str(value)

    async def is_enabled(self, ctx: UserContext, kind: str) -> bool:
        self._check_kind(kind)
        async with UnitOfWork(self._factory) as uow:
            value = await SettingsRepository(uow.session, self._clock).get(
                ctx.user_id, enabled_key(kind), True
            )
        return bool(value)

    async def set_time(self, ctx: UserContext, kind: str, hhmm: str) -> str:
        """`/report_time morning 07:30`. Settings + job.next_run_at yangilanadi. Normallashgan
        'HH:MM' qaytaradi; format xato bo'lsa ValidationFailed."""
        self._check_kind(kind)
        value = valid_hhmm(hhmm)
        async with UnitOfWork(self._factory) as uow:
            await SettingsRepository(uow.session, self._clock).set(
                ctx.user_id, time_key(kind), value
            )
        await self._sync_job(ctx, kind, value)
        return value

    async def set_enabled(self, ctx: UserContext, kind: str, enabled: bool) -> None:
        self._check_kind(kind)
        async with UnitOfWork(self._factory) as uow:
            await SettingsRepository(uow.session, self._clock).set(
                ctx.user_id, enabled_key(kind), enabled
            )
        await self._jobs.set_enabled(ctx.user_id, JOB_KIND[kind], "", enabled)

    async def _sync_job(self, ctx: UserContext, kind: str, hhmm: str) -> None:
        nxt = next_cron_run(hhmm, self._clock.now_utc(), ctx.tz)
        if not await self._jobs.reschedule(
            ctx.user_id, JOB_KIND[kind], "", cron=hhmm, next_run_at=nxt
        ):
            await self.ensure_jobs(ctx)

    async def ensure_jobs(self, ctx: UserContext) -> None:
        """Startda: 08:00/20:00 joblari mavjud bo'lmasa yaratadi (mavjudini o'zgartirmaydi)."""
        now = self._clock.now_utc()
        for kind in DEFAULT_TIMES:
            hhmm = await self.get_time(ctx, kind)
            await self._jobs.ensure(
                user_id=ctx.user_id,
                kind=JOB_KIND[kind],
                cron=hhmm,
                next_run_at=next_cron_run(hhmm, now, ctx.tz),
                misfire_grace_seconds=REPORT_GRACE_SECONDS,
                enabled=await self.is_enabled(ctx, kind),
            )

    async def reset(self, user_id: int) -> int:
        """`/wipe reports`: `report.*`/`weather.*` sozlamalari o'chadi, joblar defaultga
        (08:00/20:00, yoqilgan) qaytadi. O'chirilgan sozlamalar soni qaytadi. Idempotent."""
        async with UnitOfWork(self._factory) as uow:
            res = await uow.session.execute(
                delete(Setting).where(
                    Setting.user_id == user_id,
                    or_(Setting.key.like("report.%"), Setting.key.like("weather.%")),
                )
            )
            n = int(res.rowcount or 0)  # type: ignore[attr-defined]
            user = await uow.session.get(User, user_id)
            if user is None:
                return n
            ctx = UserContext(user.id, user.telegram_user_id, ZoneInfo(user.tz), user.locale)
        now = self._clock.now_utc()
        for kind, hhmm in DEFAULT_TIMES.items():
            nxt = next_cron_run(hhmm, now, ctx.tz)
            if not await self._jobs.reschedule(
                user_id, JOB_KIND[kind], "", cron=hhmm, next_run_at=nxt, enabled=True
            ):
                await self.ensure_jobs(ctx)
                break
        return n

    async def weather_config(self, ctx: UserContext) -> WeatherConfig:
        async with UnitOfWork(self._factory) as uow:
            repo = SettingsRepository(uow.session, self._clock)
            enabled = await repo.get(ctx.user_id, "report.weather_enabled", True)
            lat = await repo.get(ctx.user_id, "weather.lat", DEFAULT_LAT)
            lon = await repo.get(ctx.user_id, "weather.lon", DEFAULT_LON)
        try:
            return WeatherConfig(bool(enabled), float(lat), float(lon))
        except (TypeError, ValueError):
            return WeatherConfig(bool(enabled), DEFAULT_LAT, DEFAULT_LON)
