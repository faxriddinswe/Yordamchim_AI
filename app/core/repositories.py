"""Core repozitoriylar. Faqat DB; har metod user_id oladi (multi-user tayyorlik)."""

from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.dialects.postgresql import Insert as PgInsert
from sqlalchemy.dialects.sqlite import Insert as SqliteInsert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.errors import DatabaseError
from app.core.models import AuditLog, PendingAction, Setting, User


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


PENDING_ID_LEN = 12  # base32 belgi; 60 bit tasodifiylik. callback_data (64 bayt) ichiga sig'adi
DEFAULT_PENDING_TTL = timedelta(minutes=15)


def new_pending_id() -> str:
    """12 belgili kichik harfli base32 id (a-z, 2-7); `:` yo'q, callback_data uchun xavfsiz."""
    raw = secrets.token_bytes(8)  # 64 bit -> base32 13 belgi, 12 tasi olinadi
    return base64.b32encode(raw).decode().lower()[:PENDING_ID_LEN]


@dataclass(frozen=True, slots=True)
class ClaimedAction:
    id: str
    user_id: int
    kind: str
    payload: Any


class PendingActionRepository:
    """Tasdiq kutayotgan amallar. `claim` bir martalik va atomik (double-tap himoyasi)."""

    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._s = session
        self._clock = clock

    async def create(
        self, user_id: int, kind: str, payload: Any, *, ttl: timedelta = DEFAULT_PENDING_TTL
    ) -> str:
        pending_id = new_pending_id()
        now = self._clock.now_utc()
        self._s.add(
            PendingAction(
                id=pending_id,
                user_id=user_id,
                kind=kind,
                payload=payload,
                expires_at=now + ttl,
            )
        )
        await self._s.flush()
        return pending_id

    async def claim(self, user_id: int, pending_id: str) -> ClaimedAction | None:
        """Bitta UPDATE ... WHERE consumed_at IS NULL AND expires_at > now. Ikkinchi marta None."""
        now = self._clock.now_utc()
        stmt = (
            update(PendingAction)
            .where(
                PendingAction.id == pending_id,
                PendingAction.user_id == user_id,
                PendingAction.consumed_at.is_(None),
                PendingAction.expires_at > now,
            )
            .values(consumed_at=now)
            .returning(PendingAction.kind, PendingAction.payload)
            .execution_options(synchronize_session=False)
        )
        row = (await self._s.execute(stmt)).first()
        if row is None:
            return None
        return ClaimedAction(id=pending_id, user_id=user_id, kind=row.kind, payload=row.payload)

    async def purge_expired(self) -> int:
        """Muddati o'tgan yoki ishlatilgan yozuvlarni o'chiradi; o'chirilganlar soni."""
        now = self._clock.now_utc()
        res = await self._s.execute(
            delete(PendingAction)
            .where((PendingAction.expires_at <= now) | PendingAction.consumed_at.is_not(None))
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]
