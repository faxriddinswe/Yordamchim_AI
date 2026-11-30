"""Core repozitoriylar. Faqat DB; har metod user_id oladi (multi-user tayyorlik)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.dialects.postgresql import Insert as PgInsert
from sqlalchemy.dialects.sqlite import Insert as SqliteInsert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.errors import DatabaseError
from app.core.models import AuditLog, Setting, User


def dialect_insert(session: AsyncSession, table: Any) -> SqliteInsert | PgInsert:
    """Dialect'ga mos `insert()` (ON CONFLICT uchun). ADR-0005 qoida 4."""
    name = session.get_bind().dialect.name
    if name == "sqlite":
        return sqlite.insert(table)
    if name == "postgresql":
        return postgresql.insert(table)
    raise DatabaseError(f"qo'llab-quvvatlanmaydigan dialect: {name}")


class UserRepository:
    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._s = session
        self._clock = clock

    async def get_by_telegram_id(self, telegram_user_id: int) -> User | None:
        res = await self._s.execute(select(User).where(User.telegram_user_id == telegram_user_id))
        return res.scalar_one_or_none()

    async def ensure(self, telegram_user_id: int, *, tz: str, locale: str) -> User:
        """Idempotent seed: mavjudni o'zgartirmaydi (tz/locale keyin o'zgarishi mumkin)."""
        stmt = (
            dialect_insert(self._s, User.__table__)
            .values(
                telegram_user_id=telegram_user_id,
                tz=tz,
                locale=locale,
                created_at=self._clock.now_utc(),
            )
            .on_conflict_do_nothing(index_elements=["telegram_user_id"])
        )
        await self._s.execute(stmt)
        user = await self.get_by_telegram_id(telegram_user_id)
        if user is None:  # pragma: no cover - mumkin emas
            raise DatabaseError("user seed muvaffaqiyatsiz")
        return user


class SettingsRepository:
    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._s = session
        self._clock = clock

    async def get(self, user_id: int, key: str, default: Any = None) -> Any:
        row = await self._s.get(Setting, (user_id, key))
        return default if row is None else row.value

    async def set(self, user_id: int, key: str, value: Any) -> None:
        now = self._clock.now_utc()
        ins = dialect_insert(self._s, Setting.__table__).values(
            user_id=user_id, key=key, value=value, updated_at=now
        )
        stmt = ins.on_conflict_do_update(
            index_elements=["user_id", "key"], set_={"value": value, "updated_at": now}
        )
        await self._s.execute(stmt)

    async def delete(self, user_id: int, key: str) -> None:
        await self._s.execute(delete(Setting).where(Setting.user_id == user_id, Setting.key == key))


class AuditRepository:
    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._s = session
        self._clock = clock

    async def add(
        self, user_id: int, action: str, entity: str | None = None, entity_id: str | None = None
    ) -> None:
        self._s.add(
            AuditLog(
                user_id=user_id,
                at=self._clock.now_utc(),
                action=action,
                entity=entity,
                entity_id=entity_id,
            )
        )
