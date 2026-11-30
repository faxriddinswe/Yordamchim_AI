"""Moliya testlari uchun umumiy yordamchilar."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.core.clock import FixedClock
from app.core.context import UserContext
from app.modules.finance.service import FinanceService
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.sched_helpers import FakeLLM, FakeNotifier, make_ctx, utc

Factory = async_sessionmaker[AsyncSession]


@dataclass
class PhotoNotifier(FakeNotifier):
    photos: list[tuple[int, bytes, str]] = field(default_factory=list)

    async def send_photo(self, telegram_user_id: int, photo: bytes, caption: str) -> int | None:
        self.photos.append((telegram_user_id, photo, caption))
        return 1


@dataclass
class Env:
    svc: FinanceService
    ctx: UserContext
    clock: FixedClock
    sender: PhotoNotifier
    factory: Factory


async def make_env(
    factory: Factory, clock: FixedClock, llm: FakeLLM | None = None, telegram_id: int = 42
) -> Env:
    ctx = await make_ctx(factory, clock, telegram_id=telegram_id)
    sender = PhotoNotifier()
    return Env(FinanceService(factory, clock, llm, sender), ctx, clock, sender, factory)


def at(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> datetime:
    return utc(y, mo, d, h, mi, s)
