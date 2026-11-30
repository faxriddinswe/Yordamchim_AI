from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest
from aiogram import Dispatcher
from aiogram.types import CallbackQuery, Chat, ErrorEvent, Message, Update, User
from app.bot.handlers.cost import build_cost_router
from app.bot.handlers.errors import error_text_key, on_error
from app.bot.i18n import UZ, t
from app.bot.keyboards.confirm import (
    ConfirmAction,
    ConfirmCb,
    OwnerBoundFilter,
    confirm_keyboard,
)
from app.bot.middlewares.owner_only import OwnerOnlyMiddleware
from app.bot.router import build_registry, build_root_router
from app.core.context import UserContext
from app.core.errors import AppError, DatabaseError, ExternalServiceError, ValidationFailed
from app.core.health import HealthService
from app.main import build_dispatcher

OWNER = 42
CTX = UserContext(user_id=1, telegram_user_id=OWNER, tz=ZoneInfo("Asia/Tashkent"))
SECRET = "parol hunter2 25000"


def make_dp(health: HealthService | None = None, extra: list[Any] | None = None) -> Dispatcher:
    registry = build_registry()
    dp = Dispatcher(health=health or HealthService(), commands=registry)
    dp.update.outer_middleware(OwnerOnlyMiddleware(OWNER, CTX))
    dp.include_router(build_root_router(extra or []))
    return dp


def make_update(text: str, uid: int = OWNER) -> Update:
    msg = Message(
        message_id=1,
        date=datetime(2026, 1, 1, tzinfo=UTC),
        chat=Chat(id=uid, type="private"),
        from_user=User(id=uid, is_bot=False, first_name="X"),
        text=text,
    )
    return Update(update_id=1, message=msg)


@pytest.fixture
def bot() -> MagicMock:
    b = MagicMock()
    b.id = 1
    return b


async def feed(dp: Dispatcher, bot: MagicMock, upd: Update) -> list[str]:
    sent: list[str] = []

    async def fake_answer(self: Message, text: str, **kw: Any) -> None:
        sent.append(text)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(Message, "answer", fake_answer)
        await dp.feed_update(bot, upd)
    return sent


def test_i18n_keys_format_and_commands_have_text() -> None:
    for c in build_registry().all():
        assert c.description_key in UZ
    assert "/help" in t("start.text")
    with pytest.raises(KeyError):
        t("no.such.key")


async def test_start_and_help(bot: MagicMock) -> None:
    dp = make_dp()
    assert "Yordamchim" in (await feed(dp, bot, make_update("/start")))[0]
    out = (await feed(dp, bot, make_update("/help")))[0]
    for name in ("start", "help", "health"):
        assert f"/{name}" in out
    assert "/cost" not in out


async def test_health_command(bot: MagicMock) -> None:
    svc = HealthService()

    async def good() -> bool:
        return True

    async def bad() -> bool:
        return False

    svc.register("db", good)
    out = (await feed(make_dp(svc), bot, make_update("/health")))[0]
    assert "OK: db" in out
    svc.register("llm", bad)
    out = (await feed(make_dp(svc), bot, make_update("/health")))[0]
    assert "XATO: llm" in out
    assert out.startswith(t("health.fail"))


async def test_stranger_gets_no_reply(bot: MagicMock) -> None:
    assert await feed(make_dp(), bot, make_update("/start", uid=7)) == []


async def test_unknown_command_fallback(bot: MagicMock) -> None:
    assert await feed(make_dp(), bot, make_update("/nope")) == [t("error.unknown_command")]


async def test_cost_router_pluggable(bot: MagicMock) -> None:
    class Rep:
        async def render_summary(self, user_ctx: UserContext) -> str:
            return "Bu oy: $1"

    registry = build_registry()
    router = build_cost_router(Rep(), registry)
    dp = Dispatcher(health=HealthService(), commands=registry)
    dp.update.outer_middleware(OwnerOnlyMiddleware(OWNER, CTX))
    dp.include_router(build_root_router([router]))
    assert await feed(dp, bot, make_update("/cost")) == ["Bu oy: $1"]
    assert "/cost" in (await feed(dp, bot, make_update("/help")))[0]


async def test_error_handler_replies_and_logs_no_content(
    bot: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    from aiogram import Router
    from aiogram.filters import Command

    boom = Router()

    @boom.message(Command("boom"))
    async def _boom(message: Message) -> None:
        raise ValidationFailed(SECRET)

    dp = make_dp(extra=[boom])
    with caplog.at_level(logging.INFO):
        sent = await feed(dp, bot, make_update("/boom"))
    assert sent == [t("error.validation")]
    text = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "ValidationFailed" in text
    assert "hunter2" not in text
    assert "25000" not in text


def test_error_text_mapping() -> None:
    assert error_text_key(ValidationFailed("x")) == "error.validation"
    assert error_text_key(ExternalServiceError("x")) == "error.external"
    assert error_text_key(DatabaseError("x")) == "error.database"
    assert error_text_key(AppError("x")) == "error.generic"
    assert error_text_key(RuntimeError("x")) == "error.generic"


async def test_error_handler_callback_query_and_reply_failure() -> None:
    cq = MagicMock(spec=CallbackQuery)
    cq.answer = AsyncMock(side_effect=RuntimeError("net"))
    upd = MagicMock(spec=Update)
    upd.update_id = 5
    upd.callback_query = cq
    upd.message = None
    ev = MagicMock(spec=ErrorEvent)
    ev.exception = RuntimeError("x")
    ev.update = upd
    assert await on_error(ev) is True
    cq.answer.assert_awaited_once_with(t("error.generic"), show_alert=True)


def test_confirm_keyboard_callbacks() -> None:
    kb = confirm_keyboard(123456, 1)
    buttons = [b for row in kb.inline_keyboard for b in row]
    assert [b.text for b in buttons] == [t("btn.confirm"), t("btn.edit"), t("btn.cancel")]
    for b in buttons:
        assert b.callback_data is not None
        assert len(b.callback_data.encode()) <= 64
        cb = ConfirmCb.unpack(b.callback_data)
        assert (cb.pending_id, cb.owner_id) == (123456, 1)
    first = buttons[0].callback_data
    assert first is not None
    assert ConfirmCb.unpack(first).action is ConfirmAction.CONFIRM
    no_edit = confirm_keyboard(1, 1, with_edit=False)
    assert len(no_edit.inline_keyboard[0]) == 2


def test_callback_too_long_rejected() -> None:
    with pytest.raises(ValueError, match="64"):
        ConfirmCb(action=ConfirmAction.CONFIRM, pending_id=10**70, owner_id=1).pack()


async def test_owner_bound_filter() -> None:
    f = OwnerBoundFilter()
    q = MagicMock(spec=CallbackQuery)
    mine = ConfirmCb(action=ConfirmAction.CANCEL, pending_id=1, owner_id=1)
    other = ConfirmCb(action=ConfirmAction.CANCEL, pending_id=1, owner_id=2)
    assert await f(q, mine, CTX) is True
    assert await f(q, other, CTX) is False
    assert await f(q, mine, None) is False


def test_main_build_dispatcher_wires_routers() -> None:
    dp = build_dispatcher(OwnerOnlyMiddleware(OWNER, CTX), HealthService(), build_registry())
    assert dp.sub_routers
