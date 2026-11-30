"""Owner-whitelist middleware.

Faqat OWNER_TELEGRAM_ID (raqamli ID) o'tadi. Username, ism kabi o'zgaruvchan
identifikatorlarga ishonilmaydi. Begonalar jimgina e'tiborsiz (javob yo'q), log'da faqat
meta: update_id, update turi, from_user.id'ning qisqa HMAC hash'i (xom ID emas).
Faqat private chat qabul qilinadi. Xabar mazmuni log'ga TUSHMAYDI.
Fail-closed: from_user aniqlanmasa update tashlanadi.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import Chat, TelegramObject, Update, User

from app.core.context import UserContext

log = logging.getLogger(__name__)

Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]

_DROP_LOG_INTERVAL = 60.0  # begona update'lar log'i: daqiqada 1 ta jamlangan yozuv


def derive_hash_key(encryption_key: str) -> bytes:
    """Begona ID hash'i uchun alohida kalit (Fernet kaliti to'g'ridan-to'g'ri ishlatilmaydi)."""
    return hashlib.sha256(b"user-id-hash:v1:" + encryption_key.encode()).digest()


def hash_user_id(user_id: int, key: bytes) -> str:
    """Qisqa (12 hex) HMAC-SHA256; xom Telegram ID log'ga tushmaydi."""
    return hmac.new(key, str(user_id).encode(), hashlib.sha256).hexdigest()[:12]


class OwnerOnlyMiddleware(BaseMiddleware):
    """`dp.update.outer_middleware` sifatida ulanadi (aiogram UserContextMiddleware'idan keyin)."""

    def __init__(
        self,
        owner_telegram_id: int,
        user_context: UserContext | None = None,
        *,
        hash_key: bytes | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._owner_id = owner_telegram_id
        self._ctx = user_context
        # kalit berilmasa jarayon umri uchun tasodifiy (hash'lar faqat shu jarayonda mos keladi)
        self._hash_key = hash_key if hash_key is not None else secrets.token_bytes(32)
        self._clock = clock
        self._last_drop_log: float | None = None
        self._suppressed = 0

    def _log_drop(self, event: TelegramObject, reason: str, from_user: User | None) -> None:
        now = self._clock()
        if self._last_drop_log is not None and now - self._last_drop_log < _DROP_LOG_INTERVAL:
            self._suppressed += 1
            return
        self._last_drop_log = now
        suppressed, self._suppressed = self._suppressed, 0
        log.warning(
            "update_dropped",
            extra={
                "event": "owner_guard.drop",
                "reason": reason,
                "update_id": event.update_id if isinstance(event, Update) else None,
                "update_type": event.event_type if isinstance(event, Update) else None,
                "user_hash": (
                    hash_user_id(from_user.id, self._hash_key) if from_user is not None else None
                ),
                "suppressed": suppressed,
            },
        )

    def set_user_context(self, ctx: UserContext) -> None:
        self._ctx = ctx

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        from_user: User | None = data.get("event_from_user")
        if from_user is None or from_user.id != self._owner_id:
            self._log_drop(event, "not_owner", from_user)
            return None
        chat: Chat | None = data.get("event_chat")
        if chat is None or chat.type != "private":
            # Guruh/kanal/chat'siz update'lar: jimgina tashlanadi, mazmunsiz log (fail-closed).
            self._log_drop(event, "not_private", None)
            return None
        if self._ctx is not None:
            data["user_ctx"] = self._ctx
        return await handler(event, data)
