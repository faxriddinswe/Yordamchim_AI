from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import Any, ClassVar

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.db import session_scope
from app.core.errors import ExternalServiceError, ValidationFailed
from app.core.models import CacheEntry
from app.core.repositories import SettingsRepository
from app.modules.reminders.parser import ReminderParser
from app.modules.reminders.service import ReminderService
from app.modules.reports.api import (
    AiohttpJsonFetcher,
    ReportBuilder,
    ReportContext,
    ReportRunner,
    ReportSettings,
    Section,
    TodayRemindersSection,
    TomorrowRemindersSection,
    UnfinishedRemindersSection,
    WeatherSection,
    WeatherService,
    register_report_jobs,
)
from app.modules.reports.weather import DayWeather, parse_forecast
from app.scheduler.loop import Scheduler
from app.scheduler.registry import JobRegistry
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.sched_helpers import FakeNotifier, make_ctx, utc

Factory = async_sessionmaker[AsyncSession]

FORECAST: dict[str, Any] = {
    "daily": {
        "time": ["2026-11-30", "2026-12-01", "2026-12-02"],
        "weather_code": [51, 3, 0],
        "temperature_2m_max": [15.2, 14.7, 10.0],
        "temperature_2m_min": [5.6, 6.1, -1.0],
        "precipitation_probability_max": [0, 19, None],
    }
}


class FakeFetcher:
    def __init__(self, data: Any = FORECAST, fail: bool = False) -> None:
        self.data = data
        self.fail = fail
        self.calls: list[tuple[str, dict[str, str]]] = []

    async def get_json(self, url: str, params: Any) -> Any:
        self.calls.append((url, dict(params)))
        if self.fail:
            raise ExternalServiceError("down")
        return self.data


@pytest.fixture
async def ctx(session_factory: Factory, clock: FixedClock) -> UserContext:
    return await make_ctx(session_factory, clock)


# --- weather ---


def test_parse_forecast() -> None:
    w = parse_forecast(FORECAST, date(2026, 12, 1))
    assert w == DayWeather(3, 14.7, 6.1, 19)
    assert w is not None and w.description == "bulutli"
    assert parse_forecast(FORECAST, date(2026, 12, 2)) == DayWeather(0, 10.0, -1.0, None)
    assert parse_forecast(FORECAST, date(2030, 1, 1)) is None
    assert parse_forecast({"x": 1}, date(2026, 12, 1)) is None
    assert parse_forecast(None, date(2026, 12, 1)) is None
    bad = {"daily": {**FORECAST["daily"], "weather_code": [None, None, None]}}
    assert parse_forecast(bad, date(2026, 12, 1)) is None
    assert DayWeather(999, 1, 0, None).description == "ob-havo kodi 999"


async def test_weather_cache_one_hour(session_factory: Factory, clock: FixedClock) -> None:
    f = FakeFetcher()
    ws = WeatherService(session_factory, clock, f)
    day = date(2026, 11, 30)
    a = await ws.day(41.31, 69.28, "Asia/Tashkent", day)
    b = await ws.day(41.31, 69.28, "Asia/Tashkent", day)
    assert a == b and a is not None and len(f.calls) == 1
    url, params = f.calls[0]
    assert url.startswith("https://api.open-meteo.com/v1/forecast")
    assert params["latitude"] == "41.31" and params["timezone"] == "Asia/Tashkent"
    assert "apikey" not in " ".join(params).lower()
    clock.advance(timedelta(minutes=61))
    await ws.day(41.31, 69.28, "Asia/Tashkent", day)
    assert len(f.calls) == 2
    async with session_scope(session_factory) as s:
        assert await s.get(CacheEntry, ws._key(41.31, 69.28, day)) is not None


async def test_weather_failure_and_bad_shape_return_none(
    session_factory: Factory, clock: FixedClock
) -> None:
    assert (
        await WeatherService(session_factory, clock, FakeFetcher(fail=True)).day(
            1, 2, "UTC", date(2026, 11, 30)
        )
        is None
    )
    assert (
        await WeatherService(session_factory, clock, FakeFetcher(data={"daily": 5})).day(
            1, 2, "UTC", date(2026, 11, 30)
        )
        is None
    )


# --- HTTP fetcher (haqiqiy aiohttp server) ---


async def test_fetcher_retries_5xx_then_succeeds() -> None:
    hits = {"n": 0}

    async def handler(_r: web.Request) -> web.Response:
        hits["n"] += 1
        if hits["n"] < 3:
            return web.Response(status=503)
        return web.json_response({"ok": True})

    app = web.Application()
    app.router.add_get("/x", handler)
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    async with TestServer(app) as server:
        f = AiohttpJsonFetcher(sleep=fake_sleep)
        try:
            assert await f.get_json(str(server.make_url("/x")), {"a": "1"}) == {"ok": True}
        finally:
            await f.close()
    assert hits["n"] == 3 and len(sleeps) == 2 and sleeps[1] > sleeps[0]  # eksponensial


async def test_fetcher_gives_up_after_three_and_no_retry_on_404() -> None:
    hits = {"n": 0, "m": 0}

    async def always_429(_r: web.Request) -> web.Response:
        hits["n"] += 1
        return web.Response(status=429)

    async def not_found(_r: web.Request) -> web.Response:
        hits["m"] += 1
        return web.Response(status=404)

    async def not_json(_r: web.Request) -> web.Response:
        return web.Response(text="<html>")

    app = web.Application()
    app.router.add_get("/a", always_429)
    app.router.add_get("/b", not_found)
    app.router.add_get("/c", not_json)

    async def no_sleep(_d: float) -> None:
        return None

    async with TestServer(app) as server:
        f = AiohttpJsonFetcher(sleep=no_sleep)
        try:
            with pytest.raises(ExternalServiceError):
                await f.get_json(str(server.make_url("/a")), {})
            with pytest.raises(ExternalServiceError):
                await f.get_json(str(server.make_url("/b")), {})
            with pytest.raises(ExternalServiceError):
                await f.get_json(str(server.make_url("/c")), {})
        finally:
            await f.close()
    assert hits == {"n": 3, "m": 1}


async def test_fetcher_connection_error_retried() -> None:
    sleeps: list[float] = []

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    f = AiohttpJsonFetcher(sleep=fake_sleep)
    try:
        with pytest.raises(ExternalServiceError):
            await f.get_json("http://127.0.0.1:1/x", {})  # port yopiq
    finally:
        await f.close()
    assert len(sleeps) == 2


# --- builder ---


class P1:
    key: ClassVar[str] = "p1"
    kinds: ClassVar[frozenset[str]] = frozenset({"morning", "evening"})
    order: ClassVar[int] = 2

    async def build(self, ctx: ReportContext) -> Section | None:
        return Section("Birinchi:", ["a", "b"])


class Boom:
    key: ClassVar[str] = "boom"
    kinds: ClassVar[frozenset[str]] = frozenset({"morning"})
    order: ClassVar[int] = 1

    async def build(self, ctx: ReportContext) -> Section | None:
        raise RuntimeError("secret")


class Empty:
    key: ClassVar[str] = "empty"
    kinds: ClassVar[frozenset[str]] = frozenset({"morning"})
    order: ClassVar[int] = 3

    async def build(self, ctx: ReportContext) -> Section | None:
        return Section("Bo'sh:", [])


class Slow:
    key: ClassVar[str] = "slow"
    kinds: ClassVar[frozenset[str]] = frozenset({"morning"})
    order: ClassVar[int] = 4

    async def build(self, ctx: ReportContext) -> Section | None:
        await asyncio.sleep(60)
        return Section("x", ["y"])


async def test_builder_isolates_failures_orders_and_filters_kind(
    ctx: UserContext, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.modules.reports.providers.PROVIDER_TIMEOUT_SECONDS", 0.05)
    b = ReportBuilder()
    for p in (P1(), Boom(), Empty(), Slow()):
        b.register(p)
    with pytest.raises(ValueError, match="ulangan"):
        b.register(P1())
    assert b.keys == ["p1", "boom", "empty", "slow"]
    morning = await b.build(ReportContext.build(ctx, "morning", clock.now_utc()))
    assert morning.startswith("Xayrli tong!\nDushanba, 30-noyabr")
    assert "Birinchi:\n- a\n- b" in morning and "secret" not in morning and "Bo'sh" not in morning
    evening = await b.build(ReportContext.build(ctx, "evening", clock.now_utc()))
    assert evening.startswith("Xayrli kech!") and "Birinchi:" in evening
    empty = await ReportBuilder().build(ReportContext.build(ctx, "morning", clock.now_utc()))
    assert "ma'lumot yo'q" in empty


# --- real sections ---


async def test_morning_and_evening_with_reminders_and_weather(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    reminders = ReminderService(session_factory, clock, ReminderParser(None))
    await reminders.create(ctx, text="Dori ichish", due_local=datetime(2026, 11, 30, 18, 0))
    await reminders.create(ctx, text="Ertangi dars", due_local=datetime(2026, 12, 1, 10, 0))
    old = await reminders.create(
        ctx, text="Eskisi", due_local=datetime(2026, 11, 30, 14, 5), offsets=[0]
    )
    settings = ReportSettings(
        session_factory, clock, Scheduler(session_factory, clock, JobRegistry()).repo
    )
    ws = WeatherService(session_factory, clock, FakeFetcher())
    b = ReportBuilder()
    b.register(WeatherSection(ws, settings))
    b.register(TodayRemindersSection(reminders))
    b.register(UnfinishedRemindersSection(reminders))
    b.register(TomorrowRemindersSection(reminders))
    morning = await b.build(ReportContext.build(ctx, "morning", clock.now_utc()))
    assert "Ob-havo:\n- mayda yomg'ir, +6..+15 C" in morning
    assert "Open-Meteo.com" in morning
    assert "Bugungi eslatmalar:" in morning and "Dori ichish" in morning
    assert "Ertangi dars" not in morning
    # kechqurun: bajarilmagan (fired) + ertangi
    from app.modules.reminders.fires import FireProcessor

    clock.set(utc(2026, 11, 30, 9, 6))
    await FireProcessor(session_factory, clock, FakeNotifier()).process_due()
    clock.set(utc(2026, 11, 30, 15, 0))
    evening = await b.build(ReportContext.build(ctx, "evening", clock.now_utc()))
    assert "Bajarilmagan eslatmalar:" in evening and "Eskisi" in evening
    assert "Ertangi eslatmalar:" in evening and "Ertangi dars" in evening
    assert "Ob-havo" not in evening
    assert old.id


async def test_weather_disabled_and_failing_omitted(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    jobs = Scheduler(session_factory, clock, JobRegistry()).repo
    settings = ReportSettings(session_factory, clock, jobs)
    async with session_scope(session_factory) as s:
        await SettingsRepository(s, clock).set(ctx.user_id, "report.weather_enabled", False)
    rc = ReportContext.build(ctx, "morning", clock.now_utc())
    f = FakeFetcher()
    assert (
        await WeatherSection(WeatherService(session_factory, clock, f), settings).build(rc) is None
    )
    assert f.calls == []
    async with session_scope(session_factory) as s:
        await SettingsRepository(s, clock).set(ctx.user_id, "report.weather_enabled", True)
        await SettingsRepository(s, clock).set(ctx.user_id, "weather.lat", "yaroqsiz")
    cfg = await settings.weather_config(ctx)
    assert (cfg.lat, cfg.lon) == (41.31, 69.28)  # xato qiymat -> standart
    sec = WeatherSection(WeatherService(session_factory, clock, FakeFetcher(fail=True)), settings)
    assert await sec.build(rc) is None


# --- settings + jobs ---


async def test_ensure_jobs_defaults_and_set_time(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    jobs = Scheduler(session_factory, clock, JobRegistry()).repo
    rs = ReportSettings(session_factory, clock, jobs)
    await rs.ensure_jobs(ctx)
    await rs.ensure_jobs(ctx)  # idempotent
    m = await jobs.get(ctx.user_id, "reports.morning")
    e = await jobs.get(ctx.user_id, "reports.evening")
    assert m is not None and e is not None
    assert (m.cron, e.cron) == ("08:00", "20:00")
    assert m.next_run_at == utc(2026, 12, 1, 3, 0)  # 08:00 Toshkent; bugun 14:00 -> ertaga
    assert e.next_run_at == utc(2026, 11, 30, 15, 0)
    assert m.misfire_grace_seconds == 10800
    assert await rs.set_time(ctx, "morning", "7:30") == "07:30"
    m2 = await jobs.get(ctx.user_id, "reports.morning")
    assert m2 is not None and m2.cron == "07:30" and m2.next_run_at == utc(2026, 12, 1, 2, 30)
    assert await rs.get_time(ctx, "morning") == "07:30"
    for bad in ("25:00", "abc"):
        with pytest.raises(ValidationFailed):
            await rs.set_time(ctx, "morning", bad)
    with pytest.raises(ValidationFailed):
        await rs.set_time(ctx, "noon", "10:00")
    await rs.set_enabled(ctx, "evening", False)
    assert await rs.is_enabled(ctx, "evening") is False
    e2 = await jobs.get(ctx.user_id, "reports.evening")
    assert e2 is not None and e2.enabled is False


async def test_set_time_without_existing_job_creates_it(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    jobs = Scheduler(session_factory, clock, JobRegistry()).repo
    rs = ReportSettings(session_factory, clock, jobs)
    await rs.set_time(ctx, "evening", "21:15")
    j = await jobs.get(ctx.user_id, "reports.evening")
    assert j is not None and j.cron == "21:15"


async def test_report_job_end_to_end_idempotent_and_missed_grace(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    sender = FakeNotifier()
    reminders = ReminderService(session_factory, clock, ReminderParser(None))
    await reminders.create(ctx, text="Bugungi ish", due_local=datetime(2026, 12, 1, 12, 0))
    b = ReportBuilder()
    b.register(TodayRemindersSection(reminders))
    sch = Scheduler(session_factory, clock, reg)
    register_report_jobs(reg, ReportRunner(session_factory, clock, b, sender))
    rs = ReportSettings(session_factory, clock, sch.repo)
    await rs.ensure_jobs(ctx)
    # 08:00 (03:00 UTC) dan 1 soat keyin bot yondi: grace ichida -> yuboriladi
    clock.set(utc(2026, 12, 1, 4, 0))
    assert (await sch.tick()).ok >= 1
    assert len(sender.texts) == 1 and "Bugungi ish" in sender.texts[0][1]
    assert sender.texts[0][0] == 42
    # xuddi shu kun uchun qayta ishga tushirish (crash/yoki qo'lda reschedule): dublikat yo'q
    await sch.repo.reschedule(
        ctx.user_id, "reports.morning", "", cron="08:00", next_run_at=utc(2026, 12, 1, 3, 0)
    )
    await sch.tick()
    assert len(sender.texts) == 1
    # keyingi kun 4 soat kechikib: SKIP (grace 3 soat)
    await sch.repo.reschedule(
        ctx.user_id, "reports.morning", "", cron="08:00", next_run_at=utc(2026, 12, 2, 3, 0)
    )
    clock.set(utc(2026, 12, 2, 7, 30))
    await sch.tick()
    assert len(sender.texts) == 1
    job = await sch.repo.get(ctx.user_id, "reports.morning")
    assert job is not None and job.last_status == "misfire_skipped"


async def test_report_disabled_not_sent(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    sender = FakeNotifier()
    b = ReportBuilder()
    b.register(P1())
    runner = ReportRunner(session_factory, clock, b, sender)
    sch = Scheduler(session_factory, clock, reg)
    register_report_jobs(reg, runner)
    rs = ReportSettings(session_factory, clock, sch.repo)
    await rs.ensure_jobs(ctx)
    async with session_scope(session_factory) as s:
        await SettingsRepository(s, clock).set(ctx.user_id, "report.morning_enabled", False)
    from app.scheduler.registry import JobContext

    jc = JobContext(1, ctx.user_id, "reports.morning", "", clock.now_utc(), clock.now_utc(), 1)
    assert await runner.run("morning", jc) is False
    assert sender.texts == []
    # yuborish xatosi: marker yozilmaydi, keyin qayta urinish yuboradi
    async with session_scope(session_factory) as s:
        await SettingsRepository(s, clock).set(ctx.user_id, "report.morning_enabled", True)
    sender.fail_next = 1
    with pytest.raises(ConnectionError):
        await runner.run("morning", jc)
    assert await runner.run("morning", jc) is True
