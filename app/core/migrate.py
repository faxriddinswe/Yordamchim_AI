"""Startda DB sxemasi `head` da ekanini tekshirish.

Migratsiyani entrypoint (`alembic upgrade head`) bajaradi.
"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.errors import MigrationError

ROOT = Path(__file__).resolve().parents[2]


def alembic_config(database_url: str | None = None) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    if database_url is not None:
        cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return cfg


def _heads(connection: Connection) -> tuple[set[str], set[str]]:
    script = ScriptDirectory.from_config(alembic_config())
    current = set(MigrationContext.configure(connection).get_current_heads())
    return current, set(script.get_heads())


async def ensure_schema_current(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        current, expected = await conn.run_sync(_heads)
    if current != expected:
        raise MigrationError(
            "DB sxemasi eskirgan yoki bo'sh: `alembic upgrade head` ni ishga tushiring "
            f"(hozirgi={sorted(current) or 'yo`q'}, kerak={sorted(expected)})"
        )
