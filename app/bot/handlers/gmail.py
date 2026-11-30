"""/gmail handleri: connect | code <manzil> | status | digest | sync | disconnect.

`/gmail code` xabari (OAuth kodi bor manzil) servisni chaqirishdan OLDIN o'chiriladi; o'chirib
bo'lmasa egasiga ogohlantirish beriladi. Kod hech qayerda log'ga yozilmaydi.
"""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.bot.i18n import t
from app.bot.services.gmail_flow import GmailFlow
from app.core.context import UserContext

log = logging.getLogger(__name__)


async def _delete_secret_message(message: Message) -> bool:
    try:
        # VERIFY: private chatda foydalanuvchi xabarini o'chirish real Telegram'da sinalmagan
        await message.delete()
    except Exception as exc:  # TelegramBadRequest/Forbidden va h.k.: faqat tur log'ga
        log.warning(
            "gmail_code_delete_failed",
            extra={"event": "gmail.code_delete_fail", "error_type": type(exc).__name__},
        )
        return False
    return True


async def cmd_gmail(
    message: Message, command: CommandObject, user_ctx: UserContext, gmail_flow: GmailFlow
) -> None:
    loc = user_ctx.locale
    parts = (command.args or "").split(maxsplit=1)
    sub = parts[0].casefold() if parts else ""
    if sub == "code":
        # Avval o'chiramiz (kod/manzil chatda qolmasin), keyin ishlaymiz.
        deleted = await _delete_secret_message(message)
        pasted = parts[1].strip() if len(parts) > 1 else ""
        if not gmail_flow.configured:
            await message.answer(t("gmail.not_configured", loc))
            return
        if not pasted:
            await message.answer(t("gmail.code_usage", loc))
            return
        result = await gmail_flow.finish(user_ctx, pasted)
        await message.answer(
            result if deleted else f"{t('gmail.code_delete_failed', loc)}\n{result}"
        )
        return
    if sub == "connect":
        await message.answer(await gmail_flow.connect(user_ctx))
    elif sub == "status":
        await message.answer(await gmail_flow.status(user_ctx))
    elif sub == "digest":
        await message.answer(await gmail_flow.digest(user_ctx))
    elif sub == "sync":
        await message.answer(await gmail_flow.sync(user_ctx))
    elif sub == "disconnect":
        reply = await gmail_flow.ask_disconnect(user_ctx)
        await message.answer(reply.text, reply_markup=reply.markup)
    elif not gmail_flow.configured:
        await message.answer(t("gmail.not_configured", loc))
    else:
        await message.answer(t("gmail.usage", loc))


def build_router() -> Router:
    router = Router(name="gmail")
    router.message.register(cmd_gmail, Command("gmail"))
    return router
