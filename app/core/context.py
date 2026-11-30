"""UserContext: service'lar user_id/tz/locale bilan ishlaydi (multi-user tayyorlik)."""

from __future__ import annotations

from dataclasses import dataclass
from zoneinfo import ZoneInfo


@dataclass(frozen=True, slots=True)
class UserContext:
    user_id: int
    telegram_user_id: int
    tz: ZoneInfo
    locale: str = "uz"
