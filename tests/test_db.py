from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from app.core.clock import FixedClock
from app.core.db import UnitOfWork
from app.core.models import AuditLog, PendingAction, User
from app.core.repositories import (
    AuditRepository,
    PendingActionRepository,
    SettingsRepository,
    UserRepository,
    new_pending_id,
)
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker


async def test_sqlite_pragmas(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        assert (await conn.execute(text("PRAGMA journal_mode"))).scalar() == "wal"
        assert (await conn.execute(text("PRAGMA foreign_keys"))).scalar() == 1
        assert (await conn.execute(text("PRAGMA busy_timeout"))).scalar() == 5000
        assert (await conn.execute(text("PRAGMA synchronous"))).scalar() == 1  # NORMAL


async def test_utc_datetime_roundtrip_and_naive_rejected(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    tashkent = timezone(timedelta(hours=5))
    async with UnitOfWork(session_factory) as uow:
        uow.session.add(
            User(
                telegram_user_id=1,
                tz="Asia/Tashkent",
                locale="uz",
                created_at=datetime(2026, 1, 1, 5, 0, tzinfo=tashkent),
            )
        )
    async with UnitOfWork(session_factory) as uow:
        u = (await uow.session.execute(text("select 1"))).scalar()
        assert u == 1
        user = await UserRepository(uow.session, clock).get_by_telegram_id(1)
        assert user is not None
        assert user.created_at == datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
        assert user.created_at.tzinfo is not None
    with pytest.raises(StatementError, match="naive"):
        async with UnitOfWork(session_factory) as uow:
            uow.session.add(
                User(telegram_user_id=2, tz="x", locale="uz", created_at=datetime(2026, 1, 1))
            )
            await uow.session.flush()


async def test_uow_rolls_back_on_error(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    with pytest.raises(RuntimeError):
        async with UnitOfWork(session_factory) as uow:
            await UserRepository(uow.session, clock).ensure(5, tz="Asia/Tashkent", locale="uz")
            raise RuntimeError("x")
    async with UnitOfWork(session_factory) as uow:
        assert await UserRepository(uow.session, clock).get_by_telegram_id(5) is None


async def test_user_ensure_idempotent(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    async with UnitOfWork(session_factory) as uow:
        repo = UserRepository(uow.session, clock)
        a = await repo.ensure(42, tz="Asia/Tashkent", locale="uz")
        b = await repo.ensure(42, tz="UTC", locale="en")  # mavjudni o'zgartirmaydi
    assert a.id == b.id
    assert b.tz == "Asia/Tashkent"


async def test_settings_upsert_and_delete(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    async with UnitOfWork(session_factory) as uow:
        user = await UserRepository(uow.session, clock).ensure(42, tz="Asia/Tashkent", locale="uz")
        repo = SettingsRepository(uow.session, clock)
        assert await repo.get(user.id, "report.morning_time", "08:00") == "08:00"
        await repo.set(user.id, "report.morning_time", "07:30")
        await repo.set(user.id, "report.morning_time", "07:45")
        await repo.set(user.id, "jobs.filters", {"a": [1, 2]})
        assert await repo.get(user.id, "report.morning_time") == "07:45"
        assert await repo.get(user.id, "jobs.filters") == {"a": [1, 2]}
        await repo.delete(user.id, "report.morning_time")
        assert await repo.get(user.id, "report.morning_time") is None


async def test_audit_and_fk_enforced(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    async with UnitOfWork(session_factory) as uow:
        user = await UserRepository(uow.session, clock).ensure(42, tz="Asia/Tashkent", locale="uz")
        await AuditRepository(uow.session, clock).add(user.id, "settings.update", "settings", "k")
    with pytest.raises(IntegrityError):
        async with UnitOfWork(session_factory) as uow:
            uow.session.add(AuditLog(user_id=9999, at=clock.now_utc(), action="a"))
    with pytest.raises(IntegrityError):  # llm_usage.status CHECK
        async with UnitOfWork(session_factory) as uow:
            uow.session.add(
                PendingAction(
                    id="x", user_id=9999, kind="k", payload={}, expires_at=clock.now_utc()
                )
            )


async def test_pending_id_format_and_callback_fits() -> None:
    from app.bot.keyboards.confirm import ConfirmAction, ConfirmCb

    ids = {new_pending_id() for _ in range(200)}
    assert len(ids) == 200
    for i in ids:
        assert len(i) == 12
        assert set(i) <= set("abcdefghijklmnopqrstuvwxyz234567")
    worst = ConfirmCb(action=ConfirmAction.CONFIRM, pending_id=i, owner_id=2**62).pack()
    assert len(worst.encode()) <= 64


async def test_pending_claim_once_and_scoped(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    async with UnitOfWork(session_factory) as uow:
        users = UserRepository(uow.session, clock)
        u1 = await users.ensure(1, tz="Asia/Tashkent", locale="uz")
        u2 = await users.ensure(2, tz="Asia/Tashkent", locale="uz")
        repo = PendingActionRepository(uow.session, clock)
        pid = await repo.create(u1.id, "note.save", {"k": [1]})
    async with UnitOfWork(session_factory) as uow:
        repo = PendingActionRepository(uow.session, clock)
        assert await repo.claim(u2.id, pid) is None  # begona user
        assert await repo.claim(u1.id, "nonexistent1") is None
        got = await repo.claim(u1.id, pid)
        assert got is not None
        assert (got.kind, got.payload, got.user_id) == ("note.save", {"k": [1]}, u1.id)
        assert await repo.claim(u1.id, pid) is None  # ikkinchi marta
    async with UnitOfWork(session_factory) as uow:
        assert await PendingActionRepository(uow.session, clock).claim(u1.id, pid) is None


async def test_pending_claim_concurrent_only_one_wins(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    import asyncio

    async with UnitOfWork(session_factory) as uow:
        u = await UserRepository(uow.session, clock).ensure(1, tz="Asia/Tashkent", locale="uz")
        pid = await PendingActionRepository(uow.session, clock).create(u.id, "k", {})

    async def attempt() -> bool:
        async with UnitOfWork(session_factory) as uow:
            return await PendingActionRepository(uow.session, clock).claim(u.id, pid) is not None

    results = await asyncio.gather(*(attempt() for _ in range(5)), return_exceptions=True)
    assert [r for r in results if r is True] == [True]
    assert all(r is True or r is False or isinstance(r, Exception) for r in results)


async def test_pending_expiry_and_purge(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    async with UnitOfWork(session_factory) as uow:
        u = await UserRepository(uow.session, clock).ensure(1, tz="Asia/Tashkent", locale="uz")
        repo = PendingActionRepository(uow.session, clock)
        short = await repo.create(u.id, "k", {}, ttl=timedelta(minutes=5))
        live = await repo.create(u.id, "k", {}, ttl=timedelta(hours=1))
        used = await repo.create(u.id, "k", {})
        assert await repo.claim(u.id, used) is not None
    clock.advance(timedelta(minutes=5))  # expires_at == now -> eskirgan
    async with UnitOfWork(session_factory) as uow:
        repo = PendingActionRepository(uow.session, clock)
        assert await repo.claim(u.id, short) is None
        assert await repo.purge_expired() == 2  # short (muddati o'tgan) + used
        assert await repo.purge_expired() == 0
        assert await repo.claim(u.id, live) is not None
