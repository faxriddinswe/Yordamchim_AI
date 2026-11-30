"""`/wipe` uchun umumiy registry. Har modul o'z tozalash funksiyasini ro'yxatdan o'tkazadi.

Oqim (bot-ux): tugma + "WIPE" so'zi tasdig'i -> (devops) avtomatik backup -> `registry.wipe(...)`
-> audit_log("wipe") faqat meta. Registry hech narsani logga yozmaydi (mazmun yo'q).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock, SystemClock
from app.core.db import session_scope, wal_checkpoint_truncate
from app.core.errors import ValidationFailed
from app.core.models import PendingAction
from app.core.repositories import AuditRepository

log = logging.getLogger(__name__)

WipeFn = Callable[[int], Awaitable[int]]
"""`async def fn(user_id) -> o'chirilgan qatorlar soni`. Idempotent bo'lishi shart."""


@dataclass(frozen=True, slots=True)
class WipeReport:
    deleted: dict[str, int] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)  # nom -> istisno TURI (matn emas)
    audited: bool = False  # audit_log yozuvlari registry tomonidan yozildimi

    @property
    def ok(self) -> bool:
        return not self.failed


class WipeRegistry:
    def __init__(self) -> None:
        self._fns: dict[str, WipeFn] = {}
        self._factory: async_sessionmaker[AsyncSession] | None = None
        self._clock: Clock = SystemClock()

    def configure_audit(
        self, session_factory: async_sessionmaker[AsyncSession], clock: Clock | None = None
    ) -> None:
        """Audit + WAL checkpoint yoqiladi: har `wipe()` modul boshiga bitta `audit_log` yozuvi
        (action="wipe", entity=modul nomi, entity_id="ok"|"failed"; mazmunsiz) yozadi."""
        self._factory = session_factory
        if clock is not None:
            self._clock = clock

    async def _audit(self, user_id: int, deleted: dict[str, int], failed: dict[str, str]) -> bool:
        if self._factory is None:
            return False
        try:
            async with session_scope(self._factory) as s:
                repo = AuditRepository(s, self._clock)
                for name in deleted:
                    await repo.add(user_id, "wipe", entity=name, entity_id="ok")
                for name in failed:
                    await repo.add(user_id, "wipe", entity=name, entity_id="failed")
        except Exception as exc:  # audit xatosi wipe natijasini yo'qotmasin
            log.error("wipe_audit_failed", extra={"exc_type": type(exc).__name__})
            return False
        return True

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
        audited = await self._audit(user_id, deleted, failed)
        if self._factory is not None:
            await wal_checkpoint_truncate(self._factory)
        return WipeReport(deleted=deleted, failed=failed, audited=audited)


class Clearable(Protocol):
    async def clear(self) -> int: ...


def register_core_wipe(
    registry: WipeRegistry,
    session_factory: async_sessionmaker[AsyncSession],
    llm_cache: Clearable,
) -> None:
    """Core jadvallar: `pending_actions`, `llm_cache`.

    `llm_usage` ATAYLAB yo'q: u narx hisobi va byudjet qo'riqchisi (oylik sarf) manbai; o'chirilsa
    sarf nolga tushib byudjet limiti aylanib o'tiladi. Unda mazmun yo'q (faqat token/narx/model),
    shuning uchun maxfiylik xavfi ham yo'q. `audit_log` ham qoladi (wipe izi).
    """

    async def _pending(user_id: int) -> int:
        async with session_scope(session_factory) as s:
            res = await s.execute(delete(PendingAction).where(PendingAction.user_id == user_id))
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def _llm_cache(_user_id: int) -> int:
        # llm_cache user-scoped emas (bitta owner): hammasi tozalanadi
        return await llm_cache.clear()

    registry.register("pending_actions", _pending)
    registry.register("llm_cache", _llm_cache)
