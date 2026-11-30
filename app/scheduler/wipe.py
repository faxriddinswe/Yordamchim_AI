"""`/wipe`: scheduler modulining ulanishi. Tizim joblari (maintenance.*) qoladi."""

from __future__ import annotations

from app.core.wipe import WipeRegistry
from app.scheduler.repository import JobRepository

WIPE_NAME = "scheduled_jobs"
USER_JOB_PREFIXES = ("reminders.",)
"""Egasi ma'lumotiga bog'langan job kindlari. `reports.*` bu yerda EMAS: ular hisobot modulining
`reports` wipe'ida defaultga qaytariladi (o'chirilsa hisobotlar restartgacha jim qolardi)."""


def register_wipe(registry: WipeRegistry, jobs: JobRepository) -> None:
    async def _wipe(user_id: int) -> int:
        return await jobs.delete_wipeable(user_id, USER_JOB_PREFIXES)

    registry.register(WIPE_NAME, _wipe)
