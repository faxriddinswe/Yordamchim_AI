from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.core.clock import FixedClock
from app.core.db import Base, create_engine, create_session_factory
from app.models import core_models
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

assert core_models  # modellar metadata'ga ro'yxatdan o'tgan

VALID_TOKEN = "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
VALID_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode()


@pytest.fixture
def valid_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, str]:
    env = {
        "TELEGRAM_BOT_TOKEN": VALID_TOKEN,
        "OWNER_TELEGRAM_ID": "42",
        "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path}/t.db",
        "APP_ENCRYPTION_KEY": VALID_KEY,
    }
    for k in [*env, "APP_ENV", "LOG_LEVEL", "DEFAULT_TZ", "HEALTH_PORT"]:
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return env


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 11, 30, 9, 0, tzinfo=UTC))


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = create_engine(f"sqlite+aiosqlite:///{tmp_path}/db/test.db")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(engine)
