"""Haftalik (dushanba 09:00) va oylik (oyning 1-kuni 09:00) hisobot joblari.

Scheduler `JobRegistry`ga `register_finance_jobs`, startda `ensure_finance_jobs` bilan ulanadi.
Idempotent: davr boshi `settings['finance.last_sent.<kind>']` da; restart/retry dublikat yubormaydi
(rasm yuborilib, matn yuborilmasa retry rasmni qayta yuborishi mumkin: qabul qilingan xavf).
Yozuv yo'q davr uchun hech narsa yuborilmaydi. Rasm: sender `send_photo` ni qo'llasa; aks holda
faqat matn.
"""

from __future__ import annotations

import logging
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.context import UserContext
from app.core.db import UnitOfWork
from app.core.repositories import SettingsRepository
from app.core.tz import to_local
from app.modules.finance.schemas import FinanceReport, PeriodKind
from app.modules.finance.service import FinanceService
from app.modules.finance.texts import fmt_report
from app.modules.reports.settings import REPORT_GRACE_SECONDS
from app.scheduler.notifier import TextSender
from app.scheduler.registry import JobContext, JobRegistry
from app.scheduler.repository import JobRepository
from app.scheduler.schedule import next_cron_run
from app.scheduler.users import load_user_context

log = logging.getLogger(__name__)

JOB_WEEKLY = "finance.report.weekly"
JOB_MONTHLY = "finance.report.monthly"
CRON_WEEKLY = "09:00@mon"
CRON_MONTHLY = "09:00"  # har kuni ishga tushadi, faqat 1-kuni yuboradi
_KIND_BY_JOB: dict[str, PeriodKind] = {JOB_WEEKLY: "week", JOB_MONTHLY: "month"}


class PhotoSender(Protocol):
    async def send_photo(self, telegram_user_id: int, photo: bytes, caption: str) -> int | None:
        """PNG baytlarni rasm sifatida yuboradi (Telegram: caption <= 1024). Xatoda istisno."""
        ...


def _last_sent_key(job_kind: str) -> str:
    return f"finance.last_sent.{_KIND_BY_JOB[job_kind]}"


class FinanceReportRunner:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        finance: FinanceService,
        sender: TextSender,
    ) -> None:
        self._sf = session_factory
        self._clock = clock
        self._finance = finance
        self._sender = sender

    async def run(self, job: JobContext) -> bool:
        """True = yuborildi."""
        period = _KIND_BY_JOB[job.kind]
        async with UnitOfWork(self._sf) as uow:
            user = await load_user_context(uow.session, job.user_id)
            last = await SettingsRepository(uow.session, self._clock).get(
                job.user_id, _last_sent_key(job.kind)
            )
        if period == "month" and to_local(job.scheduled_for, user.tz).day != 1:
            return False
        report = await self._finance.report(user, period, offset=-1)
        marker = report.start.isoformat()
        if last == marker:
            return False
        sent = False
        if report.entry_count > 0:
            await self._deliver(user, report)
            sent = True
        async with UnitOfWork(self._sf) as uow:
            await SettingsRepository(uow.session, self._clock).set(
                job.user_id, _last_sent_key(job.kind), marker
            )
        log.info(
            "finance_report_done", extra={"event": "finance.report", "kind": period, "sent": sent}
        )
        return sent

    async def _deliver(self, user: UserContext, report: FinanceReport) -> None:
        text = fmt_report(report)
        photo = getattr(self._sender, "send_photo", None)
        if photo is not None:
            png = await self._finance.report_chart(report)
            if png is not None:
                await photo(user.telegram_user_id, png, text.splitlines()[0])
        await self._sender.send_text(user.telegram_user_id, text)


def register_finance_jobs(registry: JobRegistry, runner: FinanceReportRunner) -> None:
    async def handler(job: JobContext) -> None:
        await runner.run(job)

    for kind in (JOB_WEEKLY, JOB_MONTHLY):
        registry.register(kind, handler, lease_seconds=120, max_attempts=3)


async def ensure_finance_jobs(jobs: JobRepository, clock: Clock, ctx: UserContext) -> None:
    """Startda (idempotent, mavjud qatorni o'zgartirmaydi)."""
    now = clock.now_utc()
    for kind, cron in ((JOB_WEEKLY, CRON_WEEKLY), (JOB_MONTHLY, CRON_MONTHLY)):
        await jobs.ensure(
            user_id=ctx.user_id,
            kind=kind,
            cron=cron,
            next_run_at=next_cron_run(cron, now, ctx.tz),
            misfire_grace_seconds=REPORT_GRACE_SECONDS,
        )
