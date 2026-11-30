"""Gmail ichki DTO'lari. Xat tanasi yo'q (snippet <= 500 belgi, faqat xotirada)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

Category = str  # "important" | "other" | "ignore"


@dataclass(frozen=True, slots=True)
class Profile:
    email: str
    history_id: str


@dataclass(frozen=True, slots=True)
class MessagePage:
    ids: list[str]
    next_page_token: str | None


@dataclass(frozen=True, slots=True)
class HistoryPage:
    message_ids: list[str]
    next_page_token: str | None
    history_id: str | None


@dataclass(frozen=True, slots=True)
class EmailMeta:
    message_id: str
    thread_id: str | None
    sender: str  # xom From (display name + manzil)
    subject: str
    snippet: str
    received_at: datetime  # UTC
    labels: frozenset[str] = frozenset()
    list_unsubscribe: bool = False
    list_id: bool = False
    bulk: bool = False  # Precedence: bulk/list/junk
    auth_pass: bool = False  # Authentication-Results: dkim/spf pass (# VERIFY)


@dataclass(frozen=True, slots=True)
class EmailEvent:
    """Muhim xat / ish e'loni hodisasi (jobs keyingi fazada `subscribe` qiladi).

    Tarkibda xat tanasi yo'q: faqat ID, sender, subject, qisqa xulosa, tasnif, belgi.
    Tana kerak bo'lsa `GmailService.read_body(user, message_id)` (saqlanmaydi).
    """

    user_id: int
    message_id: str
    sender: str
    subject: str
    summary: str
    category: Category
    tag: str | None  # job_alert | job_reply | None
    received_at: datetime
    auth_pass: bool = False
    labels: frozenset[str] = field(default_factory=frozenset)
