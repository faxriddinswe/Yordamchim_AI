"""Entrypoint: settings (fail-fast) -> logging -> DB + migratsiya tekshiruvi -> owner seed
-> health -> aiogram long polling. Bot routerlari: app/bot/router.py; feature routerlari keyin."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, Router
from aiogram.exceptions import TelegramUnauthorizedError
from sqlalchemy.exc import SQLAlchemyError

from app.bot.commands import CommandRegistry
from app.bot.cost_reporter import LLMCostReporter
from app.bot.handlers.cost import build_cost_router
from app.bot.i18n import t
from app.bot.middlewares.owner_only import OwnerOnlyMiddleware
from app.bot.notifications import make_budget_hook
from app.bot.router import build_registry, build_root_router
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
from app.llm.client import DisabledLLM
from app.llm.usage import UsageRecorder

log = logging.getLogger("app.main")


def build_dispatcher(
    owner_mw: OwnerOnlyMiddleware,
    health: HealthService,
    registry: CommandRegistry,
    *,
    extra: Iterable[Router] = (),
    llm: LLMClient | None = None,
    usage_recorder: UsageRecorder | None = None,
    budget_guard: BudgetGuard | None = None,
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
    dp = Dispatcher()
    dp.workflow_data.update(data)
    # aiogram o'zining UserContextMiddleware'ini (event_from_user) birinchi ulaydi; biznikini keyin.
    dp.update.outer_middleware(owner_mw)
    dp.include_router(build_root_router(extra))
    return dp


async def run(settings: Settings) -> None:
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
        dp = build_dispatcher(
            OwnerOnlyMiddleware(settings.owner_telegram_id, ctx),
            health,
            registry,
            extra=[build_cost_router(reporter, registry)],
            llm=llm,
            usage_recorder=usage_recorder,
            budget_guard=budget_guard,
        )
        await bot.set_my_commands(
            registry.to_bot_commands({c.name: t(c.description_key) for c in registry.all()})
        )
        log.info("bot_starting", extra={"event": "app.start", "env": settings.app_env})
        try:
            await dp.start_polling(bot)
        finally:
            await bot.session.close()
            await runner.cleanup()
    finally:
        await engine.dispose()


def main() -> None:
    settings = load_settings_or_exit()
    setup_logging(settings.log_level)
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
