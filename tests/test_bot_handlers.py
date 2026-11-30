from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from aiogram.types import InlineKeyboardMarkup
from app.bot.keyboards.confirm import ConfirmAction, ConfirmCb
from app.bot.keyboards.reminders import ReminderAction, ReminderCb, reminder_markup
from app.bot.parsing import looks_like_reminder, parse_offsets
from app.core.clock import FixedClock
from app.core.errors import ValidationFailed
from app.modules.reminders.api import FireMessage
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests.bot_helpers import Harness, build_harness
from tests.sched_helpers import FakeLLM, make_ctx, utc
from tests.test_notes import _FTS_DDL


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


def first_cb(markup: InlineKeyboardMarkup | None, index: int = 0) -> str:
    assert markup is not None
    flat = [b for row in markup.inline_keyboard for b in row]
    data = flat[index].callback_data
    assert data is not None
    return data


# --- xavfsizlik ---


async def test_stranger_is_ignored_everywhere(h: Harness) -> None:
    await h.say("/reminders", uid=7)
    await h.say("Saqla: sir", uid=7)
    await h.say("ertaga 10da dars", uid=7)
    await h.press(ReminderCb(action=ReminderAction.DELETE, reminder_id=1).pack(), uid=7)
    assert h.sent.answers == [] and h.sent.toasts == [] and h.sent.edits == []
    assert await h.notes.list_recent(h.ctx.user_id) == []


# --- eslatmalar ---


async def test_confident_text_creates_reminder(h: Harness) -> None:
    await h.say("ertaga 15:00 dars")
    assert "Eslatma qo'shildi" in h.sent.texts[-1]
    assert len(await h.reminders.list_active(h.ctx)) == 1


async def test_low_confidence_confirm_once_then_stale(h: Harness) -> None:
    await h.say("ertaga 5da dars")  # noaniq 05:00/17:00 -> tasdiq
    assert "To'g'rimi" in h.sent.texts[-1]
    assert await h.reminders.list_active(h.ctx) == []
    cb = first_cb(h.sent.answers[-1][1], 0)
    assert len(cb.encode()) <= 64
    await h.press(cb)
    assert "Eslatma qo'shildi" in h.sent.edits[-1][0]
    await h.press(cb)  # ikkinchi bosish
    assert "eskirgan" in h.sent.edits[-1][0]
    assert len(await h.reminders.list_active(h.ctx)) == 1


async def test_confirm_cancel_and_edit(h: Harness) -> None:
    await h.say("ertaga 5da dars")
    await h.press(first_cb(h.sent.answers[-1][1], 2))  # Cancel
    assert "Bekor" in h.sent.edits[-1][0]
    assert await h.reminders.list_active(h.ctx) == []

    await h.say("ertaga 5da dars")
    await h.press(first_cb(h.sent.answers[-1][1], 1))  # Edit
    assert "qayta yozing" in h.sent.edits[-1][0]
    await h.say("ertaga 17:00 dars")  # holatdagi matn
    assert "Eslatma qo'shildi" in h.sent.texts[-1]
    assert len(await h.reminders.list_active(h.ctx)) == 1


async def test_confirm_callback_of_other_owner_rejected(h: Harness) -> None:
    await h.say("ertaga 5da dars")
    cb = ConfirmCb.unpack(first_cb(h.sent.answers[-1][1], 0))
    foreign = ConfirmCb(action=ConfirmAction.CONFIRM, pending_id=cb.pending_id, owner_id=999)
    await h.press(foreign.pack())
    assert "sizga tegishli emas" in h.sent.toasts[-1]
    assert await h.reminders.list_active(h.ctx) == []
    # asl tugma hali ishlaydi (claim sarflanmagan)
    await h.press(cb.pack())
    assert len(await h.reminders.list_active(h.ctx)) == 1


async def test_no_time_asks_for_time_and_junk_not_understood(h: Harness) -> None:
    await h.say("salom qalaysan")
    assert "Tushunmadim" in h.sent.texts[-1]
    await h.say("onamga qo'ng'iroq qilish 2")  # raqam bor, vaqt aniq emas
    assert h.sent.texts[-1]  # javob bor, yiqilmadi
    assert await h.reminders.list_active(h.ctx) == []


async def test_junk_text_never_calls_llm(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    ctx = await make_ctx(session_factory, clock)
    llm = FakeLLM()
    with pytest.MonkeyPatch.context() as mp:
        hh = build_harness(mp, session_factory, clock, ctx, llm=llm)
        await hh.say("salom qalaysan")
        await hh.say("nima gap")
    assert llm.calls == []


async def test_reminders_list_and_buttons(h: Harness) -> None:
    await h.say("/reminders")
    assert "yo'q" in h.sent.texts[-1]
    await h.say("ertaga 15:00 dars")
    await h.say("/reminders")
    assert "dars" in h.sent.texts[-1]
    done_cb = first_cb(h.sent.answers[-1][1], 0)
    await h.press(done_cb)
    assert h.sent.toasts[-1] == "Bajarildi."
    assert await h.reminders.list_active(h.ctx) == []


async def test_reminder_message_buttons_snooze_delete(h: Harness) -> None:
    await h.say("ertaga 15:00 dars")
    rid = (await h.reminders.list_active(h.ctx))[0].id
    msg = FireMessage(
        reminder_id=rid,
        fire_id=1,
        user_id=h.ctx.user_id,
        telegram_user_id=42,
        text="dars",
        due_at=utc(2026, 12, 1, 10),
        tz="Asia/Tashkent",
        offset_minutes=0,
        late=False,
        is_snooze=False,
        recurring=False,
    )
    markup = reminder_markup(msg)
    cbs = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert len(cbs) == 5
    assert all(c is not None and len(c.encode()) <= 64 and "dars" not in c for c in cbs)
    await h.press(ReminderCb(action=ReminderAction.SNOOZE_10M, reminder_id=rid).pack())
    assert h.sent.toasts[-1] == "Kechiktirildi."
    await h.press(ReminderCb(action=ReminderAction.DELETE, reminder_id=rid).pack())
    assert h.sent.toasts[-1] == "O'chirildi."
    await h.press(ReminderCb(action=ReminderAction.DONE, reminder_id=rid).pack())
    assert h.sent.toasts[-1] == "Eslatma topilmadi."


async def test_offsets_command(h: Harness) -> None:
    await h.say("ertaga 15:00 dars")
    rid = (await h.reminders.list_active(h.ctx))[0].id
    await h.say(f"/offsets {rid} 1soat 0")
    assert "saqlandi" in h.sent.texts[-1]
    assert (await h.reminders.get(h.ctx, rid)).offsets == (-60, 0)
    await h.say(f"/offsets {rid} xyz")
    assert "Foydalanish" in h.sent.texts[-1]
    await h.say("/offsets")
    assert "Foydalanish" in h.sent.texts[-1]


def test_parse_helpers() -> None:
    assert parse_offsets("1kun, 1soat 30daq 0") == [-1440, -60, -30, 0]
    for bad in ("", "abc", "5"):
        with pytest.raises(ValidationFailed):
            parse_offsets(bad)
    assert looks_like_reminder("ertaga dars") and looks_like_reminder("25 dekabr")
    assert not looks_like_reminder("salom")


# --- qaydlar ---


async def test_notes_flow(h: Harness) -> None:
    await h.say("Saqla: sut olish #uy")
    assert "Qayd saqlandi" in h.sent.texts[-1]
    await h.say("/note ikkinchi qayd")
    await h.say("/note")
    assert "bo'sh" in h.sent.texts[-1]
    await h.say("/notes")
    assert "sut olish" in h.sent.texts[-1] and "#uy" in h.sent.texts[-1]
    await h.say("/notes #uy")
    assert "ikkinchi" not in h.sent.texts[-1]
    await h.say("/find sut")
    assert "sut olish" in h.sent.texts[-1]
    await h.say("/find yo'qso'z")
    assert "topilmadi" in h.sent.texts[-1]
    note_id = (await h.notes.list_recent(h.ctx.user_id))[0].id
    await h.say(f"/delnote {note_id}")
    assert "o'chirildi" in h.sent.texts[-1]
    await h.say(f"/delnote {note_id}")
    assert "yo'q" in h.sent.texts[-1]
    await h.say("/delnote abc")
    assert "Foydalanish" in h.sent.texts[-1]


async def test_saqla_without_colon_falls_to_reminder_path(h: Harness) -> None:
    await h.say("saqlab qo'y")
    assert await h.notes.list_recent(h.ctx.user_id) == []
    assert "Tushunmadim" in h.sent.texts[-1]


# --- hisobotlar ---


async def test_reports_commands(
    h: Harness, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await h.say("/reports")
    assert "08:00" in h.sent.texts[-1] and "20:00" in h.sent.texts[-1]
    await h.say("/morning 07:30")
    assert "07:30" in h.sent.texts[-1]
    await h.say("/evening off")
    assert "o'chirildi" in h.sent.texts[-1]
    await h.say("/reports")
    assert "07:30" in h.sent.texts[-1] and "o'chirilgan" in h.sent.texts[-1]
    await h.say("/morning 25:99")
    assert "noto'g'ri" in h.sent.texts[-1]
    await h.say("/morning")
    assert "Foydalanish" in h.sent.texts[-1]


# --- wipe ---


async def _count_audit(factory: async_sessionmaker[AsyncSession]) -> int:
    from app.core.models import AuditLog

    async with factory() as s:
        return int((await s.execute(select(func.count()).select_from(AuditLog))).scalar_one())


async def test_wipe_two_step(h: Harness, session_factory: async_sessionmaker[AsyncSession]) -> None:
    await h.say("Saqla: muhim qayd")
    await h.say("/wipe")
    assert "notes" in h.sent.texts[-1]
    await h.say("/wipe nomalum")
    assert "Noma'lum" in h.sent.texts[-1]
    await h.say("/wipe notes")
    await h.press(first_cb(h.sent.answers[-1][1], 0))  # intent tasdiq
    code_text = h.sent.edits[-1][0]
    assert "WIPE " in code_text
    assert len(await h.notes.list_recent(h.ctx.user_id)) == 1  # hali o'chmagan
    await h.say("WIPE aaaaaaaaaaaa")  # noto'g'ri kod
    assert "noto'g'ri" in h.sent.texts[-1]
    assert len(await h.notes.list_recent(h.ctx.user_id)) == 1
    code = code_text.split("WIPE ")[1].strip()
    await h.say(f"WIPE {code}")
    assert "yakunlandi" in h.sent.texts[-1]
    assert await h.notes.list_recent(h.ctx.user_id) == []
    await h.say(f"WIPE {code}")  # ikkinchi marta
    assert "noto'g'ri" in h.sent.texts[-1]
    assert await _count_audit(session_factory) == 1


async def test_wipe_intent_double_press_and_cancel(h: Harness) -> None:
    await h.say("/wipe all")
    cb = first_cb(h.sent.answers[-1][1], 0)
    await h.press(cb)
    n = len(h.sent.edits)
    await h.press(cb)
    assert "eskirgan" in h.sent.edits[n][0]
    await h.say("/wipe notes")
    await h.press(first_cb(h.sent.answers[-1][1], 1))  # Cancel (with_edit=False)
    assert "Bekor" in h.sent.edits[-1][0]


async def test_wipe_backup_failure_blocks(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    ctx = await make_ctx(session_factory, clock)

    async def bad_backup() -> None:
        raise OSError("disk")

    with pytest.MonkeyPatch.context() as mp:
        hh = build_harness(mp, session_factory, clock, ctx, backup=bad_backup)
        await hh.say("Saqla: qayd")
        await hh.say("/wipe all")
        await hh.press(first_cb(hh.sent.answers[-1][1], 0))
        code = hh.sent.edits[-1][0].split("WIPE ")[1].strip()
        await hh.say(f"WIPE {code}")
        assert "hech narsa o'chirilmadi" in hh.sent.texts[-1]
        assert len(await hh.notes.list_recent(ctx.user_id)) == 1


# --- /help ---


async def test_help_lists_new_commands(h: Harness) -> None:
    await h.say("/help")
    for name in ("reminders", "notes", "find", "morning", "evening", "wipe", "reports"):
        assert f"/{name}" in h.sent.texts[-1]
