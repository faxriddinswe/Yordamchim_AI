"""Global xato handler: foydalanuvchiga tushunarli o'zbekcha xabar, logda mazmunsiz."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import ErrorEvent

from app.bot.i18n import t
from app.core.errors import AppError, DatabaseError, ExternalServiceError, ValidationFailed

log = logging.getLogger(__name__)


def error_text_key(exc: BaseException) -> str:
    if isinstance(exc, ValidationFailed):
        return "error.validation"
    if isinstance(exc, ExternalServiceError):
        return "error.external"
    if isinstance(exc, DatabaseError):
        return "error.database"
    return "error.generic"


async def on_error(event: ErrorEvent) -> bool:
    exc = event.exception
    # Faqat tur va kod: xabar matni/foydalanuvchi kontenti/traceback argumentlari logga tushmaydi.
    log.error(
        "handler_error",
        extra={
            "event": "bot.error",
            "error_type": type(exc).__name__,
            "code": exc.code if isinstance(exc, AppError) else None,
            "update_id": event.update.update_id,
        },
    )
    text = t(error_text_key(exc))
    update = event.update
    try:
        if update.callback_query is not None:
            await update.callback_query.answer(text, show_alert=True)
        elif update.message is not None:
            await update.message.answer(text)
    except Exception as send_exc:  # javob yuborib bo'lmasa ham xato handler yiqilmasin
        log.warning(
            "error_reply_failed",
            extra={"event": "bot.error_reply_failed", "error_type": type(send_exc).__name__},
        )
    return True


def build_router() -> Router:
    router = Router(name="errors")
    router.errors.register(on_error)
    return router
