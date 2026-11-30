"""Kontent-xesh kesh (`llm_cache`). Kalit: sha256(task | prompt_version | model | canonical_input).

Javob faqat sxemadan o'tgan JSON. Kirish matni saqlanmaydi (faqat xesh).
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import session_scope
from app.core.models import LlmCache
from app.core.repositories import dialect_insert


def canonical_json(payload: BaseModel) -> str:
    return json.dumps(
        payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def cache_key(task: str, prompt_version: str, model: str, payload: BaseModel) -> str:
    raw = "|".join((task, prompt_version, model, canonical_json(payload)))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class LLMCacheStore:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        ttl: timedelta,
    ) -> None:
        self._sf = session_factory
        self._clock = clock
        self._ttl = ttl

    async def get(self, key: str) -> Any | None:
        now = self._clock.now_utc()
        async with session_scope(self._sf) as s:
            row = (
                await s.execute(
                    select(LlmCache.response).where(LlmCache.key == key, LlmCache.expires_at > now)
                )
            ).first()
            if row is None:
                return None
            await s.execute(
                update(LlmCache).where(LlmCache.key == key).values(hits=LlmCache.hits + 1)
            )
            return row[0]

    async def put(
        self, key: str, *, task: str, prompt_version: str, model: str, response: Any
    ) -> None:
        now = self._clock.now_utc()
        values = {
            "task": task,
            "prompt_version": prompt_version,
            "model": model,
            "response": response,
            "hits": 0,
            "created_at": now,
            "expires_at": now + self._ttl,
        }
        async with session_scope(self._sf) as s:
            stmt = dialect_insert(s, LlmCache.__table__).values(key=key, **values)
            await s.execute(stmt.on_conflict_do_update(index_elements=["key"], set_=values))

    async def purge_expired(self) -> int:
        """Retention job uchun."""
        async with session_scope(self._sf) as s:
            res = await s.execute(
                delete(LlmCache).where(LlmCache.expires_at <= self._clock.now_utc())
            )
            return int(getattr(res, "rowcount", 0) or 0)
