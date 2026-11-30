"""Backup holat fayli (RUNBOOK 7): backup servisi muvaffaqiyatdan keyin yozadi, bot FAQAT o'qiydi.

Fayl mazmuni mazmunsiz: {"v":1,"at":ISO-UTC,"sha256_of_age_file":hex}. Bot backup papkasini
ko'rmaydi (eng kam huquq): alohida `backup-status` volume bot'ga read-only ulanadi.
Fail-closed: fayl yo'q / buzuq / kelajakdagi vaqt -> MISSING; eskirgan -> STALE.
"""

from __future__ import annotations

import enum
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path

from app.core.alerts import OwnerNotifier
from app.core.clock import Clock
from app.core.errors import AppError

log = logging.getLogger(__name__)

_Hook = Callable[[], Awaitable[None]]
DEFAULT_MAX_AGE = timedelta(hours=26)
_FUTURE_TOLERANCE = timedelta(minutes=5)
_MAX_FILE_BYTES = 4096


class Freshness(enum.Enum):
    FRESH = "fresh"
    STALE = "stale"
    MISSING = "missing"


class BackupNotFresh(AppError):
    code = "backup_not_fresh"


class BackupStatus:
    def __init__(self, path: str | Path, *, max_age: timedelta = DEFAULT_MAX_AGE) -> None:
        self._path = Path(path)
        self._max_age = max_age

    def last_backup_at(self) -> datetime | None:
        try:
            if self._path.stat().st_size > _MAX_FILE_BYTES:
                return None
            data = json.loads(self._path.read_text(encoding="utf-8"))
            at = datetime.fromisoformat(str(data["at"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return at if at.tzinfo is not None else None

    def check(self, clock: Clock) -> Freshness:
        at = self.last_backup_at()
        if at is None:
            return Freshness.MISSING
        age = clock.now_utc() - at
        if age < -_FUTURE_TOLERANCE:
            return Freshness.MISSING
        return Freshness.FRESH if age <= self._max_age else Freshness.STALE

    def wipe_hook(self, clock: Clock) -> _Hook:
        """`WipeFlow(backup=...)` uchun: yangi bo'lmasa BackupNotFresh (wipe rad etiladi)."""

        async def hook() -> None:
            state = self.check(clock)
            if state is not Freshness.FRESH:
                log.warning(
                    "wipe_blocked_backup", extra={"event": "wipe.backup", "state": state.value}
                )
                raise BackupNotFresh(f"backup {state.value}")

        return hook

    async def alert_if_unhealthy(self, clock: Clock, alerts: OwnerNotifier) -> int:
        """Maintenance vazifasi: backup yangi bo'lmasa egasiga mazmunsiz xabar. Doim 0 qaytaradi."""
        state = self.check(clock)
        if state is Freshness.FRESH:
            return 0
        hours = int(self._max_age.total_seconds() // 3600)
        if state is Freshness.MISSING:
            msg = "Backup holati noma'lum (holat fayli yo'q yoki buzuq). "
        else:
            msg = f"Backup eskirgan (oxirgi muvaffaqiyatli backup {hours} soatdan eski). "
        msg += "Backup servisini tekshiring (RUNBOOK 7.2); /wipe backup yangilanguncha rad etiladi."
        await alerts.notify_owner("backup.stale", msg)
        return 0
