"""Owner-whitelist middleware.

Faqat OWNER_TELEGRAM_ID (raqamli ID) o'tadi. Username, ism kabi o'zgaruvchan
identifikatorlarga ishonilmaydi. Begonalar jimgina e'tiborsiz (javob yo'q), log'da faqat
meta: update_id, update turi, from_user.id. Xabar mazmuni log'ga TUSHMAYDI.
Fail-closed: from_user aniqlanmasa update tashlanadi.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update, User

from app.core.context import UserContext

log = logging.getLogger(__name__)

Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]


class OwnerOnlyMiddleware(BaseMiddleware):
    """`dp.update.outer_middleware` sifatida ulanadi (aiogram UserContextMiddleware'idan keyin)."""

    def __init__(self, owner_telegram_id: int, user_context: UserContext | None = None) -> None:
        self._owner_id = owner_telegram_id
        self._ctx = user_context

    def set_user_context(self, ctx: UserContext) -> None:
        self._ctx = ctx

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        from_user: User | None = data.get("event_from_user")
        if from_user is None or from_user.id != self._owner_id:
            log.warning(
                "update_dropped",
                extra={
                    "event": "owner_guard.drop",
                    "update_id": event.update_id if isinstance(event, Update) else None,
                    "update_type": event.event_type if isinstance(event, Update) else None,
                    "from_user_id": from_user.id if from_user is not None else None,
                },
            )
            return None
        if self._ctx is not None:
            data["user_ctx"] = self._ctx
        return await handler(event, data)
