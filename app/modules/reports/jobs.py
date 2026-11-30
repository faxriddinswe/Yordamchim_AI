"""08:00 / 20:00 hisobot job handlerlari. Idempotent: (kind, mahalliy sana) bo'yicha bir marta."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import UnitOfWork
from app.core.repositories import SettingsRepository
from app.core.tz import to_local
from app.modules.reports.providers import ReportBuilder, ReportContext, ReportKind
from app.modules.reports.settings import JOB_KIND, enabled_key, last_sent_key
from app.scheduler.notifier import TextSender
from app.scheduler.registry import JobContext, JobRegistry
from app.scheduler.users import load_user_context

log = logging.getLogger(__name__)


class ReportRunner:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        builder: ReportBuilder,
        sender: TextSender,
    ) -> None:
        self._factory = session_factory
        self._clock = clock
        self._builder = builder
        self._sender = sender

    async def run(self, kind: ReportKind, job: JobContext) -> bool:
        """True = yuborildi; False = o'chirilgan yoki shu kun uchun allaqachon yuborilgan."""
        async with UnitOfWork(self._factory) as uow:
            user = await load_user_context(uow.session, job.user_id)
            repo = SettingsRepository(uow.session, self._clock)
            enabled = await repo.get(job.user_id, enabled_key(kind), True)
            last_sent = await repo.get(job.user_id, last_sent_key(kind))
        # "Kun" = job REJALANGAN mahalliy sana (3 soat kechikib ishlasa ham shu kun hisoboti)
        day = to_local(job.scheduled_for, user.tz).date()
        if not enabled or last_sent == day.isoformat():
            log.info("report_skipped", extra={"event": "reports.skip", "kind": kind})
            return False
        text = await self._builder.build(ReportContext.build(user, kind, self._clock.now_utc()))
        await self._sender.send_text(user.telegram_user_id, text)
        async with UnitOfWork(self._factory) as uow:
            await SettingsRepository(uow.session, self._clock).set(
                job.user_id, last_sent_key(kind), day.isoformat()
            )
        log.info("report_sent", extra={"event": "reports.sent", "kind": kind})
        return True


def register_report_jobs(registry: JobRegistry, runner: ReportRunner) -> None:
    def make(kind: ReportKind) -> Callable[[JobContext], Awaitable[None]]:
        async def handler(job: JobContext) -> None:
            await runner.run(kind, job)

        return handler

    for kind in ("morning", "evening"):
        registry.register(JOB_KIND[kind], make(kind), lease_seconds=120, max_attempts=3)
