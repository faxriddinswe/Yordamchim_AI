from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.db import session_scope
from app.llm.errors import LLMDisabled
from app.modules.reminders.errors import InvalidReminder, ReminderNotFound, ReminderParseFailed
from app.modules.reminders.parser import ReminderParser
from app.modules.reminders.repository import ReminderRepository
from app.modules.reminders.service import ReminderService
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.sched_helpers import FakeLLM, make_ctx, utc


@pytest.fixture
async def ctx(session_factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> UserContext:
    return await make_ctx(session_factory, clock)


@pytest.fixture
def svc(session_factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> ReminderService:
    return ReminderService(session_factory, clock, ReminderParser(None))


async def fires(
    factory: async_sessionmaker[AsyncSession], clock: FixedClock, rid: int
) -> list[tuple[int, str, bool]]:
    async with session_scope(factory) as s:
        rows = await ReminderRepository(s, clock).fires_of(rid)
        return [(f.offset_minutes, f.status, f.is_snooze) for f in rows]


# clock: 2026-11-30 09:00 UTC = 14:00 Toshkent


async def test_create_default_offsets_and_past_offsets_skipped(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    far = await svc.create(ctx, text="Dars", due_local=datetime(2026, 12, 3, 10, 0))
    assert far.offsets == (-1440, -60, 0) and far.status == "active"
    assert [f[0] for f in await fires(session_factory, clock, far.id)] == [-1440, -60, 0]
    soon = await svc.create(ctx, text="Choy", due_local=datetime(2026, 11, 30, 14, 30))
    assert [f[0] for f in await fires(session_factory, clock, soon.id)] == [0]
    assert soon.due_at == utc(2026, 11, 30, 9, 30)  # Toshkent 14:30 = 09:30 UTC


async def test_create_custom_offsets(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    r = await svc.create(
        ctx, text="x", due_local=datetime(2026, 12, 3, 10, 0), offsets=[-15, 0, -15]
    )
    assert r.offsets == (-15, 0)
    assert [f[0] for f in await fires(session_factory, clock, r.id)] == [-15, 0]


@pytest.mark.parametrize(
    ("kw"),
    [
        {"text": "  ", "due_local": datetime(2026, 12, 3, 10, 0)},
        {"text": "x", "due_local": datetime(2026, 11, 30, 14, 0)},  # hozir = o'tmish
        {"text": "x", "due_local": datetime(2026, 11, 29, 10, 0)},
        {"text": "x", "due_local": datetime(2026, 12, 3, 10, 0), "offsets": [5]},
    ],
)
async def test_create_validation(
    svc: ReminderService, ctx: UserContext, kw: dict[str, Any]
) -> None:
    with pytest.raises(InvalidReminder):
        await svc.create(ctx, **kw)


async def test_create_rejects_aware_datetime(svc: ReminderService, ctx: UserContext) -> None:
    with pytest.raises(InvalidReminder):
        await svc.create(ctx, text="x", due_local=utc(2026, 12, 3, 10, 0))


async def test_idempotency_key_dedup_and_race(svc: ReminderService, ctx: UserContext) -> None:
    kw: dict[str, Any] = {
        "text": "x",
        "due_local": datetime(2026, 12, 3, 10, 0),
        "idempotency_key": "tg:1",
    }
    a = await svc.create(ctx, **kw)
    b = await svc.create(ctx, **kw)
    assert a.id == b.id
    # parallel poyga: hammasi bitta id
    kw2 = {**kw, "idempotency_key": "tg:2"}
    res = await asyncio.gather(*(svc.create(ctx, **kw2) for _ in range(4)))
    assert len({r.id for r in res}) == 1
    assert len(await svc.list_active(ctx)) == 2


async def test_create_from_text_rules_no_llm_call_and_confirm_flow(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    llm = FakeLLM(error=LLMDisabled("off"))
    svc = ReminderService(session_factory, clock, ReminderParser(llm))
    out = await svc.create_from_text(ctx, "ertaga 10da dori ichish", idempotency_key="m1")
    assert out.reminder is not None and out.reminder.text == "dori ichish"
    assert out.reminder.due_local == datetime(2026, 12, 1, 10, 0, tzinfo=ZoneInfo("Asia/Tashkent"))
    assert llm.calls == []
    # past ishonch: yaratilmaydi, tasdiq kerak
    out2 = await svc.create_from_text(ctx, "ertaga dori ichish")
    assert out2.reminder is None and out2.parsed.needs_confirmation
    assert len(await svc.list_active(ctx)) == 1
    # tasdiqdan keyin
    assert out2.parsed.due_local is not None
    r = await svc.create(ctx, text=out2.parsed.text, due_local=out2.parsed.due_local)
    assert r.due_local.hour == 9


async def test_create_from_text_unparseable(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    svc = ReminderService(session_factory, clock, ReminderParser(None))
    with pytest.raises(ReminderParseFailed):
        await svc.create_from_text(ctx, "nimadir qilish")


async def test_list_get_and_ownership(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    a = await svc.create(ctx, text="b", due_local=datetime(2026, 12, 5, 10, 0))
    b = await svc.create(ctx, text="a", due_local=datetime(2026, 12, 3, 10, 0))
    assert [r.id for r in await svc.list_active(ctx)] == [b.id, a.id]  # vaqt bo'yicha
    other = await make_ctx(session_factory, clock, telegram_id=99)
    with pytest.raises(ReminderNotFound):
        await svc.get(other, a.id)
    assert await svc.delete(other, a.id) is False
    assert (await svc.get(ctx, a.id)).text == "b"


async def test_delete_cascades_fires(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 12, 5, 10, 0))
    assert await svc.delete(ctx, r.id) is True
    assert await svc.delete(ctx, r.id) is False
    assert await fires(session_factory, clock, r.id) == []
    assert await svc.list_active(ctx) == []


async def test_done_one_off(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 12, 5, 10, 0))
    res = await svc.done(ctx, r.id)
    assert res.reminder.status == "done" and res.next_due_at is None
    assert {f[1] for f in await fires(session_factory, clock, r.id)} == {"skipped"}
    assert (await svc.done(ctx, r.id)).reminder.status == "done"  # idempotent
    assert await svc.list_active(ctx) == []
    with pytest.raises(InvalidReminder):
        await svc.snooze(ctx, r.id, minutes=10)
    with pytest.raises(ReminderNotFound):
        await svc.done(ctx, 9999)


async def test_done_recurring_advances_series(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    r = await svc.create(
        ctx, text="vitamin", due_local=datetime(2026, 12, 1, 9, 0), recurrence="daily"
    )
    res = await svc.done(ctx, r.id)
    assert res.reminder.status == "active"
    assert res.next_due_at == utc(2026, 12, 2, 4, 0)
    after = await svc.get(ctx, r.id)
    assert after.due_at == utc(2026, 12, 2, 4, 0) and after.rrule == "FREQ=DAILY"
    pend = [f for f in await fires(session_factory, clock, r.id) if f[1] == "pending"]
    assert [f[0] for f in pend] == [-1440, -60, 0]


async def test_snooze_minutes_one_off(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 12, 3, 10, 0))
    at = await svc.snooze(ctx, r.id, minutes=10)
    assert at == utc(2026, 11, 30, 9, 10)
    v = await svc.get(ctx, r.id)
    assert v.due_at == at and v.status == "active"
    f = await fires(session_factory, clock, r.id)
    assert [x for x in f if x[1] == "pending"] == [(0, "pending", True)]
    assert {x[1] for x in f if x[0] != 0 or x[2] is False} <= {"skipped", "pending"}
    # ikkinchi marta o'sha vaqtga (qayta tiriltirish, UNIQUE buzilmaydi)
    again = await svc.snooze(ctx, r.id, minutes=10)
    assert again == at


async def test_snooze_presets_and_validation(svc: ReminderService, ctx: UserContext) -> None:
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 12, 3, 10, 0))
    assert await svc.snooze_preset(ctx, r.id, "1h") == utc(2026, 11, 30, 10, 0)
    # ertaga 09:00 Toshkent = 04:00 UTC
    assert await svc.snooze_preset(ctx, r.id, "tomorrow") == utc(2026, 12, 1, 4, 0)
    for kw in (
        {},
        {"minutes": 5, "until_local": datetime(2026, 12, 9)},
        {"minutes": 0},
        {"minutes": 8 * 24 * 60},
        {"until_local": datetime(2026, 11, 29, 10)},
        {"until_local": utc(2026, 12, 9, 1)},
    ):
        with pytest.raises(InvalidReminder):
            await svc.snooze(ctx, r.id, **kw)


async def test_snooze_recurring_keeps_series(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    r = await svc.create(
        ctx, text="vitamin", due_local=datetime(2026, 12, 1, 9, 0), recurrence="daily"
    )
    await svc.snooze(ctx, r.id, minutes=30)
    v = await svc.get(ctx, r.id)
    assert v.due_at == utc(2026, 12, 1, 4, 0)  # seriya o'zgarmadi
    f = await fires(session_factory, clock, r.id)
    assert (0, "pending", True) in f
    assert sum(1 for x in f if x[1] == "pending" and not x[2]) == 2  # asl fire'lar (-1 kun o'tgan)


async def test_set_offsets_replans(
    svc: ReminderService,
    ctx: UserContext,
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    r = await svc.create(ctx, text="x", due_local=datetime(2026, 12, 3, 10, 0))
    v = await svc.set_offsets(ctx, r.id, [-30, 0])
    assert v.offsets == (-30, 0)
    pend = [x[0] for x in await fires(session_factory, clock, r.id) if x[1] == "pending"]
    assert sorted(pend) == [-30, 0]
    # asl offsetlarga qaytarish: skipped qatorlar tiriladi
    await svc.set_offsets(ctx, r.id, [-1440, -60, 0])
    pend = [x[0] for x in await fires(session_factory, clock, r.id) if x[1] == "pending"]
    assert sorted(pend) == [-1440, -60, 0]
    await svc.done(ctx, r.id)
    with pytest.raises(InvalidReminder):
        await svc.set_offsets(ctx, r.id, [0])


async def test_due_on_today_and_unfinished(svc: ReminderService, ctx: UserContext) -> None:
    await svc.create(ctx, text="bugun", due_local=datetime(2026, 11, 30, 18, 0))
    await svc.create(ctx, text="ertaga", due_local=datetime(2026, 12, 1, 8, 0))
    assert [r.text for r in await svc.due_today(ctx)] == ["bugun"]
    tomorrow = await svc.due_on(ctx, datetime(2026, 12, 1).date())
    assert [r.text for r in tomorrow] == ["ertaga"]
    assert await svc.unfinished(ctx) == []
    start = utc(2026, 11, 30, 0, 0)
    assert len(await svc.due_between(ctx, start, start + timedelta(days=3))) == 2
