"""pending_actions ustida yupqa servis (handlerlar repository bilan to'g'ridan ishlamaydi)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import UnitOfWork
from app.core.repositories import ClaimedAction, PendingActionRepository


class PendingStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], clock: Clock) -> None:
        self._factory = session_factory
        self._clock = clock

    async def create(
        self, user_id: int, kind: str, payload: Any, *, ttl: timedelta | None = None
    ) -> str:
        async with UnitOfWork(self._factory) as uow:
            repo = PendingActionRepository(uow.session, self._clock)
            if ttl is None:
                return await repo.create(user_id, kind, payload)
            return await repo.create(user_id, kind, payload, ttl=ttl)

    async def claim(self, user_id: int, pending_id: str) -> ClaimedAction | None:
        """Bir martalik, atomik: ikkinchi chaqiruv, begona user, muddati o'tgani -> None."""
        async with UnitOfWork(self._factory) as uow:
            return await PendingActionRepository(uow.session, self._clock).claim(
                user_id, pending_id
            )
