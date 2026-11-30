"""Entrypoint: settings (fail-fast) -> logging -> DB + migratsiya tekshiruvi -> owner seed
-> health -> aiogram long polling. Feature routerlari keyingi fazalarda ulanadi."""

from __future__ import annotations

import asyncio
import logging
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramUnauthorizedError
from sqlalchemy.exc import SQLAlchemyError

from app.bot.middlewares.owner_only import OwnerOnlyMiddleware
from app.core.clock import SystemClock
from app.core.config import Settings, load_settings_or_exit
from app.core.context import UserContext
from app.core.db import UnitOfWork, create_engine, create_session_factory
from app.core.errors import AppError
from app.core.health import HealthService, db_check, start_health_server
from app.core.logging import setup_logging
from app.core.migrate import ensure_schema_current
from app.core.repositories import UserRepository

log = logging.getLogger("app.main")


def build_dispatcher(owner_mw: OwnerOnlyMiddleware) -> Dispatcher:
    dp = Dispatcher()
    # aiogram o'zining UserContextMiddleware'ini (event_from_user) birinchi ulaydi; biznikini keyin.
    dp.update.outer_middleware(owner_mw)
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
        dp = build_dispatcher(OwnerOnlyMiddleware(settings.owner_telegram_id, ctx))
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
