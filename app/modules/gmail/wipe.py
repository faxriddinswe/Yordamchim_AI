"""`/wipe gmail`: email_items + sinx metama'lumoti + LLM keshidagi email xulosalari.

Token (akkaunt) bu yerda O'CHIRILMAYDI: akkauntni uzish `GmailService.disconnect` orqali, alohida
tasdiq bilan (bot-ux). Sabab: `/wipe all` tasodifan Gmail ulanishini ham uzib qo'ymasin.

`register_repository_wipe` GMAIL_ENABLED=false bo'lganda ham ishlaydi (servis kerak emas): Gmail
o'chirilgach `email_items` qolib ketmasin (P34-L8).
`app/wiring.py` uni HAR DOIM ro'yxatga olishi kerak.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.wipe import WipeRegistry
from app.modules.gmail.repository import EmailRepository
from app.modules.gmail.service import GmailService

WIPE_NAME = "gmail"


def register_wipe(registry: WipeRegistry, service: GmailService) -> None:
    registry.register(WIPE_NAME, service.wipe_items)


def register_repository_wipe(
    registry: WipeRegistry, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    """Servissiz (Gmail o'chiq) ham: `email_items`, sinx holati, email LLM keshi."""
    registry.register(WIPE_NAME, EmailRepository(session_factory).wipe)
