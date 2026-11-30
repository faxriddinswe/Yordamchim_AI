"""`/wipe`: hisobot sozlamalarini defaultga qaytaradi (joblar o'chirilmaydi, qayta tuziladi)."""

from __future__ import annotations

from app.core.wipe import WipeRegistry
from app.modules.reports.settings import ReportSettings

WIPE_NAME = "reports"


def register_wipe(registry: WipeRegistry, report_settings: ReportSettings) -> None:
    registry.register(WIPE_NAME, report_settings.reset)
