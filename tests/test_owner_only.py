from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram.types import Chat, Message, TelegramObject, Update, User
from app.bot.middlewares.owner_only import OwnerOnlyMiddleware
from app.core.context import UserContext

OWNER = 42
SECRET_TEXT = "parolim hunter2 va 25000 so'm"


def make_update(user_id: int | None, update_id: int = 1) -> Update:
    user = (
        User(id=user_id, is_bot=False, first_name="X", username="ownerlike")
        if user_id is not None
        else None
    )
    msg = Message(
        message_id=1,
        date=datetime(2026, 1, 1, tzinfo=UTC),
        chat=Chat(id=user_id or 1, type="private"),
        from_user=user,
        text=SECRET_TEXT,
    )
    return Update(update_id=update_id, message=msg)


class Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, event: TelegramObject, data: dict[str, Any]) -> str:
        self.calls.append(data)
        return "handled"


async def run_mw(
    mw: OwnerOnlyMiddleware, update: Update, from_user: User | None
) -> tuple[Any, Recorder]:
    rec = Recorder()
    data: dict[str, Any] = {"event_from_user": from_user}
    return await mw(rec, update, data), rec


async def test_owner_passes_with_context() -> None:
    ctx = UserContext(user_id=1, telegram_user_id=OWNER, tz=ZoneInfo("Asia/Tashkent"))
    mw = OwnerOnlyMiddleware(OWNER, ctx)
    upd = make_update(OWNER)
    res, rec = await run_mw(mw, upd, upd.message.from_user if upd.message else None)
    assert res == "handled"
    assert rec.calls[0]["user_ctx"] is ctx


async def test_stranger_dropped_silently(caplog: pytest.LogCaptureFixture) -> None:
    mw = OwnerOnlyMiddleware(OWNER)
    upd = make_update(999)
    with caplog.at_level(logging.INFO):
        res, rec = await run_mw(mw, upd, upd.message.from_user if upd.message else None)
    assert res is None
    assert rec.calls == []
    text = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "999" in text  # meta: from_user id
    assert "hunter2" not in text
    assert "25000" not in text
    assert "ownerlike" not in text  # username ham log'ga tushmaydi


async def test_missing_user_fail_closed() -> None:
    mw = OwnerOnlyMiddleware(OWNER)
    res, rec = await run_mw(mw, make_update(None), None)
    assert res is None
    assert rec.calls == []


async def test_username_spoof_not_enough() -> None:
    # Faqat raqamli ID hisobga olinadi
    mw = OwnerOnlyMiddleware(OWNER)
    upd = make_update(43)
    res, _ = await run_mw(mw, upd, upd.message.from_user if upd.message else None)
    assert res is None
