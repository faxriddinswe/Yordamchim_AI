"""Crash heartbeat (M2). Har tick'da `settings['app.heartbeat']` = {at, clean}.

Startda: oldingi yozuv `clean=False` bo'lsa (toza to'xtatilmagan) egasiga xabar. Toza to'xtatish
(`mark_clean_shutdown`) `clean=True` yozadi. SIGKILL/OOM/elektr o'chishi/SIGTERM (asyncio.run
handler'siz) `clean=False` qoldiradi -> restartda alert. Yozuv yo'q (birinchi ishga tushish) ->
alert yo'q.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import session_scope
from app.core.repositories import SettingsRepository
from app.core.tz import format_local

log = logging.getLogger(__name__)

HEARTBEAT_KEY = "app.heartbeat"


@dataclass(frozen=True, slots=True)
class CrashInfo:
    last_seen: datetime
    downtime_seconds: float


class HeartbeatStore:
    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], clock: Clock, user_id: int
    ) -> None:
        self._factory = session_factory
        self._clock = clock
        self._user_id = user_id

    async def _write(self, at: datetime, *, clean: bool) -> None:
        async with session_scope(self._factory) as s:
            await SettingsRepository(s, self._clock).set(
                self._user_id, HEARTBEAT_KEY, {"at": at.isoformat(), "clean": clean}
            )

    async def beat(self, now: datetime) -> None:
        await self._write(now, clean=False)

    async def mark_clean_shutdown(self) -> None:
        await self._write(self._clock.now_utc(), clean=True)

    async def startup_check(self) -> CrashInfo | None:
        """Oldingi sessiya toza tugamagan bo'lsa CrashInfo; keyin yangi sessiyani boshlaydi."""
        now = self._clock.now_utc()
        async with session_scope(self._factory) as s:
            prev: Any = await SettingsRepository(s, self._clock).get(self._user_id, HEARTBEAT_KEY)
        await self._write(now, clean=False)
        if not isinstance(prev, dict) or prev.get("clean", True):
            return None
        try:
            last = datetime.fromisoformat(str(prev["at"]))
        except (KeyError, ValueError):
            return None
        if last.tzinfo is None:
            return None
        return CrashInfo(last_seen=last, downtime_seconds=max(0.0, (now - last).total_seconds()))


def format_restart_message(info: CrashInfo, tz: ZoneInfo) -> str:
    minutes = int(info.downtime_seconds // 60)
    return (
        "Bot qayta ishga tushdi (oldingi sessiya toza to'xtamagan).\n"
        f"Oxirgi faollik: {format_local(info.last_seen, tz)} ({minutes} daqiqa oldin)."
    )
