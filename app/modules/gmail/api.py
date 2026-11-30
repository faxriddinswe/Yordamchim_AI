"""gmail modulining public interfeysi (boshqa modullar faqat shu orqali)."""

from app.modules.gmail.config import GmailSettings, load_gmail_settings
from app.modules.gmail.errors import (
    GmailError,
    NotConnected,
    OAuthFlowError,
    ReauthRequired,
    ScopeNotAllowed,
)
from app.modules.gmail.jobs import SYNC_KIND, ensure_gmail_jobs, register_gmail_jobs
from app.modules.gmail.sections import ImportantEmailsSection
from app.modules.gmail.service import (
    ConnectStart,
    DigestItem,
    DigestView,
    EmailHook,
    GmailService,
    GmailStatus,
)
from app.modules.gmail.types import EmailEvent
from app.modules.gmail.wipe import register_repository_wipe, register_wipe

__all__ = [
    "SYNC_KIND",
    "ConnectStart",
    "DigestItem",
    "DigestView",
    "EmailEvent",
    "EmailHook",
    "GmailError",
    "GmailService",
    "GmailSettings",
    "GmailStatus",
    "ImportantEmailsSection",
    "NotConnected",
    "OAuthFlowError",
    "ReauthRequired",
    "ScopeNotAllowed",
    "ensure_gmail_jobs",
    "load_gmail_settings",
    "register_gmail_jobs",
    "register_repository_wipe",
    "register_wipe",
]
