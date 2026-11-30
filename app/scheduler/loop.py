"""Due-checker loop (ADR-0001, variant B). Bitta asyncio task, har `tick_seconds`.

Kafolatlar:
- Holat DBda; restartdan keyin hech narsa yo'qolmaydi.
- Atomik claim (lease). Crash bo'lsa lease tugagach qayta olinadi (at-least-once).
  Handlerlar idempotent bo'lishi SHART.
- Misfire: `misfire_grace_seconds` dan ko'p kechikkan job SKIP (keyingi vaqtga suriladi);
  NULL bo'lsa coalesce (bir marta bajariladi, o'tib ketgan davrlar to'planmaydi).
- Xato: eksponensial retry (60s, 120s, ...) `max_attempts` gacha, keyin keyingi davrga + alert.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.alerts import NullAlerter, OwnerNotifier
from app.core.clock import Clock
from app.core.errors import AppError
from app.scheduler.registry import JobContext, JobKind, JobRegistry
from app.scheduler.repository import ClaimedJob, JobRepository
from app.scheduler.schedule import next_cron_run, next_interval_run

log = logging.getLogger(__name__)

Poller = Callable[[datetime], Awaitable[int]]
TickHook = Callable[[datetime], Awaitable[None]]

MAX_JOBS_PER_TICK = 50
RETRY_BASE_SECONDS = 60


@dataclass(frozen=True, slots=True)
class TickResult:
    polled: int
    started: int
    ok: int
    failed: int
    skipped: int


class Scheduler:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        registry: JobRegistry,
        *,
        tick_seconds: int = 30,
        alerts: OwnerNotifier | None = None,
        on_tick: TickHook | None = None,
    ) -> None:
        self._repo = JobRepository(session_factory)
        self._clock = clock
        self._registry = registry
        self._tick_seconds = tick_seconds
        self._alerts: OwnerNotifier = alerts or NullAlerter()
        self._on_tick = on_tick
        self._pollers: dict[str, Poller] = {}
        self._last_tick: datetime | None = None
        self._stop = asyncio.Event()
        self._tz_cache: dict[int, ZoneInfo] = {}

    # --- public API (ARCHITECTURE 5: schedule_once, register_job_kind) ---

    @property
    def repo(self) -> JobRepository:
        return self._repo

    @property
    def registry(self) -> JobRegistry:
        return self._registry

    def register_poller(self, name: str, poller: Poller) -> None:
        """Har tick'da chaqiriladi (masalan reminder_fires). `poller(now) -> ishlanganlar soni`."""
        self._pollers[name] = poller

    async def schedule_once(
        self,
        *,
        user_id: int,
        kind: str,
        run_at: datetime,
        ref_id: str = "",
        grace: int | None = None,
    ) -> int:
        return await self._repo.ensure(
            user_id=user_id,
            kind=kind,
            ref_id=ref_id,
            next_run_at=run_at,
            misfire_grace_seconds=grace,
        )

    # --- health ---

    @property
    def last_tick_at(self) -> datetime | None:
        return self._last_tick

    def tick_age_seconds(self) -> float | None:
        if self._last_tick is None:
            return None
        return (self._clock.now_utc() - self._last_tick).total_seconds()

    def health_check(self, max_age_seconds: float = 120.0) -> Callable[[], Awaitable[bool]]:
        async def check() -> bool:
            age = self.tick_age_seconds()
            return age is not None and age < max_age_seconds

        return check

    # --- loop ---

    async def run(self) -> None:
        self._stop.clear()
        while not self._stop.is_set():
            try:
                await self.tick()
            except Exception as exc:
                log.error(
                    "scheduler_tick_failed",
                    extra={"event": "scheduler.tick_fail", "error_type": type(exc).__name__},
                )
                await self._alerts.notify_owner(
                    "scheduler.tick", f"Scheduler tick xatosi: {type(exc).__name__}"
                )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=self._tick_seconds)

    def stop(self) -> None:
        self._stop.set()

    async def tick(self) -> TickResult:
        now = self._clock.now_utc()
        self._last_tick = now
        if self._on_tick is not None:
            try:
                await self._on_tick(now)
            except Exception as exc:  # heartbeat yozilmasa ham tick davom etadi
                log.warning(
                    "tick_hook_failed",
                    extra={"event": "scheduler.hook_fail", "error_type": type(exc).__name__},
                )
        polled = 0
        for name, poller in self._pollers.items():
            try:
                polled += await poller(now)
            except Exception as exc:
                log.error(
                    "poller_failed",
                    extra={
                        "event": "scheduler.poller_fail",
                        "poller": name,
                        "error_type": type(exc).__name__,
                    },
                )
                await self._alerts.notify_owner(
                    f"poller.{name}", f"Poller xatosi: {name} ({type(exc).__name__})"
                )

        claimed: list[tuple[ClaimedJob, JobKind]] = []
        for job_id in await self._repo.due_ids(now, self._registry.kinds, MAX_JOBS_PER_TICK):
            # kind registrdan keyin tekshiriladi; lease uzunligi kind'ga bog'liq
            kind = await self._kind_of(job_id)
            if kind is None:
                continue
            lease_until = now + timedelta(seconds=kind.lease_seconds)
            job = await self._repo.claim(job_id, now, lease_until)
            if job is not None:
                claimed.append((job, kind))
        results = await asyncio.gather(
            *(self._execute(job, kind, now) for job, kind in claimed), return_exceptions=True
        )
        counts = {"ok": 0, "failed": 0, "skipped": 0}
        for r in results:
            if isinstance(r, BaseException):
                if isinstance(r, asyncio.CancelledError):
                    raise r
                counts["failed"] += 1
                log.error(
                    "job_wrapper_failed",
                    extra={"event": "scheduler.job_wrapper_fail", "error_type": type(r).__name__},
                )
            else:
                counts[r] += 1
        return TickResult(polled, len(claimed), counts["ok"], counts["failed"], counts["skipped"])

    async def _kind_of(self, job_id: int) -> JobKind | None:
        kind_name = await self._repo.kind_of(job_id)
        return self._registry.get(kind_name) if kind_name else None

    # --- bajarish ---

    async def _tz(self, user_id: int) -> ZoneInfo:
        tz = self._tz_cache.get(user_id)
        if tz is None:
            tz = await self._repo.user_tz(user_id)
            self._tz_cache[user_id] = tz
        return tz

    async def _next_regular(self, job: ClaimedJob, now: datetime) -> datetime | None:
        if job.cron is not None:
            return next_cron_run(job.cron, now, await self._tz(job.user_id))
        if job.interval_seconds is not None:
            return next_interval_run(job.scheduled_for, job.interval_seconds, now)
        return None  # bir martalik

    async def _execute(self, job: ClaimedJob, spec: JobKind, now: datetime) -> str:
        late = (now - job.scheduled_for).total_seconds()
        grace = job.misfire_grace_seconds
        if grace is not None and late > grace:
            nxt = await self._next_regular(job, now)
            await self._repo.finish(
                job,
                status="misfire_skipped",
                error_code=None,
                next_run_at=nxt or now,
                attempts=0,
                enabled=nxt is not None,
                ran_at=None,
            )
            log.warning(
                "job_misfire_skipped",
                extra={"event": "scheduler.misfire", "kind": job.kind, "late_s": int(late)},
            )
            return "skipped"

        ctx = JobContext(
            job_id=job.id,
            user_id=job.user_id,
            kind=job.kind,
            ref_id=job.ref_id,
            scheduled_for=job.scheduled_for,
            now=now,
            attempt=job.attempts + 1,
        )
        try:
            async with spec.semaphore:
                await asyncio.wait_for(spec.handler(ctx), timeout=spec.timeout_seconds)
        except Exception as exc:
            await self._on_failure(job, spec, now, exc)
            return "failed"
        done = self._clock.now_utc()
        nxt = await self._next_regular(job, done)
        await self._repo.finish(
            job,
            status="ok",
            error_code=None,
            next_run_at=nxt or done,
            attempts=0,
            enabled=nxt is not None,
            ran_at=done,
        )
        log.info("job_done", extra={"event": "scheduler.job_ok", "kind": job.kind})
        return "ok"

    async def _on_failure(
        self, job: ClaimedJob, spec: JobKind, now: datetime, exc: Exception
    ) -> None:
        code = exc.code if isinstance(exc, AppError) else type(exc).__name__
        attempts = job.attempts + 1
        log.error(
            "job_failed",
            extra={
                "event": "scheduler.job_fail",
                "kind": job.kind,
                "attempt": attempts,
                "error_code": code,
            },
        )
        done = self._clock.now_utc()
        if attempts < spec.max_attempts:
            delay = RETRY_BASE_SECONDS * 2 ** (attempts - 1)
            await self._repo.finish(
                job,
                status="retry",
                error_code=str(code)[:64],
                next_run_at=done + timedelta(seconds=delay),
                attempts=attempts,
                enabled=True,
                ran_at=done,
            )
            return
        nxt = await self._next_regular(job, done)
        await self._repo.finish(
            job,
            status="error",
            error_code=str(code)[:64],
            next_run_at=nxt or done,
            attempts=0,
            enabled=nxt is not None,
            ran_at=done,
        )
        await self._alerts.notify_owner(
            f"job.{job.kind}", f"Job xatosi: {job.kind} ({code}), {attempts} urinishdan keyin"
        )
