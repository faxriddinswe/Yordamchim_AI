"""Kontent-xesh kesh (`llm_cache`). Kalit: HMAC-SHA256(salt, task | prompt_version | model |
canonical_input) (security L-6: tuz DB o'g'irlansa lug'at hujumini qiyinlashtiradi; tuz
`APP_ENCRYPTION_KEY` dan hosil qilinadi va DB'da emas). Per-call `<input>` delimiter kalitga
KIRMAYDI.

NOTE: kalit user_id'ni O'Z ICHIGA OLMAYDI (bitta egasi: kesh umumiy). Multi-user'ga o'tilsa,
kalitga (va llm_cache jadvaliga) user_id QO'SHILISHI SHART, aks holda foydalanuvchilar orasida
javoblar sizib o'tadi.

Javob faqat sxemadan o'tgan JSON. Kirish matni saqlanmaydi (faqat xesh).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import session_scope
from app.core.models import LlmCache
from app.core.repositories import dialect_insert


def canonical_json(payload: BaseModel | Mapping[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def derive_cache_salt(encryption_key: str) -> bytes:
    """`APP_ENCRYPTION_KEY` dan kesh kaliti tuzi (domen ajratilgan, kalitning o'zi chiqmaydi)."""
    return hmac.new(encryption_key.encode("utf-8"), b"llm-cache-key-v1", hashlib.sha256).digest()


def cache_key(
    task: str,
    prompt_version: str,
    model: str,
    payload: BaseModel | Mapping[str, Any],
    salt: bytes = b"",
) -> str:
    raw = "|".join((task, prompt_version, model, canonical_json(payload)))
    return hmac.new(salt, raw.encode("utf-8"), hashlib.sha256).hexdigest()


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
        """Retention: muddati o'tgan yozuvlarni o'chiradi (scheduler kuniga bir marta chaqiradi)."""
        async with session_scope(self._sf) as s:
            res = await s.execute(
                delete(LlmCache).where(LlmCache.expires_at <= self._clock.now_utc())
            )
            return int(getattr(res, "rowcount", 0) or 0)

    async def clear(self) -> int:
        """Hammasini o'chiradi (`/wipe` uchun)."""
        async with session_scope(self._sf) as s:
            res = await s.execute(delete(LlmCache))
            return int(getattr(res, "rowcount", 0) or 0)


async def purge_expired_llm_cache(
    session_factory: async_sessionmaker[AsyncSession], clock: Clock
) -> int:
    """Scheduler job uchun tayyor funksiya (TTL'ga bog'liq emas: `expires_at` bo'yicha)."""
    return await LLMCacheStore(session_factory, clock, timedelta(0)).purge_expired()
