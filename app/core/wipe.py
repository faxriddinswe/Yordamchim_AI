"""`/wipe` uchun umumiy registry. Har modul o'z tozalash funksiyasini ro'yxatdan o'tkazadi.

Oqim (bot-ux): tugma + "WIPE" so'zi tasdig'i -> (devops) avtomatik backup -> `registry.wipe(...)`
-> audit_log("wipe") faqat meta. Registry hech narsani logga yozmaydi (mazmun yo'q).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field

from app.core.errors import ValidationFailed

log = logging.getLogger(__name__)

WipeFn = Callable[[int], Awaitable[int]]
"""`async def fn(user_id) -> o'chirilgan qatorlar soni`. Idempotent bo'lishi shart."""


@dataclass(frozen=True, slots=True)
class WipeReport:
    deleted: dict[str, int] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)  # nom -> istisno TURI (matn emas)

    @property
    def ok(self) -> bool:
        return not self.failed


class WipeRegistry:
    def __init__(self) -> None:
        self._fns: dict[str, WipeFn] = {}

    def register(self, name: str, fn: WipeFn) -> None:
        if not name or name in self._fns:
            raise ValidationFailed("wipe: nom bo'sh yoki allaqachon ro'yxatdan o'tgan")
        self._fns[name] = fn

    @property
    def names(self) -> list[str]:
        return sorted(self._fns)

    async def wipe(self, user_id: int, only: Iterable[str] | None = None) -> WipeReport:
        """`only=None` -> hammasi. Bitta modul xatosi qolganlarini to'xtatmaydi."""
        selected = self.names if only is None else list(dict.fromkeys(only))
        unknown = [n for n in selected if n not in self._fns]
        if unknown:
            raise ValidationFailed("wipe: noma'lum modul nomi")
        deleted: dict[str, int] = {}
        failed: dict[str, str] = {}
        for name in selected:
            try:
                deleted[name] = await self._fns[name](user_id)
            except Exception as exc:
                failed[name] = type(exc).__name__
                log.error(
                    "wipe_module_failed", extra={"wipe_module": name, "exc_type": failed[name]}
                )
        return WipeReport(deleted=deleted, failed=failed)
