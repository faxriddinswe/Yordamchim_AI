"""Scheduler ulanishi: `gmail.sync` (har 10 daqiqa) va kunlik retention."""

from __future__ import annotations

from app.core.clock import Clock
from app.core.context import UserContext
from app.modules.gmail.service import GmailService
from app.scheduler.registry import JobContext, JobRegistry
from app.scheduler.repository import JobRepository

SYNC_KIND = "gmail.sync"


def register_gmail_jobs(
    registry: JobRegistry, service: GmailService, telegram_ids: dict[int, int]
) -> None:
    """`telegram_ids`: user_id -> telegram_user_id (bitta egasi; multi-user'da users lookup)."""

    async def handler(job: JobContext) -> None:
        await service.sync_user(job.user_id, telegram_ids[job.user_id])

    registry.register(SYNC_KIND, handler, lease_seconds=240, max_attempts=3, concurrency=1)


async def ensure_gmail_jobs(
    jobs: JobRepository, clock: Clock, ctx: UserContext, interval_seconds: int
) -> int:
    return await jobs.ensure(
        user_id=ctx.user_id,
        kind=SYNC_KIND,
        interval_seconds=interval_seconds,
        next_run_at=clock.now_utc(),
        misfire_grace_seconds=None,  # coalesce
    )
