"""SQLAlchemy 2.x async: engine, session, UoW, baza tiplari (ADR-0005)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from sqlalchemy import JSON, BigInteger, DateTime, Dialect, Integer, MetaData, event, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# PK: SQLite'da INTEGER PRIMARY KEY (autoincrement), Postgres'da BIGINT identity.
PkType = BigInteger().with_variant(Integer(), "sqlite")
# JSON: Postgres'da JSONB.
JsonType = JSON().with_variant(JSONB(), "postgresql")


class UTCDateTime(TypeDecorator[datetime]):
    """Faqat timezone-aware datetime qabul qiladi, UTC'da saqlaydi, UTC aware qaytaradi."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("naive datetime DBga yozilmaydi; aware (UTC) datetime bering")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:  # SQLite timezone'ni saqlamaydi
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {datetime: UTCDateTime()}  # noqa: RUF012


def sqlite_pragmas(dbapi_connection: Any) -> None:
    cur = dbapi_connection.cursor()
    try:
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        # o'chirilgan sahifalar nollanadi (kompilyatsiya default'iga tayanmaymiz; P2-M1)
        cur.execute("PRAGMA secure_delete=ON")
        cur.execute("PRAGMA busy_timeout=5000")
    finally:
        cur.close()


async def wal_checkpoint_truncate(session_factory: async_sessionmaker[AsyncSession]) -> bool:
    """SQLite: eski WAL freymlarini asosiy faylga o'tkazib WAL'ni qisqartiradi (`/wipe` dan
    keyin o'chirilgan ma'lumot WAL'da qolmasin). Postgres'da no-op. Xato/band bo'lsa False
    (wipe'ni buzmaydi)."""
    async with session_factory() as s:
        if s.get_bind().dialect.name != "sqlite":
            return True
        try:
            row = (await s.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))).first()
            await s.rollback()
        except Exception:
            return False
    return row is not None and int(row[0]) == 0  # birinchi ustun: busy (0 = muvaffaqiyatli)


def create_engine(database_url: str, *, echo: bool = False) -> AsyncEngine:
    url = make_url(database_url)
    is_sqlite = url.get_backend_name() == "sqlite"
    if is_sqlite and url.database and url.database != ":memory:":
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(url, echo=echo)
    if is_sqlite:
        event.listen(engine.sync_engine, "connect", lambda conn, _rec: sqlite_pragmas(conn))
    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


class UnitOfWork:
    """`async with uow:` — muvaffaqiyatda commit, xatoda rollback. Qisqa tranzaksiyalar uchun."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory
        self._session: AsyncSession | None = None

    @property
    def session(self) -> AsyncSession:
        if self._session is None:
            raise RuntimeError("UnitOfWork kontekst ichida ishlatilmagan")
        return self._session

    async def __aenter__(self) -> Self:
        self._session = self._factory()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        session = self.session
        try:
            if exc_type is None:
                await session.commit()
            else:
                await session.rollback()
        finally:
            await session.close()
            self._session = None


@asynccontextmanager
async def session_scope(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with UnitOfWork(session_factory) as uow:
        yield uow.session
