from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from app.core.backup_status import BackupNotFresh, BackupStatus, Freshness
from app.core.clock import FixedClock
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests.bot_helpers import build_harness
from tests.sched_helpers import make_ctx
from tests.test_bot_handlers import first_cb
from tests.test_notes import _FTS_DDL


def write(path: Path, clock: FixedClock, age: timedelta) -> None:
    path.write_text(
        json.dumps(
            {"v": 1, "at": (clock.now_utc() - age).isoformat(), "sha256_of_age_file": "0" * 64}
        )
    )


def test_missing_file(tmp_path: Path, clock: FixedClock) -> None:
    assert BackupStatus(tmp_path / "none.json").check(clock) is Freshness.MISSING


@pytest.mark.parametrize(
    "body", ["", "not json", "[]", '{"at": "x"}', '{"at": "2026-11-30T01:00:00"}']
)
def test_corrupt_is_missing(tmp_path: Path, clock: FixedClock, body: str) -> None:
    p = tmp_path / "s.json"
    p.write_text(body)
    assert BackupStatus(p).check(clock) is Freshness.MISSING


def test_fresh_stale_boundary_and_future(tmp_path: Path, clock: FixedClock) -> None:
    p = tmp_path / "s.json"
    st = BackupStatus(p)
    write(p, clock, timedelta(hours=1))
    assert st.check(clock) is Freshness.FRESH
    write(p, clock, timedelta(hours=26))
    assert st.check(clock) is Freshness.FRESH
    write(p, clock, timedelta(hours=26, minutes=1))
    assert st.check(clock) is Freshness.STALE
    write(p, clock, timedelta(hours=-3))  # kelajak: soat noto'g'ri -> fail-closed
    assert st.check(clock) is Freshness.MISSING


async def test_hook_raises_unless_fresh(tmp_path: Path, clock: FixedClock) -> None:
    p = tmp_path / "s.json"
    hook = BackupStatus(p).wipe_hook(clock)
    with pytest.raises(BackupNotFresh):
        await hook()
    write(p, clock, timedelta(hours=30))
    with pytest.raises(BackupNotFresh):
        await hook()
    write(p, clock, timedelta(hours=2))
    await hook()


class Rec:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def notify_owner(self, key: str, message: str, *, force: bool = False) -> bool:
        self.sent.append((key, message))
        return True


async def test_alert_only_when_unhealthy(tmp_path: Path, clock: FixedClock) -> None:
    p = tmp_path / "s.json"
    st = BackupStatus(p)
    rec = Rec()
    assert await st.alert_if_unhealthy(clock, rec) == 0
    assert [k for k, _ in rec.sent] == ["backup.stale"]  # missing
    write(p, clock, timedelta(hours=1))
    await st.alert_if_unhealthy(clock, rec)
    assert len(rec.sent) == 1
    write(p, clock, timedelta(hours=40))
    await st.alert_if_unhealthy(clock, rec)
    assert len(rec.sent) == 2


@pytest.mark.parametrize("age_h", [None, 30])
async def test_wipe_rejected_without_fresh_backup(
    session_factory: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
    clock: FixedClock,
    tmp_path: Path,
    age_h: int | None,
) -> None:
    async with engine.begin() as conn:
        for ddl in _FTS_DDL:
            await conn.execute(text(ddl))
    p = tmp_path / "s.json"
    if age_h is not None:
        write(p, clock, timedelta(hours=age_h))
    ctx = await make_ctx(session_factory, clock)
    with pytest.MonkeyPatch.context() as mp:
        h = build_harness(mp, session_factory, clock, ctx, backup=BackupStatus(p).wipe_hook(clock))
        await h.say("Saqla: qayd")
        await h.say("/wipe all")
        assert "8 hafta" in h.sent.answers[-1][0]
        await h.press(first_cb(h.sent.answers[-1][1], 0))
        code = h.sent.edits[-1][0].split("WIPE ")[1].strip()
        await h.say(f"WIPE {code}")
        assert "hech narsa o'chirilmadi" in h.sent.texts[-1]
        assert len(await h.notes.list_recent(ctx.user_id)) == 1


async def test_wipe_allowed_with_fresh_backup(
    session_factory: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
    clock: FixedClock,
    tmp_path: Path,
) -> None:
    async with engine.begin() as conn:
        for ddl in _FTS_DDL:
            await conn.execute(text(ddl))
    p = tmp_path / "s.json"
    write(p, clock, timedelta(hours=3))
    ctx = await make_ctx(session_factory, clock)
    with pytest.MonkeyPatch.context() as mp:
        h = build_harness(mp, session_factory, clock, ctx, backup=BackupStatus(p).wipe_hook(clock))
        await h.say("Saqla: qayd")
        await h.say("/wipe all")
        await h.press(first_cb(h.sent.answers[-1][1], 0))
        code = h.sent.edits[-1][0].split("WIPE ")[1].strip()
        await h.say(f"WIPE {code}")
        assert len(await h.notes.list_recent(ctx.user_id)) == 0
