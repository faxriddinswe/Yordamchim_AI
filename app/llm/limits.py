"""Owner uchun oddiy sliding-window rate-limit (SECURITY.md DoS qatori: 20 LLM chaqiruv/daqiqa)."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta

from app.core.clock import Clock
from app.llm.errors import LLMRateLimited


class SlidingWindowLimiter:
    """Xotirada; jarayon qayta ishga tushsa nollanadi (byudjet hard cap baribir DB'da)."""

    def __init__(
        self, clock: Clock, *, max_calls: int = 20, window: timedelta = timedelta(minutes=1)
    ):
        self._clock = clock
        self._max = max_calls
        self._window = window
        self._hits: deque[datetime] = deque()

    def acquire(self) -> None:
        """Limit oshgan bo'lsa `LLMRateLimited`. Sinxron (await'siz) chaqiriladi."""
        now = self._clock.now_utc()
        while self._hits and now - self._hits[0] >= self._window:
            self._hits.popleft()
        if len(self._hits) >= self._max:
            raise LLMRateLimited("LLM so'rovlar tezligi limiti oshdi, keyinroq urinib ko'ring")
        self._hits.append(now)
