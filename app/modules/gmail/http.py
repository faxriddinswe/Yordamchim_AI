"""HTTP transport (aiohttp) + retry/backoff. Timeout: connect 5s, read 20s (ARCHITECTURE 3.6).

Xatolarda javob matni/URL parametrlari (token, so'rov) YOZILMAYDI: faqat status va tur.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import aiohttp

MAX_BODY_BYTES = 4 * 1024 * 1024
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
RATE_REASONS = frozenset({"ratelimitexceeded", "userratelimitexceeded", "quotaexceeded"})
MAX_ATTEMPTS = 4
BASE_DELAY = 0.5
MAX_DELAY = 30.0

Sleep = Callable[[float], Awaitable[None]]


class TransportError(Exception):
    """Tarmoq/timeout xatosi (matn yo'q, faqat tur)."""


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    data: Any = None
    headers: Mapping[str, str] = field(default_factory=dict)


class Transport(Protocol):
    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        form: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse: ...

    async def close(self) -> None: ...


class AiohttpTransport:
    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None

    def _get(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30, sock_connect=5, sock_read=20),
                headers={"User-Agent": "yordamchim-bot/1.0"},
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        form: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        try:
            async with self._get().request(
                method, url, params=params, data=form, headers=headers
            ) as resp:
                buf = bytearray()
                async for chunk in resp.content.iter_chunked(65536):
                    buf.extend(chunk)
                    if len(buf) > MAX_BODY_BYTES:
                        raise TransportError("body_too_large")
                raw = bytes(buf)
                data: Any = None
                if raw:
                    try:
                        data = json.loads(raw)
                    except ValueError:
                        data = None
                return HttpResponse(
                    resp.status, data, {k.lower(): v for k, v in resp.headers.items()}
                )
        except (TimeoutError, aiohttp.ClientError) as exc:
            raise TransportError(type(exc).__name__) from None


def _reason(resp: HttpResponse) -> str:
    """Google xato 'reason' (kichik harf), masalan rateLimitExceeded; topilmasa ''."""
    data = resp.data
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            errs = err.get("errors")
            if isinstance(errs, list) and errs and isinstance(errs[0], dict):
                return str(errs[0].get("reason", "")).lower()
    return ""


def is_retryable(resp: HttpResponse) -> bool:
    if resp.status in RETRY_STATUSES:
        return True
    return resp.status == 403 and _reason(resp) in RATE_REASONS


def retry_delay(attempt: int, resp: HttpResponse | None, rng: random.Random | None = None) -> float:
    """Exponential backoff + jitter; `Retry-After` (soniya) hurmat qilinadi (<= MAX_DELAY)."""
    if resp is not None:
        ra = resp.headers.get("retry-after")
        if ra is not None:
            try:
                return min(MAX_DELAY, max(0.0, float(ra)))
            except ValueError:
                pass
    r = rng or random
    return float(min(MAX_DELAY, BASE_DELAY * (2**attempt) + r.uniform(0, BASE_DELAY)))


async def send_with_retry(
    transport: Transport,
    method: str,
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    form: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    sleep: Sleep = asyncio.sleep,
    attempts: int = MAX_ATTEMPTS,
) -> HttpResponse:
    """Oxirgi urinishdagi javobni qaytaradi (status ham retryable bo'lsa) yoki
    `TransportError` ko'taradi. Faqat idempotent chaqiruvlar uchun (GET, token refresh)."""
    last: HttpResponse | None = None
    for attempt in range(attempts):
        try:
            resp = await transport.request(method, url, params=params, form=form, headers=headers)
        except TransportError:
            if attempt == attempts - 1:
                raise
            await sleep(retry_delay(attempt, None))
            continue
        if not is_retryable(resp):
            return resp
        last = resp
        if attempt < attempts - 1:
            await sleep(retry_delay(attempt, resp))
    if last is None:  # mumkin emas: attempts >= 1
        raise TransportError("no_response")
    return last
