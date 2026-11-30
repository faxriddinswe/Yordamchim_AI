from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram.types import InlineKeyboardMarkup
from alembic import command
from app.bot.middlewares.owner_only import OwnerOnlyMiddleware
from app.bot.router import build_registry
from app.bot.scheduler_notifier import TelegramNotifier
from app.core.context import UserContext
from app.core.health import HealthService
from app.core.migrate import alembic_config
from app.main import build_dispatcher
from app.modules.reminders.notifier import FireMessage

from tests.sched_helpers import utc


class RecBot:
    def __init__(self) -> None:
        self.calls: list[tuple[int, str, Any]] = []

    async def send_message(self, chat_id: int, text: str, **kw: Any) -> Any:
        self.calls.append((chat_id, text, kw.get("reply_markup")))
        return SimpleNamespace(message_id=77)


def fire_msg(**kw: Any) -> FireMessage:
    base: dict[str, Any] = {
        "reminder_id": 5,
        "fire_id": 9,
        "user_id": 1,
        "telegram_user_id": 42,
        "text": "Dori",
        "due_at": utc(2026, 12, 2, 5, 0),
        "tz": "Asia/Tashkent",
        "offset_minutes": -60,
        "late": False,
        "is_snooze": False,
        "recurring": False,
    }
    base.update(kw)
    return FireMessage(**base)


async def test_telegram_notifier_text_and_reminder_with_markup() -> None:
    bot: Any = RecBot()
    markup = InlineKeyboardMarkup(inline_keyboard=[])
    n = TelegramNotifier(bot, reminder_markup=lambda m: markup if m.reminder_id == 5 else None)
    assert await n.send_text(42, "x" * 5000) == 77
    assert len(bot.calls[0][1]) == 4000
    assert await n.send_reminder(fire_msg()) == 77
    chat, text, mk = bot.calls[1]
    assert chat == 42 and text.startswith("1 soatdan keyin: Dori") and "2-dekabr 10:00" in text
    assert mk is markup
    assert await TelegramNotifier(bot).send_reminder(fire_msg(reminder_id=6)) == 77
    assert bot.calls[2][2] is None


def test_build_dispatcher_injects_services() -> None:
    ctx = UserContext(1, 42, ZoneInfo("Asia/Tashkent"))
    reminders = object()
    dp = build_dispatcher(
        OwnerOnlyMiddleware(42, ctx),
        HealthService(),
        build_registry(),
        services={"reminders": reminders},
    )
    assert dp.workflow_data["reminders"] is reminders


def test_migration_0002_creates_tables_and_chains(tmp_path: Path) -> None:
    db = tmp_path / "m.db"
    cfg = alembic_config(f"sqlite+aiosqlite:///{db}")
    command.upgrade(cfg, "0002")
    con = sqlite3.connect(db)
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        assert {"scheduled_jobs", "reminders", "reminder_fires"} <= tables
        assert "notes" not in tables  # 0003 hali qo'llanmagan
        # DB darajasidagi kafolatlar
        con.execute("PRAGMA foreign_keys=ON")
        con.execute(
            "insert into users(telegram_user_id,tz,locale,created_at) values(1,'UTC','uz','x')"
        )
        con.execute(
            "insert into scheduled_jobs(user_id,kind,ref_id,next_run_at,attempts,enabled)"
            " values(1,'k','','x',0,1)"
        )
        with pytest.raises(sqlite3.IntegrityError):  # UNIQUE(user_id, kind, ref_id)
            con.execute(
                "insert into scheduled_jobs(user_id,kind,ref_id,next_run_at,attempts,enabled)"
                " values(1,'k','','x',0,1)"
            )
        with pytest.raises(sqlite3.IntegrityError):  # CHECK status
            con.execute(
                "insert into reminders(user_id,text,due_at,tz,offsets,status,created_at,updated_at)"
                " values(1,'t','x','UTC','[]','bad','x','x')"
            )
    finally:
        con.close()
    command.downgrade(cfg, "0001")
    con = sqlite3.connect(db)
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    finally:
        con.close()
    assert "scheduled_jobs" not in tables and "reminders" not in tables and "users" in tables
