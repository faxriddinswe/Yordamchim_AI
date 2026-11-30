from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.db import session_scope
from app.modules.reminders.fires import (
    LEASE,
    MAIN_GRACE,
    MAX_ATTEMPTS,
    PRE_OFFSET_GRACE,
    FireProcessor,
)
from app.modules.reminders.jobs import purge_old_reminders
from app.modules.reminders.parser import ReminderParser
from app.modules.reminders.repository import ReminderRepository
from app.modules.reminders.service import ReminderService
from app.modules.reminders.texts import format_fire, format_reminder_line
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.sched_helpers import FakeAlerts, FakeNotifier, make_ctx, utc


@pytest.fixture
async def ctx(session_factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> UserContext:
    return await make_ctx(session_factory, clock)


@pytest.fixture
def svc(session_factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> ReminderService:
    return ReminderService(session_factory, clock, ReminderParser(None))


def proc(
    factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    notifier: FakeNotifier,
    alerts: FakeAlerts | None = None,
) -> FireProcessor:
    return FireProcessor(factory, clock, notifier, alerts)


async def fire_rows(
    factory: async_sessionmaker[AsyncSession], clock: FixedClock, rid: int
) -> list[tuple[int, str, int]]:
    async with session_scope(factory) as s:
        rows = await ReminderRepository(s, clock).fires_of(rid)
        return [(f.offset_minutes, f.status, f.attempts) for f in rows]


# clock = 2026-11-30 09:00 UTC (14:00 Toshkent)


async def test_fires_sent_in_order_and_one_off_becomes_fired(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    p = proc(session_factory, clock, n)
    r = await svc.create(ctx, text="Dars", due_local=datetime(2026, 12, 2, 10, 0))  # 05:00 UTC
    assert await p.process_due() == 0  # hali erta
    clock.set(utc(2026, 12, 1, 5, 0))  # -1 kun
    assert await p.process_due() == 1
    clock.set(utc(2026, 12, 2, 4, 0))  # -1 soat
    assert await p.process_due() == 1
    assert (await svc.get(ctx, r.id)).status == "active"
    clock.set(utc(2026, 12, 2, 5, 0))
    assert await p.process_due() == 1
    assert [m.offset_minutes for m in n.reminders] == [-1440, -60, 0]
    assert all(m.telegram_user_id == 42 and not m.late for m in n.reminders)
    assert (await svc.get(ctx, r.id)).status == "fired"
    assert await p.process_due() == 0  # dublikat yo'q
    assert [x[1] for x in await fire_rows(session_factory, clock, r.id)] == ["sent"] * 3
    assert [x.id for x in await svc.unfinished(ctx)] == [r.id]
    await svc.done(ctx, r.id)
    assert await svc.unfinished(ctx) == []


async def test_no_duplicate_with_two_concurrent_processors(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    await svc.create(ctx, text="x", due_local=datetime(2026, 11, 30, 14, 30))
    clock.set(utc(2026, 11, 30, 9, 30))
    ps = [proc(session_factory, clock, n) for _ in range(4)]
    await asyncio.gather(*(p.process_due() for p in ps))
    assert len(n.reminders) == 1


async def test_restart_mid_send_lease_then_resend_once(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    """Claim bo'ldi, jarayon yuborishdan oldin o'ldi: lease ichida qayta olinmaydi,
    lease tugagach yangi jarayon bir marta yuboradi (at-least-once, dublikat emas)."""
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 11, 30, 14, 30))
    clock.set(utc(2026, 11, 30, 9, 30))
    async with session_scope(session_factory) as s:
        repo = ReminderRepository(s, clock)
        ids = await repo.due_fire_ids(clock.now_utc(), 10)
        claimed = await repo.claim_fire(ids[0], clock.now_utc(), clock.now_utc() + LEASE)
    assert claimed is not None  # "o'lgan" jarayon shu yerda to'xtadi
    n = FakeNotifier()
    p = proc(session_factory, clock, n)
    clock.advance(timedelta(seconds=60))
    assert await p.process_due() == 0 and n.reminders == []
    clock.advance(timedelta(seconds=61))
    assert await p.process_due() == 1
    assert len(n.reminders) == 1
    # zombie nihoyat 'sent' yozmoqchi: CAS rad etadi
    async with session_scope(session_factory) as s:
        assert await ReminderRepository(s, clock).finish_fire(claimed, status="sent") is False
    assert await p.process_due() == 0
    assert (await svc.get(ctx, r.id)).status == "fired"


async def test_missed_while_down_main_late_pre_skipped(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    """Bot 3 soat o'chiq edi: -1 soat fire skipped, vaqtida fire 'kechikib' yuboriladi."""
    n = FakeNotifier()
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 11, 30, 16, 0))  # 11:00 UTC
    # -1 soat = 10:00 UTC, vaqtida = 11:00 UTC
    clock.set(utc(2026, 11, 30, 14, 0))
    await proc(session_factory, clock, n).process_due()
    assert [(m.offset_minutes, m.late) for m in n.reminders] == [(0, True)]
    rows = await fire_rows(session_factory, clock, r.id)
    assert sorted((o, st) for o, st, _ in rows) == [(-60, "skipped"), (0, "sent")]
    assert "kechikib" in format_fire(n.reminders[0])


async def test_main_fire_older_than_24h_is_skipped(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 11, 30, 16, 0))
    clock.set(utc(2026, 11, 30, 11, 0) + MAIN_GRACE + timedelta(minutes=1))
    await proc(session_factory, clock, n).process_due()
    assert n.reminders == []
    assert {x[1] for x in await fire_rows(session_factory, clock, r.id)} == {"skipped"}
    assert (await svc.get(ctx, r.id)).status == "fired"  # done/delete qilsa bo'ladi


async def test_pre_offset_slightly_late_still_skipped_after_grace(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    await svc.create(
        ctx, text="x", due_local=datetime(2026, 12, 2, 10, 0), offsets=[-60, 0]
    )  # -60 = 04:00 UTC, due 05:00 UTC
    clock.set(utc(2026, 12, 2, 4, 0) + PRE_OFFSET_GRACE - timedelta(minutes=1))
    await proc(session_factory, clock, n).process_due()
    assert [m.offset_minutes for m in n.reminders] == [-60]  # grace ichida, yuboriladi


async def test_send_failure_retries_with_backoff_then_fails_and_alerts(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier(fail_next=99)
    alerts = FakeAlerts()
    p = proc(session_factory, clock, n, alerts)
    r = await svc.create(ctx, text="maxfiy matn", due_local=datetime(2026, 11, 30, 14, 30))
    clock.set(utc(2026, 11, 30, 9, 30))
    await p.process_due()
    assert (await fire_rows(session_factory, clock, r.id))[0][1:] == ("pending", 1)
    assert await p.process_due() == 0  # backoff (30s) ichida
    clock.advance(timedelta(seconds=31))
    await p.process_due()
    clock.advance(timedelta(seconds=61))
    await p.process_due()
    rows = await fire_rows(session_factory, clock, r.id)
    assert rows[0] == (0, "failed", MAX_ATTEMPTS)
    assert len(alerts.sent) == 1 and "maxfiy" not in alerts.sent[0][1]
    assert (await svc.get(ctx, r.id)).status == "fired"


async def test_send_failure_then_recovery_sends_once(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier(fail_next=1)
    p = proc(session_factory, clock, n)
    await svc.create(ctx, text="x", due_local=datetime(2026, 11, 30, 14, 30))
    clock.set(utc(2026, 11, 30, 9, 30))
    await p.process_due()
    clock.advance(timedelta(seconds=31))
    await p.process_due()
    await p.process_due()
    assert len(n.reminders) == 1


async def test_recurring_advances_coalesces_after_downtime(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    p = proc(session_factory, clock, n)
    r = await svc.create(
        ctx,
        text="vitamin",
        due_local=datetime(2026, 12, 1, 9, 0),
        recurrence="daily",
        offsets=[0],
    )  # 04:00 UTC har kuni
    clock.set(utc(2026, 12, 1, 4, 0))
    await p.process_due()
    v = await svc.get(ctx, r.id)
    assert len(n.reminders) == 1 and n.reminders[0].recurring
    assert v.status == "active" and v.due_at == utc(2026, 12, 2, 4, 0)
    # 5 kun o'chiq: faqat bitta kechikkan (24h dan oshmaganini) yoki skip; keyingisi kelajakda
    clock.set(utc(2026, 12, 7, 12, 0))
    await p.process_due()
    v = await svc.get(ctx, r.id)
    assert v.due_at == utc(2026, 12, 8, 4, 0)  # o'tib ketgan 5 ta emas, keyingi
    assert len(n.reminders) == 1  # 12-2 fire >24h: skipped
    clock.set(utc(2026, 12, 8, 4, 0))
    await p.process_due()
    assert len(n.reminders) == 2
    assert (await svc.get(ctx, r.id)).due_at == utc(2026, 12, 9, 4, 0)


async def test_recurring_snooze_fire_does_not_advance_series(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    p = proc(session_factory, clock, n)
    r = await svc.create(
        ctx, text="v", due_local=datetime(2026, 12, 1, 9, 0), recurrence="daily", offsets=[0]
    )
    clock.set(utc(2026, 12, 1, 4, 0))
    await p.process_due()
    await svc.snooze(ctx, r.id, minutes=10)
    clock.advance(timedelta(minutes=10))
    await p.process_due()
    assert [m.is_snooze for m in n.reminders] == [False, True]
    assert (await svc.get(ctx, r.id)).due_at == utc(2026, 12, 2, 4, 0)  # bir marta suriladi


async def test_one_off_snooze_after_fired_resends_then_fired_again(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    p = proc(session_factory, clock, n)
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 11, 30, 14, 30), offsets=[0])
    clock.set(utc(2026, 11, 30, 9, 30))
    await p.process_due()
    assert (await svc.get(ctx, r.id)).status == "fired"
    await svc.snooze(ctx, r.id, minutes=15)
    assert (await svc.get(ctx, r.id)).status == "active"
    clock.advance(timedelta(minutes=15))
    await p.process_due()
    assert len(n.reminders) == 2 and n.reminders[1].is_snooze
    assert (await svc.get(ctx, r.id)).status == "fired"


async def test_done_or_delete_midflight_ignored(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 11, 30, 14, 30), offsets=[0])
    await svc.done(ctx, r.id)
    clock.set(utc(2026, 11, 30, 9, 30))
    assert await proc(session_factory, clock, n).process_due() == 0
    assert n.reminders == []


async def test_dst_berlin_recurring_fires_at_wall_clock(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    """Berlin: har kuni 09:00 mahalliy, DST o'tishidan keyin ham 09:00 (UTC soati o'zgaradi)."""
    clock.set(utc(2027, 3, 26, 6, 0))
    ctx = await make_ctx(session_factory, clock, tz="Europe/Berlin")
    svc = ReminderService(session_factory, clock, ReminderParser(None))
    n = FakeNotifier()
    p = proc(session_factory, clock, n)
    r = await svc.create(
        ctx, text="x", due_local=datetime(2027, 3, 26, 9, 0), recurrence="daily", offsets=[0]
    )
    assert r.due_at == utc(2027, 3, 26, 8, 0)
    for day, hour_utc in [(26, 8), (27, 8), (28, 7), (29, 7)]:
        clock.set(utc(2027, 3, day, hour_utc, 0))
        await p.process_due()
    assert [m.due_at.astimezone(ZoneInfo("Europe/Berlin")).hour for m in n.reminders] == [9] * 4
    assert len(n.reminders) == 4


async def test_purge_old_reminders(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    keep = await svc.create(ctx, text="k", due_local=datetime(2026, 12, 5, 10, 0))
    old = await svc.create(ctx, text="o", due_local=datetime(2026, 12, 6, 10, 0))
    await svc.done(ctx, old.id)
    assert await purge_old_reminders(session_factory, clock) == 0  # hali yangi
    clock.advance(timedelta(days=91))
    assert await purge_old_reminders(session_factory, clock) >= 1
    assert (await svc.get(ctx, keep.id)).id == keep.id  # active tegilmaydi


def test_texts() -> None:
    tz = ZoneInfo("Asia/Tashkent")
    assert format_reminder_line("Dars", utc(2026, 12, 2, 5, 0), tz, "FREQ=DAILY") == (
        "2-dekabr 10:00 (har kuni) - Dars"
    )
