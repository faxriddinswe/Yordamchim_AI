"""Kichik JSON GET klienti: timeout (connect 5s, read 20s) + retry (3 marta, exponential backoff
+ jitter; faqat idempotent GET va 429/5xx/timeout/ulanish xatosi) — ARCHITECTURE 3.6.

Hozircha faqat reports (Open-Meteo) ishlatadi. `# NOTE:` boshqa modullar (gmail, github,
monitoring) uchun umumiy `app/core/http.py` ga ko'tarish backend-core'ning qarori.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol

import aiohttp

from app.core.errors import ExternalServiceError

log = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_ATTEMPTS = 3
BASE_DELAY = 0.5
MAX_BODY_BYTES = 256 * 1024


class JsonFetcher(Protocol):
    async def get_json(self, url: str, params: Mapping[str, str]) -> Any: ...


class RetryableHttpError(Exception):
    """Ichki: qayta urinishga loyiq xato."""


Sleep = Callable[[float], Awaitable[None]]


class AiohttpJsonFetcher:
    def __init__(self, *, sleep: Sleep = asyncio.sleep) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._sleep = sleep

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30, sock_connect=5, sock_read=20),
                headers={"User-Agent": "yordamchim-bot/1.0"},
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def _once(self, url: str, params: Mapping[str, str]) -> Any:
        try:
            async with self._get_session().get(url, params=params) as resp:
                if resp.status in RETRY_STATUSES:
                    raise RetryableHttpError(f"status {resp.status}")
                if resp.status != 200:
                    raise ExternalServiceError(f"HTTP {resp.status}")
                raw = await resp.read()
                if len(raw) > MAX_BODY_BYTES:
                    raise ExternalServiceError("javob juda katta")
                try:
                    return json.loads(raw)
                except ValueError:
                    raise ExternalServiceError("javob JSON emas") from None
        except (TimeoutError, aiohttp.ClientError) as exc:
            raise RetryableHttpError(type(exc).__name__) from None

    async def get_json(self, url: str, params: Mapping[str, str]) -> Any:
        last = "unknown"
        for attempt in range(MAX_ATTEMPTS):
            try:
                return await self._once(url, params)
            except RetryableHttpError as exc:
                last = str(exc)
                if attempt == MAX_ATTEMPTS - 1:
                    break
                jitter = secrets.randbelow(250) / 1000
                await self._sleep(BASE_DELAY * 2**attempt + jitter)
        raise ExternalServiceError(f"so'rov muvaffaqiyatsiz ({last})")
