"""Entrypoint: settings (fail-fast) -> logging -> DB + migratsiya tekshiruvi -> owner seed
-> health -> aiogram long polling. Bot routerlari: app/bot/router.py; feature routerlari keyin."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
from collections.abc import Iterable, Mapping
from datetime import timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, Router
from aiogram.exceptions import TelegramUnauthorizedError
from aiohttp import web
from sqlalchemy.exc import SQLAlchemyError

from app.bot.commands import CommandRegistry
from app.bot.cost_reporter import LLMCostReporter
from app.bot.handlers.cost import build_cost_router
from app.bot.i18n import t
from app.bot.middlewares.owner_only import OwnerOnlyMiddleware, derive_hash_key
from app.bot.notifications import make_budget_hook
from app.bot.router import build_feature_routers, build_registry, build_root_router
from app.bot.services.confirmations import ConfirmationService
from app.bot.services.finance_flow import FinanceFlow
from app.bot.services.gmail_flow import GmailFlow
from app.bot.services.pending import PendingStore
from app.bot.services.reminder_flow import ReminderFlow
from app.bot.services.text_router import TextRouter
from app.bot.services.wipe_flow import WipeFlow
from app.core.backup_status import BackupStatus
from app.core.clock import SystemClock
from app.core.config import Settings, load_settings_or_exit
from app.core.context import UserContext
from app.core.db import UnitOfWork, create_engine, create_session_factory
from app.core.errors import AppError
from app.core.health import HealthService, db_check, start_health_server
from app.core.logging import setup_logging
from app.core.migrate import ensure_schema_current
from app.core.repositories import UserRepository
from app.llm import BudgetGuard, LLMClient, build_llm
from app.llm.cache import LLMCacheStore
from app.llm.client import DisabledLLM
from app.llm.usage import UsageRecorder
from app.modules.notes.service import NotesService
from app.wiring import SchedulerRuntime, build_wipe_registry, start_scheduler

log = logging.getLogger("app.main")

ALLOWED_UPDATES = ["message", "callback_query"]


def install_shutdown_signals(task: asyncio.Task[object]) -> None:
    """SIGTERM/SIGINT (`docker stop`) -> asosiy task cancel -> `finally` bloklari ishlaydi
    (scheduler.stop + heartbeat 'clean'). Polling boshlangach aiogram o'zining handle_signals
    handlerini o'rnatadi (xuddi shu natija: polling toza tugaydi)."""
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):  # Windows
            loop.add_signal_handler(sig, task.cancel)


def build_dispatcher(
    owner_mw: OwnerOnlyMiddleware,
    health: HealthService,
    registry: CommandRegistry,
    *,
    extra: Iterable[Router] = (),
    llm: LLMClient | None = None,
    usage_recorder: UsageRecorder | None = None,
    budget_guard: BudgetGuard | None = None,
    services: Mapping[str, object] | None = None,
) -> Dispatcher:
    # workflow_data: handlerlarga `health`, `commands` (va berilsa `llm`, `usage_recorder`,
    # `budget_guard`) nomi bilan inject qilinadi. Feature handlerlar shularni argument qilib oladi.
    data: dict[str, object] = {"health": health, "commands": registry}
    if llm is not None:
        data["llm"] = llm
    if usage_recorder is not None:
        data["usage_recorder"] = usage_recorder
    if budget_guard is not None:
        data["budget_guard"] = budget_guard
    if services:
        data.update(services)  # reminders, report_settings, ... (handlerlarga nomi bilan)
    dp = Dispatcher()
    dp.workflow_data.update(data)
    # aiogram o'zining UserContextMiddleware'ini (event_from_user) birinchi ulaydi; biznikini keyin.
    dp.update.outer_middleware(owner_mw)
    dp.include_router(build_root_router(extra))
    return dp


async def run(settings: Settings) -> None:
    task = asyncio.current_task()
    if task is not None:
        install_shutdown_signals(task)
    try:
        await _run(settings)
    except asyncio.CancelledError:
        # SIGTERM/SIGINT: finally bloklari (clean shutdown belgisi) bajarilgan; normal chiqish.
        log.info("bot_stopped", extra={"event": "app.stop"})


async def _run(settings: Settings) -> None:
    engine = create_engine(settings.database_url)
    try:
        await ensure_schema_current(engine)
        factory = create_session_factory(engine)
        async with UnitOfWork(factory) as uow:
            user = await UserRepository(uow.session, SystemClock()).ensure(
                settings.owner_telegram_id, tz=settings.default_tz, locale=settings.default_locale
            )
        ctx = UserContext(
            user_id=user.id,
            telegram_user_id=user.telegram_user_id,
            tz=ZoneInfo(user.tz),
            locale=user.locale,
        )
        health = HealthService()
        health.register("db", db_check(engine))
        runner: web.AppRunner | None = None
        bot: Bot | None = None
        scheduler_rt: SchedulerRuntime | None = None
        try:
            runner = await start_health_server(health, settings.health_host, settings.health_port)
            bot = Bot(token=settings.telegram_bot_token.get_secret_value())
            clock = SystemClock()
            llm, usage_recorder, budget_guard = build_llm(
                settings,
                factory,
                clock,
                notify=make_budget_hook(bot, settings.owner_telegram_id, ctx.locale),
            )
            registry = build_registry()
            reporter = LLMCostReporter(
                factory,
                clock,
                budget_usd=settings.llm_monthly_budget_usd,
                hard_cap_usd=settings.llm_hard_cap_usd,
                llm_enabled=not isinstance(llm, DisabledLLM),
            )
            await bot.set_my_commands(
                registry.to_bot_commands({c.name: t(c.description_key) for c in registry.all()})
            )
            backup_status = (
                BackupStatus(
                    settings.backup_status_path,
                    max_age=timedelta(hours=settings.backup_max_age_hours),
                )
                if settings.backup_required_for_wipe
                else None
            )
            scheduler_rt = await start_scheduler(
                settings, factory, clock, ctx, bot, llm, health, backup_status=backup_status
            )
            notes = NotesService(factory, clock)
            pending = PendingStore(factory, clock)
            confirmations = ConfirmationService(pending)
            wipe_registry = build_wipe_registry(
                factory,
                notes=notes,
                llm_cache=LLMCacheStore(factory, clock, timedelta(0)),
                report_settings=scheduler_rt.report_settings,
                jobs=scheduler_rt.scheduler.repo,
                clock=clock,
                gmail=scheduler_rt.gmail,
            )
            reminder_flow = ReminderFlow(scheduler_rt.reminders, pending, confirmations)
            finance_flow = FinanceFlow(scheduler_rt.finance, pending, confirmations, clock)
            dp = build_dispatcher(
                OwnerOnlyMiddleware(
                    settings.owner_telegram_id,
                    ctx,
                    hash_key=derive_hash_key(settings.app_encryption_key.get_secret_value()),
                ),
                health,
                registry,
                extra=[build_cost_router(reporter, registry), *build_feature_routers()],
                llm=llm,
                usage_recorder=usage_recorder,
                budget_guard=budget_guard,
                services={
                    "reminders": scheduler_rt.reminders,
                    "report_settings": scheduler_rt.report_settings,
                    "alerts": scheduler_rt.alerts,
                    "gmail": scheduler_rt.gmail,  # None bo'lsa (GMAIL_ENABLED=false)
                    "finance": scheduler_rt.finance,
                    "finance_flow": finance_flow,
                    "gmail_flow": GmailFlow(scheduler_rt.gmail, pending, confirmations),
                    "text_router": TextRouter(finance_flow, reminder_flow, pending),
                    "notes": notes,
                    "confirmations": confirmations,
                    "reminder_flow": reminder_flow,
                    "wipe_flow": WipeFlow(
                        wipe_registry,
                        pending,
                        confirmations,
                        factory,
                        clock,
                        backup=backup_status.wipe_hook(clock) if backup_status else None,
                        last_backup=backup_status.last_backup_at if backup_status else None,
                        backup_max_age_hours=settings.backup_max_age_hours,
                    ),
                },
            )
            log.info("bot_starting", extra={"event": "app.start", "env": settings.app_env})
            # Faqat kerakli update turlari (inline_query, chat_member va h.k. kelmaydi).
            await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES, handle_signals=True)
        finally:
            if scheduler_rt is not None:
                await scheduler_rt.stop()
            if bot is not None:
                await bot.session.close()
            if runner is not None:
                await runner.cleanup()
    finally:
        await engine.dispose()


def _runtime_secrets(settings: Settings) -> list[str]:
    values = [
        settings.telegram_bot_token,
        settings.app_encryption_key,
        settings.anthropic_api_key,
        settings.openai_api_key,
        settings.gemini_api_key,
    ]
    return [v.get_secret_value() for v in values if v is not None]


def main() -> None:
    settings = load_settings_or_exit()
    setup_logging(
        settings.log_level, prod=settings.app_env == "prod", secrets=_runtime_secrets(settings)
    )
    try:
        asyncio.run(run(settings))
    except AppError as exc:
        log.error("fatal", extra={"event": "app.fatal", "code": exc.code, "error": str(exc)})
        raise SystemExit(1) from None
    except TelegramUnauthorizedError:
        log.error("fatal", extra={"event": "app.fatal", "code": "telegram_unauthorized"})
        raise SystemExit(1) from None
    except SQLAlchemyError as exc:
        # SQL parametrlari sezgir bo'lishi mumkin: faqat turi log'ga.
        log.error(
            "fatal",
            extra={
                "event": "app.fatal",
                "code": "database_error",
                "error_type": type(exc).__name__,
            },
        )
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        log.info("bot_stopped", extra={"event": "app.stop"})


if __name__ == "__main__":
    main()
