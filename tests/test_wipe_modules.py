from __future__ import annotations

from datetime import timedelta

from app.core.clock import FixedClock
from app.core.models import LlmUsage, PendingAction, Setting
from app.core.wipe import WipeRegistry, register_core_wipe
from app.llm.cache import LLMCacheStore
from app.modules.notes.service import NotesService
from app.modules.reminders.models import Reminder, ReminderFire
from app.modules.reminders.wipe import register_wipe as reminders_wipe
from app.modules.reports.settings import ReportSettings
from app.modules.reports.wipe import register_wipe as reports_wipe
from app.scheduler.maintenance import JOB_KIND as MAINT
from app.scheduler.repository import JobRepository
from app.scheduler.wipe import register_wipe as sched_wipe
from app.wiring import build_wipe_registry
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.sched_helpers import make_ctx, utc

Factory = async_sessionmaker[AsyncSession]


async def _count(f: Factory, model: type) -> int:
    async with f() as s:
        return int((await s.execute(select(func.count()).select_from(model))).scalar_one())


async def _seed(f: Factory, clock: FixedClock, uid: int) -> JobRepository:
    now = clock.now_utc()
    jobs = JobRepository(f)
    async with f.begin() as s:
        r = Reminder(
            user_id=uid, text="x", due_at=now, tz="UTC", offsets=[0], status="active",
            created_at=now, updated_at=now,
        )  # fmt: skip
        s.add(r)
        await s.flush()
        s.add(ReminderFire(reminder_id=r.id, offset_minutes=0, fire_at=now, status="pending",
                           attempts=0, is_snooze=False))  # fmt: skip
        s.add(PendingAction(id=f"p{uid}", user_id=uid, kind="k", payload={}, expires_at=now))
        s.add(
            LlmUsage(
                user_id=uid, at=now, provider="p", model="m", task="t", tier="a", input_tokens=1,
                output_tokens=1, cached_input_tokens=0, cost_usd_micros=5, cache_hit=False,
                latency_ms=1, status="ok",
            )
        )  # fmt: skip
    await jobs.ensure(user_id=uid, kind=MAINT, cron="03:30", next_run_at=now)
    await jobs.ensure(
        user_id=uid, kind="reminders.x", ref_id="1", interval_seconds=60, next_run_at=now
    )
    await jobs.ensure(user_id=uid, kind="misc.once", next_run_at=now)  # bir martalik
    return jobs


async def test_full_wipe_removes_each_module_keeps_system(
    session_factory: Factory, clock: FixedClock
) -> None:
    ctx = await make_ctx(session_factory, clock)
    jobs = await _seed(session_factory, clock, ctx.user_id)
    notes = NotesService(session_factory, clock)
    store = LLMCacheStore(session_factory, clock, timedelta(days=1))
    await store.put("k" * 64, task="t", prompt_version="v", model="m", response={"a": 1})
    rs = ReportSettings(session_factory, clock, jobs)
    await rs.set_time(ctx, "morning", "06:15")
    await rs.set_enabled(ctx, "evening", False)

    reg = build_wipe_registry(
        session_factory, notes=notes, llm_cache=store, report_settings=rs, jobs=jobs
    )
    # gmail=None (GMAIL_ENABLED=false) bo'lsa ham email_items wipe repository orqali ro'yxatda.
    assert reg.names == [
        "finance", "gmail", "llm_cache", "notes", "pending_actions", "reminders", "reports",
        "scheduled_jobs",
    ]  # fmt: skip
    rep = await reg.wipe(ctx.user_id)
    assert rep.ok
    assert rep.deleted["reminders"] == 1
    assert rep.deleted["pending_actions"] == 1
    assert rep.deleted["llm_cache"] == 1
    assert rep.deleted["scheduled_jobs"] == 2
    assert await _count(session_factory, Reminder) == 0
    assert await _count(session_factory, ReminderFire) == 0
    assert await _count(session_factory, PendingAction) == 0
    assert await _count(session_factory, LlmUsage) == 1  # byudjet hisobi qoladi
    assert await jobs.get(ctx.user_id, MAINT) is not None
    assert await jobs.get(ctx.user_id, "reminders.x", "1") is None
    assert await jobs.get(ctx.user_id, "misc.once") is None
    # hisobot: sozlama defaultga, joblar tirik
    assert await rs.get_time(ctx, "morning") == "08:00"
    assert await rs.is_enabled(ctx, "evening") is True
    m = await jobs.get(ctx.user_id, "reports.morning")
    assert m is not None and m.cron == "08:00" and m.enabled
    # idempotent
    rep2 = await reg.wipe(ctx.user_id)
    assert rep2.ok and rep2.deleted["reminders"] == 0 and rep2.deleted["scheduled_jobs"] == 0


async def test_wipe_is_user_scoped(session_factory: Factory, clock: FixedClock) -> None:
    a = await make_ctx(session_factory, clock, telegram_id=1)
    b = await make_ctx(session_factory, clock, telegram_id=2)
    await _seed(session_factory, clock, a.user_id)
    jobs = await _seed(session_factory, clock, b.user_id)
    reg = WipeRegistry()
    reminders_wipe(reg, session_factory)
    sched_wipe(reg, jobs)
    register_core_wipe(reg, session_factory, LLMCacheStore(session_factory, clock, timedelta(1)))
    await reg.wipe(a.user_id, only=["reminders", "scheduled_jobs", "pending_actions"])
    assert await _count(session_factory, Reminder) == 1
    assert await jobs.get(b.user_id, "reminders.x", "1") is not None


async def test_one_module_failure_does_not_stop_others(
    session_factory: Factory, clock: FixedClock
) -> None:
    ctx = await make_ctx(session_factory, clock)
    jobs = await _seed(session_factory, clock, ctx.user_id)

    class Boom:
        async def clear(self) -> int:
            raise RuntimeError("secret detail")

    reg = WipeRegistry()
    reminders_wipe(reg, session_factory)
    register_core_wipe(reg, session_factory, Boom())
    reports_wipe(reg, ReportSettings(session_factory, clock, jobs))
    rep = await reg.wipe(ctx.user_id)
    assert rep.failed == {"llm_cache": "RuntimeError"}
    assert rep.deleted["reminders"] == 1 and rep.deleted["pending_actions"] == 1
    assert not rep.ok


async def test_reports_reset_without_user_and_settings_scope(
    session_factory: Factory, clock: FixedClock
) -> None:
    jobs = JobRepository(session_factory)
    rs = ReportSettings(session_factory, clock, jobs)
    assert await rs.reset(999) == 0  # user yo'q
    ctx = await make_ctx(session_factory, clock)
    async with session_factory.begin() as s:
        s.add(
            Setting(user_id=ctx.user_id, key="app.heartbeat", value={}, updated_at=utc(2026, 1, 1))
        )
    await rs.set_time(ctx, "evening", "21:00")
    assert await rs.reset(ctx.user_id) == 1
    async with session_factory() as s:
        keys = set((await s.execute(select(Setting.key))).scalars())
    assert keys == {"app.heartbeat"}


async def test_reminders_wipe_clears_pending_and_parse_cache(
    session_factory: Factory, clock: FixedClock
) -> None:
    from app.bot.services.pending import PendingStore
    from app.modules.reminders.wipe import register_wipe as reg_rem

    ctx = await make_ctx(session_factory, clock)
    pend = PendingStore(session_factory, clock)
    await pend.create(ctx.user_id, "reminder.create", {"text": "SIRMATN"})
    keep = await pend.create(ctx.user_id, "other.kind", {"x": 1})
    store = LLMCacheStore(session_factory, clock, timedelta(days=1))
    await store.put("a" * 64, task="reminder_parse", prompt_version="v", model="m", response={})
    await store.put("b" * 64, task="other", prompt_version="v", model="m", response={})
    reg = WipeRegistry()
    reg_rem(reg, session_factory)
    assert (await reg.wipe(ctx.user_id)).ok
    assert await _count(session_factory, PendingAction) == 1
    assert await pend.claim(ctx.user_id, keep) is not None
    assert await store.get("a" * 64) is None
    assert await store.get("b" * 64) is not None


async def test_registry_audit_ok_and_failed(session_factory: Factory, clock: FixedClock) -> None:
    from app.core.models import AuditLog
    from sqlalchemy import select

    ctx = await make_ctx(session_factory, clock)
    reg = WipeRegistry()
    reg.configure_audit(session_factory, clock)

    async def good(_u: int) -> int:
        return 2

    async def bad(_u: int) -> int:
        raise RuntimeError("maxfiy matn")

    reg.register("good", good)
    reg.register("bad", bad)
    rep = await reg.wipe(ctx.user_id)
    assert rep.audited and rep.failed == {"bad": "RuntimeError"}
    async with session_factory() as s:
        rows = (await s.execute(select(AuditLog))).scalars().all()
    got = {(r.action, r.entity, r.entity_id) for r in rows}
    assert got == {("wipe", "good", "ok"), ("wipe", "bad", "failed")}
