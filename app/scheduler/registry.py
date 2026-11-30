"""Job turi -> handler registri (`register_job_kind`)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime

from app.core.errors import ValidationFailed


@dataclass(frozen=True, slots=True)
class JobContext:
    job_id: int
    user_id: int
    kind: str
    ref_id: str
    scheduled_for: datetime  # UTC; bajarilishi kerak bo'lgan vaqt
    now: datetime  # UTC; claim vaqti
    attempt: int  # 1 dan boshlanadi

    @property
    def late_seconds(self) -> float:
        return max(0.0, (self.now - self.scheduled_for).total_seconds())


JobHandler = Callable[[JobContext], Awaitable[None]]


@dataclass(slots=True)
class JobKind:
    kind: str
    handler: JobHandler
    lease_seconds: int = 120
    max_attempts: int = 3
    concurrency: int = 1  # kind bo'yicha bir vaqtda (ADR-0001 qoida 6; monitoring 5, LLM 1)
    semaphore: asyncio.Semaphore = field(init=False)

    def __post_init__(self) -> None:
        if self.lease_seconds < 10 or self.max_attempts < 1 or self.concurrency < 1:
            raise ValidationFailed("noto'g'ri JobKind parametrlari")
        self.semaphore = asyncio.Semaphore(self.concurrency)

    @property
    def timeout_seconds(self) -> float:
        return self.lease_seconds - 5.0  # lease tugashidan oldin bekor qilinadi


class JobRegistry:
    def __init__(self) -> None:
        self._kinds: dict[str, JobKind] = {}

    def register(
        self,
        kind: str,
        handler: JobHandler,
        *,
        lease_seconds: int = 120,
        max_attempts: int = 3,
        concurrency: int = 1,
    ) -> None:
        if kind in self._kinds:
            raise ValidationFailed(f"job turi allaqachon ro'yxatdan o'tgan: {kind}")
        self._kinds[kind] = JobKind(kind, handler, lease_seconds, max_attempts, concurrency)

    def get(self, kind: str) -> JobKind | None:
        return self._kinds.get(kind)

    @property
    def kinds(self) -> list[str]:
        return sorted(self._kinds)
