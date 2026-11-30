from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.errors import ValidationFailed
from app.scheduler.loop import Scheduler
from app.scheduler.registry import JobContext, JobRegistry
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.sched_helpers import FakeAlerts, make_ctx

KIND = "test.job"


@pytest.fixture
async def ctx(session_factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> UserContext:
    return await make_ctx(session_factory, clock)


def make_scheduler(
    factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    registry: JobRegistry,
    alerts: FakeAlerts | None = None,
) -> Scheduler:
    return Scheduler(factory, clock, registry, tick_seconds=1, alerts=alerts)


class Counter:
    def __init__(self) -> None:
        self.calls: list[JobContext] = []
        self.fail = 0

    async def __call__(self, job: JobContext) -> None:
        self.calls.append(job)
        if self.fail > 0:
            self.fail -= 1
            raise RuntimeError("boom")


async def test_interval_job_runs_and_reschedules(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    h = Counter()
    reg.register(KIND, h)
    sch = make_scheduler(session_factory, clock, reg)
    await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=600
    )
    res = await sch.tick()
    assert (res.started, res.ok) == (1, 1)
    assert len(h.calls) == 1 and h.calls[0].attempt == 1
    # xuddi shu vaqtda ikkinchi tick: hali muddati kelmagan
    assert (await sch.tick()).started == 0
    clock.advance(timedelta(seconds=600))
    assert (await sch.tick()).started == 1
    job = await sch.repo.get(ctx.user_id, KIND)
    assert job is not None and job.last_status == "ok" and job.locked_until is None


async def test_ensure_is_idempotent_and_keeps_schedule(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    sch = make_scheduler(session_factory, clock, JobRegistry())
    a = await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=60
    )
    later = clock.now_utc() + timedelta(days=5)
    b = await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=later, interval_seconds=60
    )
    assert a == b
    job = await sch.repo.get(ctx.user_id, KIND)
    assert job is not None and job.next_run_at == clock.now_utc()


async def test_unregistered_kind_not_claimed(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    sch = make_scheduler(session_factory, clock, JobRegistry())
    await sch.repo.ensure(
        user_id=ctx.user_id, kind="future.kind", next_run_at=clock.now_utc(), interval_seconds=60
    )
    assert (await sch.tick()).started == 0
    job = await sch.repo.get(ctx.user_id, "future.kind")
    assert job is not None and job.locked_until is None


async def test_duplicate_execution_prevented_two_schedulers(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    """Ikki scheduler bir vaqtda tick: job faqat bir marta bajariladi (atomik claim)."""
    h = Counter()

    async def slow(job: JobContext) -> None:
        await asyncio.sleep(0.05)
        await h(job)

    reg1, reg2 = JobRegistry(), JobRegistry()
    reg1.register(KIND, slow)
    reg2.register(KIND, slow)
    s1 = make_scheduler(session_factory, clock, reg1)
    s2 = make_scheduler(session_factory, clock, reg2)
    await s1.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=3600
    )
    r1, r2 = await asyncio.gather(s1.tick(), s2.tick())
    assert len(h.calls) == 1
    assert r1.started + r2.started == 1


async def test_claim_is_atomic(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    sch = make_scheduler(session_factory, clock, JobRegistry())
    jid = await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=60
    )
    now = clock.now_utc()
    lease = now + timedelta(seconds=120)
    claims = await asyncio.gather(*(sch.repo.claim(jid, now, lease) for _ in range(5)))
    assert sum(c is not None for c in claims) == 1


async def test_restart_mid_job_lease_expiry_reruns_and_zombie_ignored(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    """Job claim qilindi, jarayon o'ldi (finish chaqirilmadi). Lease tugagach yangi scheduler
    uni qayta oladi; eski ("zombie") jarayonning kech natijasi yangisini buzmaydi."""
    reg = JobRegistry()
    h = Counter()
    reg.register(KIND, h, lease_seconds=120)
    sch = make_scheduler(session_factory, clock, reg)
    jid = await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=3600
    )
    now = clock.now_utc()
    zombie = await sch.repo.claim(jid, now, now + timedelta(seconds=120))
    assert zombie is not None
    # lease ichida: boshqa scheduler olmaydi
    clock.advance(timedelta(seconds=60))
    assert (await sch.tick()).started == 0
    # lease tugadi ("restart"): yangi scheduler qayta oladi va bajaradi
    clock.advance(timedelta(seconds=61))
    assert (await make_scheduler(session_factory, clock, reg).tick()).ok == 1
    assert len(h.calls) == 1
    # zombie nihoyat tugatadi: CAS rad etadi
    ok = await sch.repo.finish(
        zombie,
        status="error",
        error_code="x",
        next_run_at=clock.now_utc(),
        attempts=0,
        enabled=False,
        ran_at=None,
    )
    assert ok is False
    job = await sch.repo.get(ctx.user_id, KIND)
    assert job is not None and job.last_status == "ok" and job.enabled


async def test_misfire_skip_beyond_grace_and_run_within(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    h = Counter()
    reg.register(KIND, h)
    sch = make_scheduler(session_factory, clock, reg)
    t0 = clock.now_utc()
    # 08:00 Toshkent = 03:00 UTC; hisobot kabi: grace 3 soat
    await sch.repo.ensure(
        user_id=ctx.user_id,
        kind=KIND,
        next_run_at=t0 - timedelta(hours=2),
        cron="14:00",
        misfire_grace_seconds=3 * 3600,
    )
    assert (await sch.tick()).ok == 1  # 2 soat kechikdi: grace ichida
    assert h.calls[0].late_seconds == pytest.approx(7200)

    await sch.repo.reschedule(
        ctx.user_id, KIND, "", cron="14:00", next_run_at=t0 - timedelta(hours=4)
    )
    res = await sch.tick()
    assert (res.skipped, res.ok) == (1, 0)  # 4 soat: SKIP
    assert len(h.calls) == 1
    job = await sch.repo.get(ctx.user_id, KIND)
    assert job is not None and job.last_status == "misfire_skipped"
    assert job.next_run_at > clock.now_utc()


async def test_misfire_coalesce_runs_once(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    h = Counter()
    reg.register(KIND, h)
    sch = make_scheduler(session_factory, clock, reg)
    await sch.repo.ensure(
        user_id=ctx.user_id,
        kind=KIND,
        next_run_at=clock.now_utc() - timedelta(days=2),
        interval_seconds=600,
    )
    assert (await sch.tick()).ok == 1
    assert (await sch.tick()).started == 0  # o'tib ketgan 288 davr to'planmaydi
    assert len(h.calls) == 1


async def test_failure_retries_with_backoff_then_alerts(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    alerts = FakeAlerts()
    reg = JobRegistry()
    h = Counter()
    h.fail = 99
    reg.register(KIND, h, max_attempts=3)
    sch = make_scheduler(session_factory, clock, reg, alerts)
    await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=3600
    )
    assert (await sch.tick()).failed == 1
    job = await sch.repo.get(ctx.user_id, KIND)
    assert job is not None and job.last_status == "retry" and job.attempts == 1
    assert job.next_run_at == clock.now_utc() + timedelta(seconds=60)
    assert alerts.sent == []
    clock.advance(timedelta(seconds=60))
    await sch.tick()
    clock.advance(timedelta(seconds=120))
    await sch.tick()
    job = await sch.repo.get(ctx.user_id, KIND)
    assert job is not None and job.last_status == "error" and job.attempts == 0
    assert job.next_run_at > clock.now_utc()
    assert len(h.calls) == 3
    assert len(alerts.sent) == 1 and "test.job" in alerts.sent[0][1]
    assert "boom" not in alerts.sent[0][1]  # istisno matni alertga chiqmaydi


async def test_failure_then_success_resets_attempts(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    h = Counter()
    h.fail = 1
    reg.register(KIND, h)
    sch = make_scheduler(session_factory, clock, reg)
    await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=3600
    )
    await sch.tick()
    clock.advance(timedelta(seconds=61))
    assert (await sch.tick()).ok == 1
    job = await sch.repo.get(ctx.user_id, KIND)
    assert job is not None and job.attempts == 0 and job.last_status == "ok"
    assert [c.attempt for c in h.calls] == [1, 2]


async def test_one_shot_runs_once_then_disabled_and_purged(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    h = Counter()
    reg.register(KIND, h)
    sch = make_scheduler(session_factory, clock, reg)
    await sch.schedule_once(user_id=ctx.user_id, kind=KIND, run_at=clock.now_utc(), ref_id="a")
    await sch.tick()
    clock.advance(timedelta(hours=1))
    assert (await sch.tick()).started == 0
    assert len(h.calls) == 1
    job = await sch.repo.get(ctx.user_id, KIND, "a")
    assert job is not None and job.enabled is False
    assert await sch.repo.purge_finished_one_shots(clock.now_utc() + timedelta(days=1)) == 1


async def test_handler_timeout_counts_as_failure(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()

    async def hang(job: JobContext) -> None:
        await asyncio.sleep(30)

    reg.register(KIND, hang, lease_seconds=10)  # timeout 5s
    sch = make_scheduler(session_factory, clock, reg)
    await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=3600
    )
    # wait_for 5s kutadi; testni tezlashtirish uchun spec.timeout'ni kamaytiramiz
    spec = reg.get(KIND)
    assert spec is not None
    spec.lease_seconds = 5  # timeout_seconds = 0 -> darhol
    res = await sch.tick()
    assert res.failed == 1


async def test_poller_called_and_errors_isolated(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    alerts = FakeAlerts()
    sch = make_scheduler(session_factory, clock, JobRegistry(), alerts)
    seen: list[datetime] = []

    async def good(now: datetime) -> int:
        seen.append(now)
        return 3

    async def bad(now: datetime) -> int:
        raise RuntimeError("secret text")

    sch.register_poller("bad", bad)
    sch.register_poller("good", good)
    res = await sch.tick()
    assert res.polled == 3 and seen == [clock.now_utc()]
    assert alerts.sent and "secret text" not in alerts.sent[0][1]


async def test_health_tick_age_and_hook(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    beats: list[datetime] = []

    async def hook(now: datetime) -> None:
        beats.append(now)
        raise RuntimeError("db down")  # hook xatosi tick'ni to'xtatmaydi

    sch = Scheduler(session_factory, clock, JobRegistry(), on_tick=hook)
    check = sch.health_check(120)
    assert sch.tick_age_seconds() is None and await check() is False
    await sch.tick()
    assert beats == [clock.now_utc()] and await check() is True
    clock.advance(timedelta(seconds=121))
    assert await check() is False
    assert sch.last_tick_at == datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


async def test_run_loop_start_stop(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock, ctx: UserContext
) -> None:
    reg = JobRegistry()
    h = Counter()
    reg.register(KIND, h)
    sch = make_scheduler(session_factory, clock, reg)
    await sch.repo.ensure(
        user_id=ctx.user_id, kind=KIND, next_run_at=clock.now_utc(), interval_seconds=3600
    )
    task = asyncio.create_task(sch.run())
    for _ in range(100):
        await asyncio.sleep(0.01)
        if h.calls:
            break
    sch.stop()
    await asyncio.wait_for(task, timeout=3)
    assert len(h.calls) == 1


def test_registry_rejects_duplicates_and_bad_params() -> None:
    reg = JobRegistry()
    reg.register("a", Counter())
    with pytest.raises(ValidationFailed):
        reg.register("a", Counter())
    with pytest.raises(ValidationFailed):
        reg.register("b", Counter(), lease_seconds=1)
    assert reg.kinds == ["a"]
