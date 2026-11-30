"""Alembic: upgrade head -> modellar bilan farq yo'q -> downgrade base. Sync testlar
(migrations/env.py o'zi asyncio.run ishlatadi)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from app.core.migrate import alembic_config

EXPECTED_TABLES = {
    "users",
    "settings",
    "pending_actions",
    "llm_usage",
    "llm_cache",
    "cache_entries",
    "audit_log",
}


def _tables(path: Path) -> set[str]:
    con = sqlite3.connect(path)
    try:
        rows = con.execute("select name from sqlite_master where type='table'").fetchall()
    finally:
        con.close()
    return {r[0] for r in rows}


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "mig.db"


def test_upgrade_check_downgrade(db_path: Path) -> None:
    cfg = alembic_config(f"sqlite+aiosqlite:///{db_path}")
    command.upgrade(cfg, "head")
    assert _tables(db_path) >= EXPECTED_TABLES
    command.check(cfg)  # modellar va migratsiya mos (autogenerate farqi yo'q)
    command.downgrade(cfg, "base")
    assert _tables(db_path) - {"alembic_version"} == set()


def test_single_head() -> None:
    script = ScriptDirectory.from_config(alembic_config())
    assert len(script.get_heads()) == 1


async def test_ensure_schema_current(db_path: Path) -> None:
    import asyncio

    from app.core.db import create_engine
    from app.core.errors import MigrationError
    from app.core.migrate import ensure_schema_current

    url = f"sqlite+aiosqlite:///{db_path}"
    engine = create_engine(url)
    try:
        with pytest.raises(MigrationError):
            await ensure_schema_current(engine)
        await asyncio.to_thread(command.upgrade, alembic_config(url), "head")
        await ensure_schema_current(engine)
    finally:
        await engine.dispose()
