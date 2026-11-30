"""Noma'lum buyruqlar uchun yumshoq javob. Oxirgi ulanadi (boshqa routerlardan keyin)."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import Message

from app.bot.i18n import t


async def unknown_command(message: Message) -> None:
    await message.answer(t("error.unknown_command"))


async def unsupported_content(message: Message) -> None:
    await message.answer(t("error.unsupported"))


def build_router() -> Router:
    router = Router(name="fallback")
    router.message.register(unknown_command, F.text.startswith("/"))
    # matn bo'lmagan kontent (rasm, stiker, ...): feature routerlari (ovoz va h.k.) oldinroq ulanadi
    router.message.register(unsupported_content, ~F.text)
    return router
