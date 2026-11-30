"""Egasiga xato/holat alertlari (ARCHITECTURE 8: bir xil xato 30 daqiqada 1 marta).

Xabar mazmuni: faqat meta (modul, kod, id). Foydalanuvchi matni, summa, sir YO'Q.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Protocol

from app.core.clock import Clock

log = logging.getLogger(__name__)

DEFAULT_COOLDOWN = timedelta(minutes=30)
MAX_MESSAGE_LEN = 500
_MAX_KEYS = 256

SendFn = Callable[[str], Awaitable[None]]


class OwnerNotifier(Protocol):
    async def notify_owner(self, key: str, message: str, *, force: bool = False) -> bool:
        """Yuborilsa True; cooldown ichida yoki xato bo'lsa False. Istisno ko'tarmaydi."""
        ...


class Alerter:
    """`key` bo'yicha rate-limit (jarayon xotirasida; restartdan keyin qayta yuborish mumkin)."""

    def __init__(
        self, send: SendFn, clock: Clock, *, cooldown: timedelta = DEFAULT_COOLDOWN
    ) -> None:
        self._send = send
        self._clock = clock
        self._cooldown = cooldown
        self._last: dict[str, datetime] = {}

    async def notify_owner(self, key: str, message: str, *, force: bool = False) -> bool:
        now = self._clock.now_utc()
        last = self._last.get(key)
        if not force and last is not None and now - last < self._cooldown:
            return False
        if len(self._last) >= _MAX_KEYS:
            self._prune(now)
        try:
            await self._send(message[:MAX_MESSAGE_LEN])
        except Exception as exc:
            # Mazmunsiz: faqat tur. Xatoda cooldown o'rnatilmaydi (keyingi safar qayta uriniladi).
            log.warning(
                "alert_send_failed", extra={"event": "alert.fail", "error_type": type(exc).__name__}
            )
            return False
        self._last[key] = now
        return True

    def _prune(self, now: datetime) -> None:
        stale = [k for k, v in self._last.items() if now - v >= self._cooldown]
        for k in stale:
            del self._last[k]
        if len(self._last) >= _MAX_KEYS:
            self._last.clear()


class NullAlerter:
    """Alert kanali yo'q (testlar, bot ishga tushmagan)."""

    async def notify_owner(self, key: str, message: str, *, force: bool = False) -> bool:
        return False
