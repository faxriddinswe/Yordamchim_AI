"""Gmail kompozitsiyasi: `app/wiring.py::start_scheduler` shu funksiyani chaqiradi."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.alerts import OwnerNotifier
from app.core.clock import Clock
from app.core.config import Settings
from app.core.context import UserContext
from app.core.logging import register_secrets
from app.llm.client import LLMClient
from app.modules.gmail.config import GmailSettings, load_gmail_settings
from app.modules.gmail.crypto import TokenCipher
from app.modules.gmail.http import AiohttpTransport
from app.modules.gmail.jobs import ensure_gmail_jobs, register_gmail_jobs
from app.modules.gmail.oauth import OAuthClient
from app.modules.gmail.sections import ImportantEmailsSection
from app.modules.gmail.service import GmailService, derive_hash_salt
from app.modules.reports.providers import ReportBuilder
from app.scheduler.maintenance import Maintenance
from app.scheduler.notifier import TextSender
from app.scheduler.registry import JobRegistry
from app.scheduler.repository import JobRepository


def build_gmail_service(
    settings: Settings,
    gmail_settings: GmailSettings,
    session_factory: async_sessionmaker[AsyncSession],
    clock: Clock,
    *,
    llm: LLMClient | None,
    notifier: TextSender | None,
    alerts: OwnerNotifier | None,
) -> GmailService:
    key = settings.app_encryption_key.get_secret_value()
    client_id, client_secret = gmail_settings.client_credentials()  # ConfigError (fail-fast)
    transport = AiohttpTransport()
    # P34-L5: Gmail client secret va eski kalitlar log redaction'ga (core ularni bilmaydi)
    register_secrets([client_secret, *gmail_settings.old_encryption_keys()])
    return GmailService(
        gmail_settings,
        session_factory,
        clock,
        TokenCipher(key, gmail_settings.old_encryption_keys()),
        OAuthClient(transport, client_id, client_secret, clock),
        transport=transport,
        llm=llm,
        notifier=notifier,
        alerts=alerts,
        hash_salt=derive_hash_salt(key),
    )


async def attach_gmail(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    clock: Clock,
    ctx: UserContext,
    *,
    llm: LLMClient | None,
    notifier: TextSender,
    alerts: OwnerNotifier,
    registry: JobRegistry,
    jobs: JobRepository,
    builder: ReportBuilder,
    maintenance: Maintenance,
    gmail_settings: GmailSettings | None = None,
) -> GmailService | None:
    """`GMAIL_ENABLED=false` (standart) -> None (hech narsa ulanmaydi)."""
    gs = gmail_settings or load_gmail_settings()
    if not gs.enabled:
        return None
    service = build_gmail_service(
        settings, gs, session_factory, clock, llm=llm, notifier=notifier, alerts=alerts
    )
    register_gmail_jobs(registry, service, {ctx.user_id: ctx.telegram_user_id})
    await ensure_gmail_jobs(jobs, clock, ctx, gs.sync_interval_seconds)
    builder.register(ImportantEmailsSection(service))
    maintenance.register("gmail_items", service.purge_expired)
    await service.rotate_token_keys(ctx.user_id)  # P34-L4: eski kalit -> joriy kalit
    return service
