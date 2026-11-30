"""Moliya + Gmail bot handlerlari: feed_update orqali (begona foydalanuvchi, tasdiq ikki marta,
yo'naltirish qoidasi, /gmail code o'chirilishi, send_photo, wipe/config tuzatishlari)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import InlineKeyboardMarkup
from app.bot.keyboards.route import RouteCb, RouteChoice
from app.bot.parsing import route_text, strip_clock_tokens
from app.bot.scheduler_notifier import TelegramNotifier
from app.core.clock import FixedClock
from app.core.config import load_settings
from app.core.errors import ConfigError
from app.core.models import AuditLog
from app.modules.finance.api import (
    FinanceReportRunner,
    FinanceService,
    looks_like_expense,
    parse_amount,
)
from app.modules.finance.jobs import JOB_WEEKLY
from app.modules.gmail.errors import OAuthFlowError
from app.modules.gmail.service import DigestItem, DigestView, GmailService, GmailStatus
from app.scheduler.registry import JobContext
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests.bot_helpers import Harness, build_harness
from tests.sched_helpers import make_ctx, utc
from tests.test_notes import _FTS_DDL

PNG = b"\x89PNG"


@pytest.fixture(autouse=True)
async def fts(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        for ddl in _FTS_DDL:
            await conn.execute(text(ddl))


@pytest.fixture
async def h(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> AsyncIterator[Harness]:
    ctx = await make_ctx(session_factory, clock)
    with pytest.MonkeyPatch.context() as mp:
        yield build_harness(mp, session_factory, clock, ctx)


def cb(markup: InlineKeyboardMarkup | None, index: int = 0) -> str:
    assert markup is not None
    flat = [b for row in markup.inline_keyboard for b in row]
    data = flat[index].callback_data
    assert data is not None
    return data


async def entries(h: Harness) -> list[Any]:
    assert h.finance is not None
    return (await h.finance.list_entries(h.ctx, limit=100)).items


# ---------------------------------------------------------------- xavfsizlik


async def test_stranger_cannot_use_finance_or_gmail(h: Harness) -> None:
    for text_ in (
        "taksi 25000", "/fin", "/expenses", "/income", "/export", "/report week", "/budgets",
        "/gmail code http://127.0.0.1/?code=X", "/gmail status", "/delentry 1", "/categories",
    ):  # fmt: skip
        await h.say(text_, uid=7)
    await h.press(RouteCb(choice=RouteChoice.FINANCE, pending_id="abc", owner_id=1).pack(), uid=7)
    assert h.sent.answers == [] and h.sent.toasts == [] and h.sent.edits == []
    assert h.sent.deleted == 0 and h.sent.photos == [] and h.sent.documents == []
    assert await entries(h) == []


async def cat_id(h: Harness, name: str) -> int:
    assert h.finance is not None
    return next(c.id for c in await h.finance.list_categories(h.ctx) if c.name == name)


# ---------------------------------------------------------------- yo'naltirish


async def test_expense_text_goes_to_finance_not_reminder(h: Harness) -> None:
    await h.say("taksi 25000")
    assert "Yozildi" in h.sent.texts[-1] and "25 000" in h.sent.texts[-1]
    assert len(await entries(h)) == 1
    assert await h.reminders.list_active(h.ctx) == []
    await h.say("maosh 5 mln")
    assert (await entries(h))[0].kind == "income"


async def test_same_message_is_idempotent(h: Harness) -> None:
    await h.say("taksi 25000")
    h._next_id -= 2  # xuddi shu message_id qayta keladi (Telegram retry)
    await h.say("taksi 25000")
    assert len(await entries(h)) == 1 and "allaqachon" in h.sent.texts[-1]


async def test_reminder_text_still_goes_to_reminders(h: Harness) -> None:
    await h.say("ertaga 10:00 taksi chaqirish")  # summa yo'q -> eslatma
    assert await entries(h) == []
    assert len(await h.reminders.list_active(h.ctx)) == 1
    await h.say("ertaga 5da dars")  # "5da" soat, summa emas: eslatma tasdig'i
    assert "To'g'rimi" in h.sent.texts[-1] and "Eslatma" in h.sent.texts[-1]
    assert await entries(h) == []


async def test_both_cues_asks_then_finance_or_reminder(h: Harness) -> None:
    await h.say("taksi ertaga 25000")
    assert h.sent.texts[-1] == "Bu xarajatmi yoki eslatma?"
    markup = h.sent.answers[-1][1]
    assert await entries(h) == [] and await h.reminders.list_active(h.ctx) == []
    await h.press(cb(markup, 0))  # Xarajat
    assert "Yozildi" in h.sent.edits[-1][0] and len(await entries(h)) == 1
    await h.press(cb(markup, 0))  # ikkinchi bosish
    assert "eskirgan" in h.sent.edits[-1][0] and len(await entries(h)) == 1

    await h.say("taksi ertaga 25000")
    await h.press(cb(h.sent.answers[-1][1], 1))  # Eslatma
    assert "Eslatma" in h.sent.edits[-1][0]
    assert len(await entries(h)) == 1

    await h.say("taksi ertaga 25000")
    await h.press(cb(h.sent.answers[-1][1], 2))  # Bekor
    assert "Bekor" in h.sent.edits[-1][0]


async def test_route_buttons_of_other_owner_rejected(h: Harness) -> None:
    await h.say("taksi ertaga 25000")
    data = RouteCb.unpack(cb(h.sent.answers[-1][1], 0))
    forged = RouteCb(choice=data.choice, pending_id=data.pending_id, owner_id=999).pack()
    await h.press(forged)
    assert "sizga tegishli emas" in h.sent.toasts[-1]
    assert await entries(h) == []


async def test_finance_text_ignored_in_reminder_edit_state(h: Harness) -> None:
    await h.say("ertaga 5da dars")
    await h.press(cb(h.sent.answers[-1][1], 1))  # Edit -> eslatma tahrir holati
    await h.say("taksi 25000")  # holatdagi matn eslatma tahriri; moliyaga tushmaydi
    assert await entries(h) == []


def test_route_text_rule() -> None:
    def exp(t_: str) -> bool:
        return looks_like_expense(t_)

    assert route_text("taksi 25000", exp) == "finance"
    assert route_text("taksi ertaga 25000", exp) == "ask"
    assert route_text("ertaga 10:00 taksi", exp) == "reminder"
    assert route_text("ertaga 5da dars", exp) == "reminder"
    assert route_text("salom", exp) == "reminder"
    assert strip_clock_tokens("Ertaga 10:30 va 5da") == "ertaga   va  "
    assert parse_amount("30k") == (3_000_000, "UZS") and parse_amount("salom") is None


# ---------------------------------------------------------------- Confirm / Edit


async def test_low_confidence_confirm_twice_and_cancel_and_edit(h: Harness) -> None:
    await h.say("taksi va obed 25000")  # ikki kategoriya -> ishonch < 0.8
    assert "To'g'rimi" in h.sent.texts[-1] and await entries(h) == []
    markup = h.sent.answers[-1][1]
    assert len(cb(markup, 0).encode()) <= 64
    await h.press(cb(markup, 0))
    assert "Yozildi" in h.sent.edits[-1][0] and len(await entries(h)) == 1
    await h.press(cb(markup, 0))  # ikki marta
    assert "eskirgan" in h.sent.edits[-1][0] and len(await entries(h)) == 1

    await h.say("taksi va obed 30000")
    await h.press(cb(h.sent.answers[-1][1], 2))  # Cancel
    assert "Bekor" in h.sent.edits[-1][0] and len(await entries(h)) == 1

    await h.say("taksi va obed 40000")
    await h.press(cb(h.sent.answers[-1][1], 1))  # Edit
    assert "qayta yozing" in h.sent.edits[-1][0]
    await h.say("taksi 40000")
    assert "Yozildi" in h.sent.texts[-1] and len(await entries(h)) == 2
    await h.say("obed 10000")  # holat tozalangan: oddiy yozuv
    assert len(await entries(h)) == 3


async def test_confirm_of_other_owner_rejected_for_finance(h: Harness) -> None:
    await h.say("taksi va obed 25000")
    data = cb(h.sent.answers[-1][1], 0).split(":")
    forged = ":".join([data[0], data[1], data[2], "999"])
    await h.press(forged)
    assert "sizga tegishli emas" in h.sent.toasts[-1] and await entries(h) == []


# ---------------------------------------------------------------- buyruqlar


async def test_lists_and_edit_and_delete(h: Harness) -> None:
    await h.say("/fin")
    assert "Yozuvlar yo'q" in h.sent.texts[-1]
    await h.say("taksi 25000")
    await h.say("maosh 5 mln")
    await h.say("/expenses")
    assert "25 000" in h.sent.texts[-1] and "maosh" not in h.sent.texts[-1].lower()
    await h.say("/income week")
    assert "5 000 000" in h.sent.texts[-1]
    await h.say("/fin month")
    assert "(2/2)" in h.sent.texts[-1]
    await h.say("/fin yil")
    assert "Foydalanish: /fin" in h.sent.texts[-1]

    eid = next(e.id for e in await entries(h) if e.kind == "expense")
    await h.say(f"/editentry {eid} summa 30k")
    assert "Yangilandi" in h.sent.texts[-1] and "30 000" in h.sent.texts[-1]
    await h.say(f"/editentry {eid} kategoriya Oziq")
    assert "Oziq-ovqat" in h.sent.texts[-1]
    await h.say(f"/editentry {eid} kategoriya yo'qqina")
    assert "Kategoriya topilmadi" in h.sent.texts[-1]
    await h.say(f"/editentry {eid} izoh yo'lkira")
    assert "yo'lkira" in h.sent.texts[-1]
    await h.say(f"/editentry {eid} summa abc")
    assert "Summa noto'g'ri" in h.sent.texts[-1]
    await h.say("/editentry 9999 summa 1k")
    assert "topilmadi" in h.sent.texts[-1]
    await h.say("/editentry xx")
    assert "Foydalanish: /editentry" in h.sent.texts[-1]

    await h.say(f"/delentry {eid}")
    assert "o'chirilsinmi" in h.sent.texts[-1]
    markup = h.sent.answers[-1][1]
    await h.press(cb(markup, 0))
    assert "o'chirildi" in h.sent.edits[-1][0]
    await h.press(cb(markup, 0))
    assert "eskirgan" in h.sent.edits[-1][0]
    await h.say(f"/delentry {eid}")
    assert "topilmadi" in h.sent.texts[-1]
    await h.say("/delentry x")
    assert "Foydalanish: /delentry" in h.sent.texts[-1]
    await h.say("maosh 1 mln")
    await h.say(f"/delentry {(await entries(h))[0].id}")
    await h.press(cb(h.sent.answers[-1][1], 1))  # Cancel (with_edit=False)
    assert "Bekor" in h.sent.edits[-1][0]


async def test_categories_commands(h: Harness) -> None:
    await h.say("/categories")
    assert "Oziq-ovqat" in h.sent.texts[-1] and "/categories add" in h.sent.texts[-1]
    await h.say("/categories add Sport")
    assert "qo'shildi" in h.sent.texts[-1]
    cid = await cat_id(h, "Sport")
    await h.say("/categories add Sport")
    assert "allaqachon" in h.sent.texts[-1]
    await h.say("/categories add Stipendiya kirim")
    assert "qo'shildi" in h.sent.texts[-1]
    await h.say(f"/categories rename {cid} Futbol")
    assert "Futbol" in h.sent.texts[-1]
    await h.say(f"/categories archive {cid}")
    assert "arxivlandi" in h.sent.texts[-1]
    await h.say("/categories")
    assert "[arxiv]" in h.sent.texts[-1]
    await h.say(f"/categories restore {cid}")
    assert "tiklandi" in h.sent.texts[-1]
    await h.say("/categories archive 99999")
    assert "topilmadi" in h.sent.texts[-1]
    other = await cat_id(h, "Boshqa")
    await h.say(f"/categories archive {other}")
    assert "arxivlab bo'lmaydi" in h.sent.texts[-1]
    await h.say("/categories rename x")
    assert "/categories add" in h.sent.texts[-1]


async def test_budget_alert_and_commands(h: Harness) -> None:
    await h.say("/budgets")
    assert "Limit yo'q" in h.sent.texts[-1]
    await h.say("/budget")
    assert "Foydalanish: /budget" in h.sent.texts[-1]
    await h.say("/budget Transport 100k")
    assert "Oylik limit" in h.sent.texts[-1] and "Transport/Taksi" in h.sent.texts[-1]
    await h.say("/budget umumiy 1 mln")
    assert "Umumiy chiqim" in h.sent.texts[-1]
    await h.say("/budget yoqq 10k")
    assert "Kategoriya topilmadi" in h.sent.texts[-1]
    await h.say("/budget Transport abc")
    assert "Foydalanish: /budget" in h.sent.texts[-1]
    await h.say("/budget Transport 0")
    assert "Summa noto'g'ri" in h.sent.texts[-1] or "Foydalanish" in h.sent.texts[-1]
    await h.say("taksi 85000")  # 85% -> 80% alert (FinanceService sender orqali)
    assert any("Transport" in a[1] for a in h.alerts)
    await h.say("/budgets")
    assert "85%" in h.sent.texts[-1]
    await h.say("/budget remove Transport")
    assert "o'chirildi" in h.sent.texts[-1]
    await h.say("/budget remove Transport")
    assert "Limit yo'q" in h.sent.texts[-1]


async def test_report_and_export(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    clock = FixedClock(utc(2026, 11, 30, 6))
    ctx = await make_ctx(session_factory, clock)
    with pytest.MonkeyPatch.context() as mp:
        h = build_harness(mp, session_factory, clock, ctx)
        await h.say("/report")
        assert "Foydalanish: /report" in h.sent.texts[-1]
        await h.say("/report week")
        assert "yozuvlar yo'q" in h.sent.texts[-1] and h.sent.photos == []
        await h.say("/export")
        assert "yozuvlar yo'q" in h.sent.texts[-1] and h.sent.documents == []
        await h.say("taksi 25000")
        await h.say("=obed 10000")  # CSV formula-injection izohda
        await h.say("/report week")
        assert h.sent.photos and h.sent.photos[-1][0].startswith(PNG)
        assert "Haftalik moliya hisoboti" in h.sent.texts[-1]
        assert h.sent.photos[-1][1] == h.sent.texts[-1].splitlines()[0]
        await h.say("/report month")
        assert "Oylik moliya hisoboti" in h.sent.texts[-1] and len(h.sent.photos) == 2
        await h.say("/export")
        name, data, caption = h.sent.documents[-1]
        assert name == "finance.csv" and data.startswith(b"\xef\xbb\xbf") and caption
        assert b"25000.00" in data
        assert b",=obed" not in data and b"'=obed" in data  # formula-injection himoyasi


# ---------------------------------------------------------------- Gmail


@dataclass
class FakeGmail:
    connected: bool = False
    finish_error: Exception | None = None
    calls: list[str] = field(default_factory=list)
    pasted: list[str] = field(default_factory=list)

    async def begin_connect(self, ctx: Any) -> Any:
        self.calls.append("begin")
        return MagicMock(instructions="HAVOLA https://accounts.example/auth")

    async def finish_connect(self, ctx: Any, pasted: str) -> GmailStatus:
        self.calls.append("finish")
        self.pasted.append(pasted)
        if self.finish_error is not None:
            raise self.finish_error
        self.connected = True
        return await self.status(ctx)

    async def status(self, ctx: Any) -> GmailStatus:
        return GmailStatus(
            self.connected, "connected" if self.connected else "disconnected", None, None, None,
            {}, "HOLAT-MATNI",
        )  # fmt: skip

    async def digest_preview(self, ctx: Any) -> DigestView:
        now = datetime(2026, 1, 1, tzinfo=UTC)
        item = DigestItem(
            "Ali Valiyev <ali@x.uz>", "Suhbat", "Taklif keldi", "important", None, now
        )
        return DigestView(
            [item], [DigestItem("noreply@y.com", "Yangilik", "", "other", None, now)],
            {"sensitive": 2}, reauth_required=True,
        )  # fmt: skip

    async def sync_now(self, ctx: Any) -> Any:
        return MagicMock(new=3, important=1, sensitive=2) if self.connected else None

    async def disconnect(self, ctx: Any) -> bool:
        self.calls.append("disconnect")
        was, self.connected = self.connected, False
        return was


async def gmail_harness(
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    mp: pytest.MonkeyPatch,
    fake: FakeGmail | None,
) -> Harness:
    ctx = await make_ctx(session_factory, clock)
    return build_harness(mp, session_factory, clock, ctx, gmail=cast(GmailService | None, fake))


async def test_gmail_not_configured(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    with pytest.MonkeyPatch.context() as mp:
        h = await gmail_harness(session_factory, clock, mp, None)
        for sub in ("", "connect", "status", "digest", "sync", "disconnect", "code abc", "nima"):
            await h.say(f"/gmail {sub}".strip())
            assert "sozlanmagan" in h.sent.texts[-1]
        assert h.sent.deleted == 1  # kod xabari baribir o'chiriladi


async def test_gmail_commands_and_code_deletion(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    fake = FakeGmail()
    with pytest.MonkeyPatch.context() as mp:
        h = await gmail_harness(session_factory, clock, mp, fake)
        await h.say("/gmail")
        assert "Foydalanish: /gmail" in h.sent.texts[-1]
        await h.say("/gmail connect")
        assert "HAVOLA" in h.sent.texts[-1]
        await h.say("/gmail code")
        assert "Foydalanish: /gmail code" in h.sent.texts[-1] and h.sent.deleted == 1
        secret = "http://127.0.0.1:8765/?state=S&code=4%2FSECRETCODE"
        await h.say(f"/gmail code {secret}")
        assert h.sent.deleted == 2 and fake.pasted == [secret]
        assert h.sent.texts[-1] == "Gmail ulandi."
        assert "SECRETCODE" not in " ".join(h.sent.texts)

        await h.say("/gmail status")
        assert h.sent.texts[-1] == "HOLAT-MATNI"
        await h.say("/gmail digest")
        digest = h.sent.texts[-1]
        assert "Ali Valiyev: Suhbat" in digest and "ali@x.uz" not in digest
        assert "2 ta bank/xavfsizlik" in digest and "qayta ulanishi" in digest
        await h.say("/gmail sync")
        assert "yangi 3, muhim 1" in h.sent.texts[-1]


async def test_gmail_code_delete_failure_warns_and_errors_have_no_secret(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    fake = FakeGmail(finish_error=OAuthFlowError("detail SECRET"))
    with pytest.MonkeyPatch.context() as mp:
        h = await gmail_harness(session_factory, clock, mp, fake)
        h.sent.delete_fails = True
        await h.say("/gmail code http://127.0.0.1/?code=SECRET")
        reply = h.sent.texts[-1]
        assert "o'chira olmadim" in reply and "gmail_oauth_flow" in reply
        assert "SECRET" not in reply and h.sent.deleted == 0
        fake.finish_error = None
        await h.say("/gmail code http://127.0.0.1/?code=X")
        assert "o'chira olmadim" in h.sent.texts[-1] and "Gmail ulandi" in h.sent.texts[-1]


async def test_gmail_disconnect_needs_separate_confirmation(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    fake = FakeGmail(connected=True)
    with pytest.MonkeyPatch.context() as mp:
        h = await gmail_harness(session_factory, clock, mp, fake)
        await h.say("/gmail disconnect")
        assert "uziladi" in h.sent.texts[-1] and fake.connected
        markup = h.sent.answers[-1][1]
        await h.press(cb(markup, 1))  # Bekor (with_edit=False)
        assert "Bekor" in h.sent.edits[-1][0] and fake.connected
        await h.say("/gmail disconnect")
        markup = h.sent.answers[-1][1]
        await h.press(cb(markup, 0))
        assert "Gmail uzildi" in h.sent.edits[-1][0] and not fake.connected
        await h.press(cb(markup, 0))
        assert "eskirgan" in h.sent.edits[-1][0] and fake.calls.count("disconnect") == 1
        await h.say("/gmail sync")
        assert "mumkin emas" in h.sent.texts[-1]
        await h.say("/gmail disconnect")
        await h.press(cb(h.sent.answers[-1][1], 0))
        assert "ulanmagan" in h.sent.edits[-1][0]


# ---------------------------------------------------------------- wipe / config / help


async def test_wipe_warn_has_real_threshold_and_last_backup(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    ctx = await make_ctx(session_factory, clock)
    last = datetime(2026, 11, 29, 21, 30, tzinfo=UTC)  # Toshkent +5 -> 02:30
    with pytest.MonkeyPatch.context() as mp:
        h = build_harness(
            mp, session_factory, clock, ctx, last_backup=lambda: last, backup_max_age_hours=26
        )
        await h.say("/wipe notes")
        warn = h.sent.texts[-1]
        assert "24 soat" not in warn and "26 soat" in warn
        assert "Oxirgi backup: 2026-11-30 02:30" in warn
        h2 = build_harness(mp, session_factory, clock, ctx)
        await h2.say("/wipe notes")
        assert "Oxirgi backup: noma'lum" in h2.sent.texts[-1]


async def test_wipe_backup_failure_is_audited(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    ctx = await make_ctx(session_factory, clock)

    async def bad() -> None:
        raise OSError("disk SECRET")

    with pytest.MonkeyPatch.context() as mp:
        h = build_harness(mp, session_factory, clock, ctx, backup=bad)
        await h.say("/wipe notes")
        await h.press(cb(h.sent.answers[-1][1], 0))
        code = h.sent.edits[-1][0].split("WIPE ")[1].strip()
        await h.say(f"WIPE {code}")
        assert "hech narsa o'chirilmadi" in h.sent.texts[-1]
    async with session_factory() as s:
        rows = (await s.execute(select(AuditLog))).scalars().all()
    assert [(r.action, r.entity) for r in rows] == [("wipe.backup_failed", "notes")]


def test_prod_rejects_backup_not_required(valid_env: dict[str, str], monkeypatch: Any) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("BACKUP_REQUIRED_FOR_WIPE", "false")
    with pytest.raises(ConfigError, match="BACKUP_REQUIRED_FOR_WIPE"):
        load_settings()
    monkeypatch.setenv("BACKUP_REQUIRED_FOR_WIPE", "true")
    assert load_settings().backup_required_for_wipe is True
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setenv("BACKUP_REQUIRED_FOR_WIPE", "false")
    assert load_settings().backup_required_for_wipe is False


async def test_help_lists_finance_and_gmail_commands(h: Harness) -> None:
    await h.say("/help")
    for name in (
        "fin", "expenses", "income", "editentry", "delentry", "categories", "budget", "budgets",
        "report", "export", "gmail",
    ):  # fmt: skip
        assert f"/{name}" in h.sent.texts[-1]
    assert "taksi 25000" in h.sent.texts[-1]


# ---------------------------------------------------------------- send_photo


async def test_notifier_send_photo_and_weekly_report_chart(
    session_factory: async_sessionmaker[AsyncSession], caplog: pytest.LogCaptureFixture
) -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=11))
    bot.send_photo = AsyncMock(return_value=MagicMock(message_id=12))
    notifier = TelegramNotifier(bot)
    assert await notifier.send_photo(42, PNG + b"x", "c" * 2000) == 12
    args, kw = bot.send_photo.call_args
    assert args[0] == 42 and len(kw["caption"]) <= 1024
    assert args[1].data == PNG + b"x" and args[1].filename == "chart.png"

    clock = FixedClock(utc(2026, 11, 30, 4))
    ctx = await make_ctx(session_factory, clock)
    svc = FinanceService(session_factory, clock, None, notifier)
    await svc.record(ctx, kind="expense", amount_minor=2_500_000, occurred_at=utc(2026, 11, 25, 6))
    runner = FinanceReportRunner(session_factory, clock, svc, notifier)
    caplog.set_level("DEBUG")
    job = JobContext(1, ctx.user_id, JOB_WEEKLY, "", clock.now_utc(), clock.now_utc(), 1)
    assert await runner.run(job) is True
    assert bot.send_photo.await_count == 2 and bot.send_message.await_count == 1
    assert "Haftalik moliya hisoboti" in bot.send_message.call_args.args[1]
    assert "25 000" not in caplog.text and "chart.png" not in caplog.text
