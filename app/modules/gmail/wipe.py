"""`/wipe gmail`: email_items + sinx metama'lumoti.

Token (akkaunt) bu yerda O'CHIRILMAYDI: akkauntni uzish `GmailService.disconnect` orqali, alohida
tasdiq bilan (bot-ux). Sabab: `/wipe all` tasodifan Gmail ulanishini ham uzib qo'ymasin.
"""

from __future__ import annotations

from app.core.wipe import WipeRegistry
from app.modules.gmail.service import GmailService

WIPE_NAME = "gmail"


def register_wipe(registry: WipeRegistry, service: GmailService) -> None:
    registry.register(WIPE_NAME, service.wipe_items)
