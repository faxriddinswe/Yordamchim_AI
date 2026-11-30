"""/start, /help, /health. Faqat servislarni chaqiradi va javobni formatlaydi."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

from app.bot.commands import CommandRegistry
from app.bot.i18n import t
from app.core.context import UserContext
from app.core.health import HealthService


def _locale(user_ctx: UserContext | None) -> str:
    return user_ctx.locale if user_ctx is not None else "uz"


def format_help(registry: CommandRegistry, locale: str) -> str:
    lines = [t("help.title", locale)]
    lines += [
        t("help.line", locale, name=c.name, description=t(c.description_key, locale))
        for c in registry.all()
    ]
    lines += ["", t("help.footer", locale)]
    return "\n".join(lines)


def format_health(ok: bool, results: dict[str, bool], locale: str) -> str:
    lines = [t("health.ok" if ok else "health.fail", locale)]
    lines += [
        t("health.line_ok" if v else "health.line_fail", locale, name=k) for k, v in results.items()
    ]
    return "\n".join(lines)


async def cmd_start(message: Message, user_ctx: UserContext | None = None) -> None:
    await message.answer(t("start.text", _locale(user_ctx)))


async def cmd_help(
    message: Message, commands: CommandRegistry, user_ctx: UserContext | None = None
) -> None:
    await message.answer(format_help(commands, _locale(user_ctx)))


async def cmd_health(
    message: Message, health: HealthService, user_ctx: UserContext | None = None
) -> None:
    ok, results = await health.run()
    await message.answer(format_health(ok, results, _locale(user_ctx)))


def build_router() -> Router:
    router = Router(name="basic")
    router.message.register(cmd_start, CommandStart())
    router.message.register(cmd_help, Command("help"))
    router.message.register(cmd_health, Command("health"))
    return router
