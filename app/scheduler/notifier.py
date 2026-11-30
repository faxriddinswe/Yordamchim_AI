"""Telegram'ga chiquvchi xabarlar porti (adapter: `telegram_notifier.py`; testda fake)."""

from __future__ import annotations

from typing import Protocol


class TextSender(Protocol):
    async def send_text(self, telegram_user_id: int, text: str) -> int | None:
        """Oddiy matn (parse_mode yo'q). Telegram message_id (bo'lsa) qaytaradi.
        Xatoda istisno ko'taradi (scheduler retry qiladi)."""
        ...
