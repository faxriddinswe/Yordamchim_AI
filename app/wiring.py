"""Scheduler + eslatmalar + hisobotlar kompozitsiya ildizi (main.py'dan chaqiriladi)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.alerts import Alerter
from app.core.backup_status import BackupStatus
from app.core.clock import Clock
from app.core.config import Settings
from app.core.context import UserContext
from app.core.health import HealthService
from app.core.wipe import Clearable, WipeRegistry, register_core_wipe
from app.llm import purge_expired_llm_cache
from app.llm.client import DisabledLLM, LLMClient
from app.modules.finance.api import (
    FinanceReportRunner,
    FinanceService,
    TodayBudgetSection,
    YesterdaySpendSection,
    ensure_finance_jobs,
    register_finance_jobs,
)
from app.modules.finance.api import register_wipe as register_finance_wipe
from app.modules.gmail.service import GmailService
from app.modules.gmail.wipe import register_repository_wipe as register_gmail_repository_wipe
from app.modules.gmail.wipe import register_wipe as register_gmail_wipe
from app.modules.gmail.wiring import attach_gmail
from app.modules.notes.service import NotesService
from app.modules.reminders.api import FireProcessor, ReminderParser, ReminderService
from app.modules.reminders.jobs import purge_old_reminders
from app.modules.reminders.wipe import register_wipe as register_reminders_wipe
from app.modules.reports.api import (
    AiohttpJsonFetcher,
    ReportBuilder,
    ReportRunner,
    ReportSettings,
    TodayRemindersSection,
    TomorrowRemindersSection,
    UnfinishedRemindersSection,
    WeatherSection,
    WeatherService,
    register_report_jobs,
)
from app.modules.reports.wipe import register_wipe as register_reports_wipe
from app.scheduler.heartbeat import HeartbeatStore, format_restart_message
from app.scheduler.loop import Scheduler
from app.scheduler.maintenance import (
    Maintenance,
    core_tasks,
    ensure_maintenance_job,
    register_maintenance_job,
)
from app.scheduler.registry import JobRegistry
from app.scheduler.repository import JobRepository
from app.scheduler.wipe import register_wipe as register_scheduler_wipe

log = logging.getLogger(__name__)


def build_wipe_registry(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    notes: NotesService,
    llm_cache: Clearable,
    report_settings: ReportSettings,
    jobs: JobRepository,
    clock: Clock | None = None,
    gmail: GmailService | None = None,
) -> WipeRegistry:
    """`/wipe` registry'sining YAGONA yig'ilish joyi. Nomlar: notes, reminders, reports,
    scheduled_jobs, pending_actions, llm_cache, finance (+ gmail, GMAIL_ENABLED bo'lsa).
    Yangi modul shu yerga bitta qator qo'shadi."""
    registry = WipeRegistry()
    registry.configure_audit(session_factory, clock)
    notes.register_wipe(registry)
    register_reminders_wipe(registry, session_factory)
    register_reports_wipe(registry, report_settings)
    register_scheduler_wipe(registry, jobs)
    register_finance_wipe(registry, session_factory)
    register_core_wipe(registry, session_factory, llm_cache)
    if gmail is not None:
        register_gmail_wipe(registry, gmail)  # faqat email_items + sinx; token alohida (disconnect)
    else:
        # GMAIL_ENABLED=false bo'lsa ham eski email_items qoldig'i /wipe bilan tozalansin.
        register_gmail_repository_wipe(registry, session_factory)
    return registry


@dataclass
class SchedulerRuntime:
    scheduler: Scheduler
    task: asyncio.Task[None]
    heartbeat: HeartbeatStore
    alerts: Alerter
    reminders: ReminderService
    report_settings: ReportSettings
    report_builder: ReportBuilder
    maintenance: Maintenance
    fetcher: AiohttpJsonFetcher
    finance: FinanceService
    gmail: GmailService | None = None

    async def stop(self) -> None:
        """Toza to'xtatish: loop to'xtaydi, heartbeat 'clean' deb belgilanadi."""
        self.scheduler.stop()
        try:
            await asyncio.wait_for(self.task, timeout=10)
        except (TimeoutError, asyncio.CancelledError):
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
        try:
            await self.heartbeat.mark_clean_shutdown()
        except Exception as exc:
            log.warning(
                "heartbeat_clean_failed",
                extra={"event": "heartbeat.fail", "error_type": type(exc).__name__},
            )
        await self.fetcher.close()
        if self.gmail is not None:
            await self.gmail.close()


async def start_scheduler(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    clock: Clock,
    ctx: UserContext,
    bot: Bot,
    llm: LLMClient,
    health: HealthService,
    *,
    backup_status: BackupStatus | None = None,
) -> SchedulerRuntime:
    from app.bot.keyboards.reminders import reminder_markup
    from app.bot.scheduler_notifier import TelegramNotifier

    notifier = TelegramNotifier(bot, reminder_markup=reminder_markup)

    async def send_owner(text: str) -> None:
        await notifier.send_text(ctx.telegram_user_id, text)

    alerts = Alerter(send_owner, clock)
    heartbeat = HeartbeatStore(session_factory, clock, ctx.user_id)
    crash = await heartbeat.startup_check()
    if crash is not None:
        await alerts.notify_owner("app.restart", format_restart_message(crash, ctx.tz), force=True)

    registry = JobRegistry()
    scheduler = Scheduler(
        session_factory,
        clock,
        registry,
        tick_seconds=settings.scheduler_tick_seconds,
        alerts=alerts,
        on_tick=heartbeat.beat,
    )

    # --- eslatmalar ---
    parser = ReminderParser(None if isinstance(llm, DisabledLLM) else llm)
    reminders = ReminderService(session_factory, clock, parser)
    fires = FireProcessor(session_factory, clock, notifier, alerts)
    scheduler.register_poller("reminders", fires.process_due)

    # --- hisobotlar ---
    fetcher = AiohttpJsonFetcher()
    report_settings = ReportSettings(session_factory, clock, scheduler.repo)
    builder = ReportBuilder()
    builder.register(
        WeatherSection(WeatherService(session_factory, clock, fetcher), report_settings)
    )
    builder.register(TodayRemindersSection(reminders))
    builder.register(UnfinishedRemindersSection(reminders))
    builder.register(TomorrowRemindersSection(reminders))
    # --- moliya (Faza 3): bo'limlar, haftalik/oylik hisobot, retention ---
    finance = FinanceService(
        session_factory, clock, None if isinstance(llm, DisabledLLM) else llm, notifier
    )
    builder.register(YesterdaySpendSection(finance))
    builder.register(TodayBudgetSection(finance))
    register_report_jobs(registry, ReportRunner(session_factory, clock, builder, notifier))
    await report_settings.ensure_jobs(ctx)
    register_finance_jobs(registry, FinanceReportRunner(session_factory, clock, finance, notifier))
    await ensure_finance_jobs(scheduler.repo, clock, ctx)

    # --- retention ---
    maintenance = Maintenance()
    for name, fn in core_tasks(session_factory, clock, scheduler.repo).items():
        maintenance.register(name, fn)

    async def llm_cache() -> int:
        return await purge_expired_llm_cache(session_factory, clock)

    async def old_reminders() -> int:
        return await purge_old_reminders(session_factory, clock)

    if backup_status is not None:
        status = backup_status

        async def backup_check() -> int:
            return await status.alert_if_unhealthy(clock, alerts)

        maintenance.register("backup_status", backup_check)

    maintenance.register("llm_cache", llm_cache)
    maintenance.register("reminders", old_reminders)
    maintenance.register("finance_deleted", finance.purge_deleted)  # soft-delete 30 kundan keyin
    register_maintenance_job(registry, maintenance)
    await ensure_maintenance_job(scheduler.repo, clock, ctx)

    # --- Gmail (GMAIL_ENABLED=true bo'lsa) ---
    gmail = await attach_gmail(
        settings,
        session_factory,
        clock,
        ctx,
        llm=llm,
        notifier=notifier,
        alerts=alerts,
        registry=registry,
        jobs=scheduler.repo,
        builder=builder,
        maintenance=maintenance,
    )

    # SIGTERM/SIGINT: app/main.py (`install_shutdown_signals` + aiogram handle_signals) ->
    # finally'da SchedulerRuntime.stop() -> heartbeat clean=True.
    task = asyncio.create_task(scheduler.run(), name="scheduler")
    # /health: oxirgi tick yoshi < 120s (birinchi tick ishga tushgach)
    health.register("scheduler", scheduler.health_check(max_age_seconds=120))
    return SchedulerRuntime(
        scheduler,
        task,
        heartbeat,
        alerts,
        reminders,
        report_settings,
        builder,
        maintenance,
        fetcher,
        finance,
        gmail,
    )
