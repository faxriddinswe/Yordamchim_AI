"""Bot handler testlari uchun harness: haqiqiy DB + servislar, feed_update, Telegram mock."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import pytest
from aiogram import Dispatcher
from aiogram.types import BufferedInputFile, CallbackQuery, Chat, Message, Update, User
from app.bot.middlewares.owner_only import OwnerOnlyMiddleware
from app.bot.router import build_feature_routers, build_registry
from app.bot.services.confirmations import ConfirmationService
from app.bot.services.finance_flow import FinanceFlow
from app.bot.services.gmail_flow import GmailFlow
from app.bot.services.pending import PendingStore
from app.bot.services.reminder_flow import ReminderFlow
from app.bot.services.text_router import TextRouter
from app.bot.services.wipe_flow import BackupHook, WipeFlow
from app.core.clock import FixedClock
from app.core.context import UserContext
from app.core.health import HealthService
from app.core.wipe import WipeRegistry
from app.llm.client import LLMClient
from app.main import build_dispatcher
from app.modules.finance.api import FinanceService
from app.modules.gmail.service import GmailService
from app.modules.notes.service import NotesService
from app.modules.reminders.api import ReminderParser, ReminderService
from app.modules.reports.settings import ReportSettings
from app.scheduler.repository import JobRepository
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

OWNER = 42


@dataclass
class Sent:
    answers: list[tuple[str, Any]] = field(default_factory=list)  # (text, reply_markup)
    edits: list[tuple[str, Any]] = field(default_factory=list)
    toasts: list[str] = field(default_factory=list)
    markup_removed: int = 0
    photos: list[tuple[bytes, str | None]] = field(default_factory=list)
    documents: list[tuple[str | None, bytes, str | None]] = field(default_factory=list)
    deleted: int = 0
    delete_fails: bool = False

    @property
    def texts(self) -> list[str]:
        return [a[0] for a in self.answers]


@dataclass
class Harness:
    dp: Dispatcher
    bot: MagicMock
    sent: Sent
    ctx: UserContext
    reminders: ReminderService
    notes: NotesService
    registry: WipeRegistry
    pending: PendingStore
    clock: FixedClock
    finance: FinanceService | None = None
    alerts: list[tuple[int, str]] = field(default_factory=list)
    _next_id: int = 100

    def _mid(self) -> int:
        self._next_id += 1
        return self._next_id

    async def say(self, text: str, uid: int = OWNER) -> None:
        msg = Message(
            message_id=self._mid(),
            date=datetime(2026, 1, 1, tzinfo=UTC),
            chat=Chat(id=uid, type="private"),
            from_user=User(id=uid, is_bot=False, first_name="X"),
            text=text,
        )
        await self.dp.feed_update(self.bot, Update(update_id=self._mid(), message=msg))

    async def press(self, data: str, uid: int = OWNER) -> None:
        msg = Message(
            message_id=self._mid(),
            date=datetime(2026, 1, 1, tzinfo=UTC),
            chat=Chat(id=uid, type="private"),
            from_user=User(id=1000, is_bot=True, first_name="B"),
            text="x",
        )
        q = CallbackQuery(
            id="1",
            from_user=User(id=uid, is_bot=False, first_name="X"),
            chat_instance="c",
            message=msg,
            data=data,
        )
        await self.dp.feed_update(self.bot, Update(update_id=self._mid(), callback_query=q))


def install_telegram_mock(mp: pytest.MonkeyPatch, sent: Sent) -> None:
    async def answer(self: Message, text: str, **kw: Any) -> None:
        sent.answers.append((text, kw.get("reply_markup")))

    async def edit_text(self: Message, text: str, **kw: Any) -> None:
        sent.edits.append((text, kw.get("reply_markup")))

    async def edit_markup(self: Message, **kw: Any) -> None:
        sent.markup_removed += 1

    async def q_answer(self: CallbackQuery, text: str | None = None, **kw: Any) -> None:
        if text:
            sent.toasts.append(text)

    async def answer_photo(self: Message, photo: BufferedInputFile, **kw: Any) -> None:
        sent.photos.append(
            (photo.data if isinstance(photo.data, bytes) else b"", kw.get("caption"))
        )

    async def answer_document(self: Message, document: BufferedInputFile, **kw: Any) -> None:
        data = document.data if isinstance(document.data, bytes) else b""
        sent.documents.append((document.filename, data, kw.get("caption")))

    async def delete(self: Message, **kw: Any) -> bool:
        if sent.delete_fails:
            raise RuntimeError("cannot delete")
        sent.deleted += 1
        return True

    mp.setattr(Message, "answer_photo", answer_photo)
    mp.setattr(Message, "answer_document", answer_document)
    mp.setattr(Message, "delete", delete)
    mp.setattr(Message, "answer", answer)
    mp.setattr(Message, "edit_text", edit_text)
    mp.setattr(Message, "edit_reply_markup", edit_markup)
    mp.setattr(CallbackQuery, "answer", q_answer)


def build_harness(
    mp: pytest.MonkeyPatch,
    factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    ctx: UserContext,
    *,
    llm: LLMClient | None = None,
    backup: BackupHook | None = None,
    gmail: GmailService | None = None,
    **wipe_kw: Any,
) -> Harness:
    sent = Sent()
    install_telegram_mock(mp, sent)
    reminders = ReminderService(factory, clock, ReminderParser(llm))
    notes = NotesService(factory, clock)
    pending = PendingStore(factory, clock)
    confirmations = ConfirmationService(pending)
    registry = WipeRegistry()
    notes.register_wipe(registry)
    report_settings = ReportSettings(factory, clock, JobRepository(factory))
    alerts: list[tuple[int, str]] = []

    class _Sender:
        async def send_text(self, telegram_user_id: int, text: str) -> int | None:
            alerts.append((telegram_user_id, text))
            return 1

    finance = FinanceService(factory, clock, llm, _Sender())
    reminder_flow = ReminderFlow(reminders, pending, confirmations)
    finance_flow = FinanceFlow(finance, pending, confirmations, clock)
    dp = build_dispatcher(
        OwnerOnlyMiddleware(OWNER, ctx),
        HealthService(),
        build_registry(),
        extra=build_feature_routers(),
        services={
            "reminders": reminders,
            "report_settings": report_settings,
            "notes": notes,
            "confirmations": confirmations,
            "reminder_flow": reminder_flow,
            "finance_flow": finance_flow,
            "gmail_flow": GmailFlow(gmail, pending, confirmations),
            "gmail": gmail,
            "text_router": TextRouter(finance_flow, reminder_flow, pending),
            "wipe_flow": WipeFlow(
                registry, pending, confirmations, factory, clock, backup=backup, **wipe_kw
            ),
        },
    )
    bot = MagicMock()
    bot.id = 1
    return Harness(dp, bot, sent, ctx, reminders, notes, registry, pending, clock, finance, alerts)
