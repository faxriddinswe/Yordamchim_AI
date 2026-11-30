"""/wipe handleri: faqat servis chaqiruvi."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.bot.services.wipe_flow import CODE_RE, WipeFlow
from app.core.context import UserContext


async def cmd_wipe(
    message: Message, command: CommandObject, user_ctx: UserContext, wipe_flow: WipeFlow
) -> None:
    reply = await wipe_flow.start(user_ctx, command.args or "")
    await message.answer(reply.text, reply_markup=reply.markup)


async def on_wipe_code(message: Message, user_ctx: UserContext, wipe_flow: WipeFlow) -> None:
    code = wipe_flow.match_code(message.text or "")
    if code is None:
        raise SkipHandler
    await message.answer(await wipe_flow.confirm_code(user_ctx, code))


def build_router() -> Router:
    router = Router(name="wipe")
    router.message.register(cmd_wipe, Command("wipe"))
    router.message.register(on_wipe_code, F.text.regexp(CODE_RE.pattern))
    return router
