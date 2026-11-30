"""Phase 2 review tuzatishlari: done-after-advance, tun soatlari, vaqt regexlari, missed alert."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.db import session_scope
from app.modules.reminders.fires import MAIN_GRACE, FireProcessor
from app.modules.reminders.parser import ReminderParser
from app.modules.reminders.planning import plan_fires
from app.modules.reminders.repository import ReminderRepository
from app.modules.reminders.rules import parse_rules
from app.modules.reminders.service import ReminderService
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.sched_helpers import FakeAlerts, FakeNotifier, make_ctx, utc

NOW = datetime(2026, 11, 30, 14, 0)  # naive mahalliy


@pytest.fixture
async def ctx(session_factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> UserContext:
    return await make_ctx(session_factory, clock)


@pytest.fixture
def svc(session_factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> ReminderService:
    return ReminderService(session_factory, clock, ReminderParser(None))


async def pending(
    factory: async_sessionmaker[AsyncSession], clock: FixedClock, rid: int
) -> list[tuple[datetime, bool]]:
    async with session_scope(factory) as s:
        rows = await ReminderRepository(s, clock).fires_of(rid)
        return sorted((f.fire_at, f.is_snooze) for f in rows if f.status == "pending")


# --- MAJOR 1 ---


async def _daily_fired(
    svc: ReminderService,
    ctx: UserContext,
    factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    n: FakeNotifier,
) -> int:
    r = await svc.create(
        ctx, text="vit", due_local=datetime(2026, 12, 1, 9, 0), recurrence="daily", offsets=[0]
    )
    clock.set(utc(2026, 12, 1, 4, 0))
    await FireProcessor(factory, clock, n).process_due()
    assert (await svc.get(ctx, r.id)).due_at == utc(2026, 12, 2, 4, 0)  # seriya o'tdi
    return r.id


async def test_done_after_fire_keeps_next_occurrence(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    rid = await _daily_fired(svc, ctx, session_factory, clock, n)
    res = await svc.done(ctx, rid, occurrence_due=n.reminders[0].due_at)
    assert res.next_due_at == utc(2026, 12, 2, 4, 0)
    assert (await svc.get(ctx, rid)).due_at == utc(2026, 12, 2, 4, 0)
    assert await pending(session_factory, clock, rid) == [(utc(2026, 12, 2, 4, 0), False)]


async def test_done_before_fire_skips_current_occurrence(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    r = await svc.create(
        ctx, text="vit", due_local=datetime(2026, 12, 1, 9, 0), recurrence="daily", offsets=[0]
    )
    res = await svc.done(ctx, r.id, occurrence_due=r.due_at)
    assert res.next_due_at == utc(2026, 12, 2, 4, 0)
    assert await pending(session_factory, clock, r.id) == [(utc(2026, 12, 2, 4, 0), False)]


async def test_done_after_snooze_cancels_snooze_only(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    n = FakeNotifier()
    rid = await _daily_fired(svc, ctx, session_factory, clock, n)
    await svc.snooze(ctx, rid, minutes=10)
    assert len(await pending(session_factory, clock, rid)) == 2
    res = await svc.done(ctx, rid, occurrence_due=n.reminders[0].due_at)
    assert res.next_due_at == utc(2026, 12, 2, 4, 0)
    assert await pending(session_factory, clock, rid) == [(utc(2026, 12, 2, 4, 0), False)]


async def test_done_one_off_with_occurrence(
    svc: ReminderService, ctx: UserContext, clock: FixedClock
) -> None:
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 12, 3, 10, 0))
    res = await svc.done(ctx, r.id, occurrence_due=r.due_at - timedelta(days=5))
    assert res.reminder.status == "done" and res.next_due_at is None


def test_callback_data_fits_64_bytes() -> None:
    from app.bot.keyboards.reminders import ReminderAction, ReminderCb

    packed = ReminderCb(
        action=ReminderAction.SNOOZE_TOMORROW, reminder_id=10**9, due=2_000_000_000
    ).pack()
    assert len(packed.encode()) <= 64
    assert ReminderCb.unpack(packed).due == 2_000_000_000


# --- MAJOR 2 ---


@pytest.mark.parametrize(
    ("text", "due", "conf_lt"),
    [
        ("kechasi 2da dori", datetime(2026, 12, 1, 2, 0), None),
        ("в 1 ночи позвонить", datetime(2026, 12, 1, 1, 0), None),
        ("at 3 night call", datetime(2026, 12, 1, 3, 0), None),
        ("kechasi 10da uxlash", datetime(2026, 11, 30, 22, 0), None),
        ("в 11 ночи сон", datetime(2026, 11, 30, 23, 0), None),
        ("night 7:00 run", datetime(2026, 11, 30, 19, 0), None),
        ("в 12 ночи сон", datetime(2026, 12, 1, 0, 0), None),
        ("ertaga kechasi 2da dori", datetime(2026, 12, 2, 2, 0), 0.8),
        ("завтра в 1 ночи звонок", datetime(2026, 12, 2, 1, 0), 0.8),
    ],
)
def test_night_tokens(text: str, due: datetime, conf_lt: float | None) -> None:
    res = parse_rules(text, NOW)
    assert res is not None and res.due_local == due
    if conf_lt is None:
        assert res.confidence >= 0.8
    else:
        assert res.confidence < conf_lt


# --- MINOR ---


@pytest.mark.parametrize("text", ["narxi 3.50 olish", "ertaga 3.50 so'm to'lash"])
def test_dot_price_is_not_time(text: str) -> None:
    res = parse_rules(text, NOW)
    assert res is None or res.due_local.time() != datetime(2026, 1, 1, 3, 50).time()


def test_dot_date_not_time() -> None:
    res = parse_rules("15.12 bank", NOW)
    assert res is not None and res.due_local.date() == datetime(2026, 12, 15).date()
    assert res.confidence < 0.8  # vaqt yo'q


def test_soat_dot_time_still_works() -> None:
    res = parse_rules("ertaga soat 14.30 uchrashuv", NOW)
    assert res is not None and res.due_local == datetime(2026, 12, 1, 14, 30)


def test_ga_is_not_time() -> None:
    res = parse_rules("ertaga 5 ga yaqin kitob olish", NOW)
    assert res is None or res.due_local.hour == 9  # standart soat, "5 ga" vaqt emas


def test_plan_fires_no_past_zero_fire() -> None:
    tz = ZoneInfo("Asia/Tashkent")
    now = utc(2026, 12, 1, 5, 0)
    assert plan_fires(utc(2026, 12, 1, 4, 0), [-60, 0], tz, now) == []
    assert plan_fires(utc(2026, 12, 1, 6, 0), [-120, -60], tz, now) == [(0, utc(2026, 12, 1, 6, 0))]


async def test_missed_zero_offset_alert_is_single_and_textless(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    for t in ("a", "b"):
        await svc.create(ctx, text=f"maxfiy {t}", due_local=datetime(2026, 11, 30, 16, 0))
    clock.set(utc(2026, 11, 30, 11, 0) + MAIN_GRACE + timedelta(minutes=1))
    alerts = FakeAlerts()
    n = FakeNotifier()
    await FireProcessor(session_factory, clock, n, alerts).process_due()
    assert n.reminders == []
    missed = [m for k, m in alerts.sent if k == "reminders.missed"]
    assert len(missed) == 1 and "2" in missed[0] and "maxfiy" not in missed[0]
