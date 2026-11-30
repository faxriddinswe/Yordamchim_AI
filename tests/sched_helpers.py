"""Scheduler/reminders/reports testlari uchun umumiy yordamchilar."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.db import session_scope
from app.core.repositories import UserRepository
from app.llm.client import T
from app.llm.errors import LLMError
from app.llm.types import TaskName
from app.modules.reminders.notifier import FireMessage
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def make_ctx(
    factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    *,
    tz: str = "Asia/Tashkent",
    telegram_id: int = 42,
) -> UserContext:
    async with session_scope(factory) as s:
        user = await UserRepository(s, clock).ensure(telegram_id, tz=tz, locale="uz")
    return UserContext(user.id, user.telegram_user_id, ZoneInfo(user.tz), user.locale)


def utc(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, s, tzinfo=UTC)


@dataclass
class FakeNotifier:
    """TextSender + ReminderNotifier."""

    reminders: list[FireMessage] = field(default_factory=list)
    texts: list[tuple[int, str]] = field(default_factory=list)
    fail_next: int = 0
    _mid: int = 1000

    async def send_reminder(self, msg: FireMessage) -> int | None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ConnectionError("telegram down")
        self.reminders.append(msg)
        self._mid += 1
        return self._mid

    async def send_text(self, telegram_user_id: int, text: str) -> int | None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ConnectionError("telegram down")
        self.texts.append((telegram_user_id, text))
        self._mid += 1
        return self._mid


class FakeAlerts:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def notify_owner(self, key: str, message: str, *, force: bool = False) -> bool:
        self.sent.append((key, message))
        return True


class FakeLLM:
    """LLMClient: tayyor javob yoki xato; chaqiruvlar soni."""

    def __init__(self, result: BaseModel | None = None, error: LLMError | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[TaskName, Any]] = []

    async def run(
        self,
        task: TaskName,
        payload: BaseModel,
        *,
        output: type[T],
        user_id: int,
        batch_size: int = 1,
    ) -> T:
        self.calls.append((task, payload))
        if self.error is not None:
            raise self.error
        assert isinstance(self.result, output)
        return self.result
