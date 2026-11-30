"""Retention/maintenance job (`maintenance.retention`, kuniga bir marta 03:30 mahalliy).

Modullar o'z tozalash funksiyasini `Maintenance.register(name, fn)` bilan ulaydi (`fn() ->
o'chirilganlar soni`). Bittasi yiqilsa qolganlari baribir bajariladi; oxirida MaintenanceError
(faqat nomlar) ko'tariladi -> scheduler retry qiladi (tozalash idempotent).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.context import UserContext
from app.core.db import UnitOfWork
from app.core.errors import AppError
from app.core.models import CacheEntry, LlmUsage
from app.core.repositories import PendingActionRepository
from app.scheduler.registry import JobContext, JobRegistry
from app.scheduler.repository import JobRepository
from app.scheduler.schedule import next_cron_run

log = logging.getLogger(__name__)

JOB_KIND = "maintenance.retention"
DEFAULT_CRON = "03:30"
LLM_USAGE_RETENTION_DAYS = 400  # ARCHITECTURE 8
ONE_SHOT_RETENTION_DAYS = 7

PurgeFn = Callable[[], Awaitable[int]]


class MaintenanceError(AppError):
    code = "maintenance_failed"


class Maintenance:
    def __init__(self) -> None:
        self._tasks: dict[str, PurgeFn] = {}

    def register(self, name: str, fn: PurgeFn) -> None:
        self._tasks[name] = fn

    @property
    def names(self) -> list[str]:
        return list(self._tasks)

    async def run(self) -> dict[str, int]:
        done: dict[str, int] = {}
        failed: list[str] = []
        for name, fn in self._tasks.items():
            try:
                done[name] = await fn()
            except Exception as exc:
                failed.append(name)
                log.error(
                    "maintenance_task_failed",
                    extra={
                        "event": "maintenance.fail",
                        "task": name,
                        "error_type": type(exc).__name__,
                    },
                )
        log.info("maintenance_done", extra={"event": "maintenance.done", "removed": done})
        if failed:
            raise MaintenanceError("tozalash xatosi: " + ", ".join(failed))
        return done


def core_tasks(
    session_factory: async_sessionmaker[AsyncSession], clock: Clock, jobs: JobRepository
) -> dict[str, PurgeFn]:
    """Core jadvallar: pending_actions, cache_entries, llm_usage, bajarilgan bir martalik joblar.
    (llm_cache va reminders modullari o'zlari ulaydi — wiring.py.)"""

    async def pending() -> int:
        async with UnitOfWork(session_factory) as uow:
            return await PendingActionRepository(uow.session, clock).purge_expired()

    async def cache_entries() -> int:
        async with UnitOfWork(session_factory) as uow:
            res = await uow.session.execute(
                delete(CacheEntry)
                .where(CacheEntry.expires_at <= clock.now_utc())
                .execution_options(synchronize_session=False)
            )
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def llm_usage() -> int:
        before = clock.now_utc() - timedelta(days=LLM_USAGE_RETENTION_DAYS)
        async with UnitOfWork(session_factory) as uow:
            res = await uow.session.execute(
                delete(LlmUsage)
                .where(LlmUsage.at < before)
                .execution_options(synchronize_session=False)
            )
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def one_shots() -> int:
        return await jobs.purge_finished_one_shots(
            clock.now_utc() - timedelta(days=ONE_SHOT_RETENTION_DAYS)
        )

    return {
        "pending_actions": pending,
        "cache_entries": cache_entries,
        "llm_usage": llm_usage,
        "scheduled_jobs_one_shot": one_shots,
    }


def register_maintenance_job(registry: JobRegistry, maintenance: Maintenance) -> None:
    async def handler(_job: JobContext) -> None:
        await maintenance.run()

    registry.register(JOB_KIND, handler, lease_seconds=300, max_attempts=3)


async def ensure_maintenance_job(
    jobs: JobRepository, clock: Clock, ctx: UserContext, cron: str = DEFAULT_CRON
) -> int:
    return await jobs.ensure(
        user_id=ctx.user_id,
        kind=JOB_KIND,
        cron=cron,
        next_run_at=next_cron_run(cron, clock.now_utc(), ctx.tz),
        misfire_grace_seconds=None,  # coalesce: o'tkazib yuborilsa bir marta bajariladi
    )
