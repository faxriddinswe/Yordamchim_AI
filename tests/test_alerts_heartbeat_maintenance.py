from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from app.core.alerts import Alerter, NullAlerter
from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.db import session_scope
from app.core.health import HealthService
from app.core.models import CacheEntry, LlmUsage, PendingAction
from app.core.repositories import PendingActionRepository
from app.scheduler.heartbeat import HeartbeatStore, format_restart_message
from app.scheduler.loop import Scheduler
from app.scheduler.maintenance import (
    Maintenance,
    MaintenanceError,
    core_tasks,
    ensure_maintenance_job,
    register_maintenance_job,
)
from app.scheduler.registry import JobRegistry
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.sched_helpers import make_ctx, utc

Factory = async_sessionmaker[AsyncSession]


@pytest.fixture
async def ctx(session_factory: Factory, clock: FixedClock) -> UserContext:
    return await make_ctx(session_factory, clock)


# --- alerts ---


async def test_alerter_rate_limits_per_key_and_force(clock: FixedClock) -> None:
    sent: list[str] = []

    async def send(t: str) -> None:
        sent.append(t)

    a = Alerter(send, clock)
    assert await a.notify_owner("k", "bir") is True
    assert await a.notify_owner("k", "ikki") is False  # cooldown
    assert await a.notify_owner("other", "uch") is True
    assert await a.notify_owner("k", "force", force=True) is True
    clock.advance(timedelta(minutes=31))
    assert await a.notify_owner("k", "tort") is True
    assert sent == ["bir", "uch", "force", "tort"]


async def test_alerter_send_failure_no_raise_no_cooldown(clock: FixedClock) -> None:
    calls = {"n": 0}

    async def send(t: str) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("x")

    a = Alerter(send, clock)
    assert await a.notify_owner("k", "m") is False
    assert await a.notify_owner("k", "m") is True  # cooldown o'rnatilmagan edi


async def test_alerter_truncates_and_prunes(clock: FixedClock) -> None:
    sent: list[str] = []

    async def send(t: str) -> None:
        sent.append(t)

    a = Alerter(send, clock)
    await a.notify_owner("k", "x" * 2000)
    assert len(sent[0]) == 500
    for i in range(300):  # _MAX_KEYS dan oshsa tozalanadi, xotira cheksiz o'smaydi
        await a.notify_owner(f"key{i}", "m")
    assert len(a._last) <= 300
    clock.advance(timedelta(hours=1))
    await a.notify_owner("fresh", "m")
    assert len(a._last) < 300
    assert await NullAlerter().notify_owner("k", "m") is False


# --- heartbeat ---


async def test_heartbeat_first_start_clean_stop_and_crash(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    hb = HeartbeatStore(session_factory, clock, ctx.user_id)
    assert await hb.startup_check() is None  # birinchi ishga tushish
    await hb.beat(clock.now_utc())
    await hb.mark_clean_shutdown()
    assert await HeartbeatStore(session_factory, clock, ctx.user_id).startup_check() is None
    # endi crash: beat bor, clean yo'q
    clock.advance(timedelta(minutes=5))
    await hb.beat(clock.now_utc())
    clock.advance(timedelta(minutes=12))
    info = await HeartbeatStore(session_factory, clock, ctx.user_id).startup_check()
    assert info is not None
    assert info.downtime_seconds == 12 * 60
    msg = format_restart_message(info, ZoneInfo("Asia/Tashkent"))
    assert "12 daqiqa" in msg and "14:05" in msg
    # tiklangan sessiya o'zi ham yana "clean emas" turadi, lekin crash qayta xabar qilinmaydi
    # (yangi startup_check chaqirilsagina): bu yerda ikkinchi chaqiruv ham crash deydi
    again = await HeartbeatStore(session_factory, clock, ctx.user_id).startup_check()
    assert again is not None and again.downtime_seconds == 0


async def test_heartbeat_corrupt_value_ignored(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    from app.core.repositories import SettingsRepository

    async with session_scope(session_factory) as s:
        await SettingsRepository(s, clock).set(ctx.user_id, "app.heartbeat", {"clean": False})
    assert await HeartbeatStore(session_factory, clock, ctx.user_id).startup_check() is None
    async with session_scope(session_factory) as s:
        await SettingsRepository(s, clock).set(ctx.user_id, "app.heartbeat", "junk")
    assert await HeartbeatStore(session_factory, clock, ctx.user_id).startup_check() is None


async def test_scheduler_tick_writes_heartbeat(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    hb = HeartbeatStore(session_factory, clock, ctx.user_id)
    sch = Scheduler(session_factory, clock, JobRegistry(), on_tick=hb.beat)
    await sch.tick()
    clock.advance(timedelta(seconds=30))
    await sch.tick()
    clock.advance(timedelta(minutes=3))  # jarayon o'ldi
    info = await HeartbeatStore(session_factory, clock, ctx.user_id).startup_check()
    assert info is not None and info.downtime_seconds == 3 * 60


# --- maintenance ---


async def test_core_retention_tasks(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    now = clock.now_utc()
    async with session_scope(session_factory) as s:
        s.add(
            PendingAction(
                id="old",
                user_id=ctx.user_id,
                kind="k",
                payload={},
                expires_at=now - timedelta(hours=1),
            )
        )
        s.add(
            PendingAction(
                id="live",
                user_id=ctx.user_id,
                kind="k",
                payload={},
                expires_at=now + timedelta(hours=1),
            )
        )
        s.add(CacheEntry(key="a", value={}, expires_at=now - timedelta(seconds=1)))
        s.add(CacheEntry(key="b", value={}, expires_at=now + timedelta(hours=1)))
        for days, name in ((401, "old"), (10, "new")):
            s.add(
                LlmUsage(
                    user_id=ctx.user_id,
                    at=now - timedelta(days=days),
                    provider="p",
                    model=name,
                    task="t",
                    tier="cheap",
                    status="ok",
                )
            )
    sch = Scheduler(session_factory, clock, JobRegistry())
    tasks = core_tasks(session_factory, clock, sch.repo)
    assert await tasks["pending_actions"]() == 1
    assert await tasks["cache_entries"]() == 1
    assert await tasks["llm_usage"]() == 1
    assert await tasks["scheduled_jobs_one_shot"]() == 0
    async with session_scope(session_factory) as s:
        assert await PendingActionRepository(s, clock).purge_expired() == 0  # "live" qoldi


async def test_maintenance_runs_all_even_if_one_fails() -> None:
    m = Maintenance()
    ran: list[str] = []

    async def good() -> int:
        ran.append("good")
        return 2

    async def bad() -> int:
        raise RuntimeError("maxfiy")

    m.register("bad", bad)
    m.register("good", good)
    with pytest.raises(MaintenanceError) as ei:
        await m.run()
    assert ran == ["good"] and "bad" in str(ei.value) and "maxfiy" not in str(ei.value)
    assert m.names == ["bad", "good"]


async def test_maintenance_job_scheduled_and_executed(
    session_factory: Factory, clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    m = Maintenance()
    counts: list[int] = []

    async def purge() -> int:
        counts.append(1)
        return 0

    m.register("x", purge)
    register_maintenance_job(reg, m)
    sch = Scheduler(session_factory, clock, reg)
    await ensure_maintenance_job(sch.repo, clock, ctx)
    await ensure_maintenance_job(sch.repo, clock, ctx)
    job = await sch.repo.get(ctx.user_id, "maintenance.retention")
    assert job is not None and job.next_run_at == utc(
        2026, 11, 30, 22, 30
    )  # 03:30 Toshkent (1-dekabr)
    # restartdan keyin 2 kun kechikib ishga tushdi: coalesce -> bir marta
    clock.set(utc(2026, 12, 4, 0, 0))
    assert (await sch.tick()).ok == 1 and counts == [1]
    assert (await sch.tick()).started == 0


# --- wiring ---


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []
        self._id = 0

    async def send_message(self, chat_id: int, text: str, **kw: Any) -> Any:
        self.sent.append((chat_id, text))
        self._id += 1
        return SimpleNamespace(message_id=self._id)


async def test_start_scheduler_wiring_crash_alert_health_and_clean_stop(
    session_factory: Factory, clock: FixedClock, ctx: UserContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import Settings
    from app.llm.client import DisabledLLM
    from app.wiring import start_scheduler

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456789:" + "A" * 35)
    monkeypatch.setenv("OWNER_TELEGRAM_ID", "42")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///x.db")
    import base64

    monkeypatch.setenv("APP_ENCRYPTION_KEY", base64.urlsafe_b64encode(bytes(range(32))).decode())
    settings = Settings()
    # oldingi sessiya crash bo'lgan
    old = HeartbeatStore(session_factory, clock, ctx.user_id)
    await old.beat(clock.now_utc())
    clock.advance(timedelta(minutes=7))
    bot: Any = FakeBot()
    health = HealthService()
    rt = await start_scheduler(settings, session_factory, clock, ctx, bot, DisabledLLM(), health)
    try:
        assert bot.sent and "qayta ishga tushdi" in bot.sent[0][1] and bot.sent[0][0] == 42
        for _ in range(100):
            await asyncio.sleep(0.01)
            if rt.scheduler.last_tick_at is not None:
                break
        ok, checks = await health.run()
        assert ok and checks == {"scheduler": True}
        assert set(rt.scheduler.registry.kinds) == {
            "reports.morning",
            "reports.evening",
            "maintenance.retention",
            "finance.report.weekly",
            "finance.report.monthly",
        }
        assert {"llm_cache", "reminders", "pending_actions", "finance_deleted"} <= set(
            rt.maintenance.names
        )
        r = await rt.reminders.create(ctx, text="x", due_local=datetime(2026, 12, 5, 10, 0))
        assert r.id
    finally:
        await rt.stop()
    # toza to'xtatildi: keyingi startda crash xabari yo'q
    assert await HeartbeatStore(session_factory, clock, ctx.user_id).startup_check() is None
    assert rt.task.done()
