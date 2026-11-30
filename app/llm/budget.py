"""Oylik byudjet qo'riqchisi (ADR-0004, 4-bo'lim).

- spent >= 80% * budget: bir martalik "warn" bildirishnoma.
- spent >= budget: nomuhim tasklar `BudgetExceeded` (qoidaviy fallback), bir martalik "soft_cap".
- spent >= hard_cap: HAMMA tasklar (STT ham) to'xtaydi, bir martalik "hard_cap".
Bildirishnomalar oyiga bir marta, `settings` jadvalida saqlanadi (restartdan keyin takrorlanmaydi).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import session_scope
from app.core.repositories import SettingsRepository
from app.core.tz import to_local
from app.llm.errors import BudgetExceeded
from app.llm.tasks import TaskSpec
from app.llm.usage import UsageRecorder

logger = logging.getLogger(__name__)

BudgetEventKind = Literal["warn", "soft_cap", "hard_cap"]
WARN_FRACTION = Decimal("0.8")


@dataclass(frozen=True, slots=True)
class BudgetEvent:
    kind: BudgetEventKind
    user_id: int
    month: str  # "YYYY-MM" (Asia/Tashkent)
    spent_usd: Decimal
    limit_usd: Decimal  # tegishli chegara (warn: budget, soft_cap: budget, hard_cap: hard cap)


NotifyHook = Callable[[BudgetEvent], Awaitable[None]]


def usd_to_micros(usd: Decimal) -> int:
    return int(usd * 1_000_000)


class BudgetGuard:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        usage: UsageRecorder,
        *,
        monthly_budget_usd: Decimal,
        hard_cap_usd: Decimal,
        notify: NotifyHook | None = None,
    ) -> None:
        self._sf = session_factory
        self._clock = clock
        self._usage = usage
        self._budget = monthly_budget_usd
        self._hard = hard_cap_usd
        self._notify = notify
        self._lock = asyncio.Lock()
        self._reserve_lock = asyncio.Lock()
        self._reserved = 0  # parvozdagi (hali yozilmagan) chaqiruvlarning taxminiy narxi, mikro-$

    @property
    def reserved_micros(self) -> int:
        return self._reserved

    async def check(self, spec: TaskSpec, *, user_id: int, estimate_micros: int = 0) -> None:
        """Byudjet tugagan bo'lsa `BudgetExceeded`. Hech narsa yozmaydi.

        Parvozdagi rezervlar sarfga qo'shiladi. Qattiq limit: `spent + reserved + estimate`
        limitdan OSHMASLIGI shart (parallel chaqiruvlar hard cap'dan o'tolmaydi). Yumshoq
        (oylik byudjet): `spent + reserved >= budget` (bitta chaqiruv narxicha oshishi mumkin).
        """
        spent = await self._usage.month_spend_micros(user_id) + self._reserved
        if spent + estimate_micros > usd_to_micros(self._hard) or spent >= usd_to_micros(
            self._hard
        ):
            raise BudgetExceeded("LLM qattiq limiti (LLM_HARD_CAP_USD) tugagan", hard_cap=True)
        if not spec.critical and spent >= usd_to_micros(self._budget):
            raise BudgetExceeded("LLM oylik byudjeti tugagan (nomuhim task)", hard_cap=False)

    async def reserve(self, spec: TaskSpec, *, user_id: int, estimate_micros: int) -> int:
        """Atomik `check` + rezerv (ADR-0004 M-7). Qaytgan qiymat `release` ga beriladi.

        Provayder chaqiruvi oldidan chaqiriladi; chaqiruv tugagach (usage yozilgandan keyin,
        `finally` da) `release`. Rezervlash lock ostida, shuning uchun poyga yo'q."""
        async with self._reserve_lock:
            await self.check(spec, user_id=user_id, estimate_micros=estimate_micros)
            self._reserved += estimate_micros
        return estimate_micros

    def release(self, reserved_micros: int) -> None:
        self._reserved = max(0, self._reserved - reserved_micros)

    async def evaluate(self, user_id: int) -> None:
        """Sarfdan keyin chaqiriladi (STT ham): chegara kesilsa bir marta xabar beradi."""
        if self._notify is None:
            return
        spent = await self._usage.month_spend_micros(user_id)
        now = self._clock.now_utc()
        month = to_local(now).strftime("%Y-%m")
        spent_usd = Decimal(spent) / 1_000_000
        checks: list[tuple[BudgetEventKind, Decimal, bool]] = [
            ("warn", self._budget, spent >= usd_to_micros(self._budget * WARN_FRACTION)),
            ("soft_cap", self._budget, spent >= usd_to_micros(self._budget)),
            ("hard_cap", self._hard, spent >= usd_to_micros(self._hard)),
        ]
        async with self._lock:
            for kind, limit, crossed in checks:
                if not crossed:
                    continue
                key = f"llm_budget_notified.{month}.{kind}"
                async with session_scope(self._sf) as s:
                    if await SettingsRepository(s, self._clock).get(user_id, key, False):
                        continue
                try:
                    await self._notify(BudgetEvent(kind, user_id, month, spent_usd, limit))
                except Exception:
                    # xabar yetmadi: belgilamaymiz, keyingi chaqiruvda qayta uriniladi
                    logger.warning("budget notify hook failed", extra={"kind": kind})
                    continue
                async with session_scope(self._sf) as s:
                    await SettingsRepository(s, self._clock).set(user_id, key, True)
