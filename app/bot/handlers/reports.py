"""Hisobot sozlamalari: /reports, /morning, /evening (HH:MM | on | off)."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.bot.i18n import t
from app.core.context import UserContext
from app.core.errors import ValidationFailed
from app.modules.reports.api import ReportSettings

KINDS = ("morning", "evening")


async def cmd_reports(
    message: Message, user_ctx: UserContext, report_settings: ReportSettings
) -> None:
    loc = user_ctx.locale
    lines = [t("reports.title", loc)]
    for kind in KINDS:
        on = await report_settings.is_enabled(user_ctx, kind)
        lines.append(
            t(
                f"reports.line_{kind}",
                loc,
                time=await report_settings.get_time(user_ctx, kind),
                state=t("reports.on" if on else "reports.off", loc),
            )
        )
    lines += ["", t("reports.hint", loc)]
    await message.answer("\n".join(lines))


async def _configure(
    message: Message,
    command: CommandObject,
    ctx: UserContext,
    report_settings: ReportSettings,
    kind: str,
) -> None:
    loc = ctx.locale
    arg = (command.args or "").strip().casefold()
    if arg in ("on", "yoq", "yoqish"):
        await report_settings.set_enabled(ctx, kind, True)
        await message.answer(t("reports.enabled", loc, kind=t(f"reports.kind_{kind}", loc)))
    elif arg in ("off", "ochir", "o'chirish"):
        await report_settings.set_enabled(ctx, kind, False)
        await message.answer(t("reports.disabled", loc, kind=t(f"reports.kind_{kind}", loc)))
    elif not arg:
        await message.answer(t("reports.usage", loc, cmd=kind))
    else:
        try:
            value = await report_settings.set_time(ctx, kind, arg)
        except ValidationFailed:
            await message.answer(t("reports.bad_time", loc, cmd=kind))
            return
        await report_settings.set_enabled(ctx, kind, True)
        await message.answer(
            t("reports.time_set", loc, kind=t(f"reports.kind_{kind}", loc), time=value)
        )


async def cmd_morning(
    message: Message, command: CommandObject, user_ctx: UserContext, report_settings: ReportSettings
) -> None:
    await _configure(message, command, user_ctx, report_settings, "morning")


async def cmd_evening(
    message: Message, command: CommandObject, user_ctx: UserContext, report_settings: ReportSettings
) -> None:
    await _configure(message, command, user_ctx, report_settings, "evening")


def build_router() -> Router:
    router = Router(name="reports")
    router.message.register(cmd_reports, Command("reports"))
    router.message.register(cmd_morning, Command("morning"))
    router.message.register(cmd_evening, Command("evening"))
    return router
