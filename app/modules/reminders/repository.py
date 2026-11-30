"""reminders / reminder_fires uchun SQL. Faqat DB; har metod user_id yoki reminder_id oladi."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.models import User
from app.core.repositories import dialect_insert
from app.modules.reminders.models import Reminder, ReminderFire


@dataclass(frozen=True, slots=True)
class ClaimedFire:
    id: int
    reminder_id: int
    offset_minutes: int
    fire_at: datetime
    attempts: int
    is_snooze: bool
    lease_until: datetime


class ReminderRepository:
    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._s = session
        self._clock = clock

    # --- reminders ---

    async def add(
        self,
        *,
        user_id: int,
        text: str,
        due_at: datetime,
        tz: str,
        rrule: str | None,
        offsets: list[int],
        idempotency_key: str | None,
    ) -> Reminder:
        now = self._clock.now_utc()
        r = Reminder(
            user_id=user_id,
            text=text,
            due_at=due_at,
            tz=tz,
            rrule=rrule,
            series_start_at=due_at if rrule else None,
            offsets=offsets,
            status="active",
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
        self._s.add(r)
        await self._s.flush()
        return r

    async def get(self, user_id: int, reminder_id: int) -> Reminder | None:
        res = await self._s.execute(
            select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user_id)
        )
        return res.scalar_one_or_none()

    async def get_any(self, reminder_id: int) -> Reminder | None:
        """User tekshiruvisiz (faqat ichki: fire processor)."""
        return await self._s.get(Reminder, reminder_id)

    async def get_by_key(self, user_id: int, key: str) -> Reminder | None:
        res = await self._s.execute(
            select(Reminder).where(Reminder.user_id == user_id, Reminder.idempotency_key == key)
        )
        return res.scalar_one_or_none()

    async def list_for_user(
        self, user_id: int, statuses: Collection[str], limit: int
    ) -> Sequence[Reminder]:
        res = await self._s.execute(
            select(Reminder)
            .where(Reminder.user_id == user_id, Reminder.status.in_(list(statuses)))
            .order_by(Reminder.due_at, Reminder.id)
            .limit(limit)
        )
        return res.scalars().all()

    async def between(
        self, user_id: int, start: datetime, end: datetime, statuses: Collection[str], limit: int
    ) -> Sequence[Reminder]:
        """due_at in [start, end)."""
        res = await self._s.execute(
            select(Reminder)
            .where(
                Reminder.user_id == user_id,
                Reminder.status.in_(list(statuses)),
                Reminder.due_at >= start,
                Reminder.due_at < end,
            )
            .order_by(Reminder.due_at, Reminder.id)
            .limit(limit)
        )
        return res.scalars().all()

    async def fired_before(self, user_id: int, before: datetime, limit: int) -> Sequence[Reminder]:
        """Yuborilgan, lekin done/snooze qilinmagan bir martalik eslatmalar."""
        res = await self._s.execute(
            select(Reminder)
            .where(
                Reminder.user_id == user_id, Reminder.status == "fired", Reminder.due_at <= before
            )
            .order_by(Reminder.due_at, Reminder.id)
            .limit(limit)
        )
        return res.scalars().all()

    async def delete(self, user_id: int, reminder_id: int) -> bool:
        res = await self._s.execute(
            delete(Reminder)
            .where(Reminder.id == reminder_id, Reminder.user_id == user_id)
            .execution_options(synchronize_session=False)
        )
        return bool(res.rowcount)  # type: ignore[attr-defined]

    async def purge_finished(self, before: datetime) -> int:
        """Retention: done/cancelled va uzoq vaqt oldin `fired` bo'lib qolgan eslatmalar."""
        res = await self._s.execute(
            delete(Reminder)
            .where(
                Reminder.status.in_(("done", "cancelled", "fired")), Reminder.updated_at < before
            )
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    # --- fires ---

    async def add_fires(
        self,
        reminder_id: int,
        fires: Sequence[tuple[int, datetime]],
        *,
        is_snooze: bool = False,
        revive: tuple[str, ...] = (),
    ) -> None:
        """Idempotent: UNIQUE(reminder_id, offset, fire_at). `revive`: mavjud qator shu
        statuslardan birida bo'lsa qayta 'pending' qilinadi; aks holda tegilmaydi."""
        for offset, at in fires:
            ins = dialect_insert(self._s, ReminderFire.__table__).values(
                reminder_id=reminder_id,
                offset_minutes=offset,
                fire_at=at,
                status="pending",
                attempts=0,
                is_snooze=is_snooze,
            )
            idx = ["reminder_id", "offset_minutes", "fire_at"]
            if revive:
                stmt = ins.on_conflict_do_update(
                    index_elements=idx,
                    where=ReminderFire.status.in_(list(revive)),
                    set_={
                        "status": "pending",
                        "attempts": 0,
                        "locked_until": None,
                        "sent_at": None,
                        "is_snooze": is_snooze,
                    },
                )
            else:
                stmt = ins.on_conflict_do_nothing(index_elements=idx)
            await self._s.execute(stmt)

    async def skip_pending(self, reminder_id: int, *, only_snooze: bool | None = None) -> int:
        cond: list[Any] = [
            ReminderFire.reminder_id == reminder_id,
            ReminderFire.status == "pending",
        ]
        if only_snooze is not None:
            cond.append(ReminderFire.is_snooze.is_(only_snooze))
        res = await self._s.execute(
            update(ReminderFire)
            .where(and_(*cond))
            .values(status="skipped", locked_until=None)
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def count_pending(self, reminder_id: int, *, include_snooze: bool) -> int:
        cond: list[Any] = [
            ReminderFire.reminder_id == reminder_id,
            ReminderFire.status == "pending",
        ]
        if not include_snooze:
            cond.append(ReminderFire.is_snooze.is_(False))
        res = await self._s.execute(select(func.count()).select_from(ReminderFire).where(*cond))
        return int(res.scalar_one())

    async def fires_of(self, reminder_id: int) -> Sequence[ReminderFire]:
        res = await self._s.execute(
            select(ReminderFire)
            .where(ReminderFire.reminder_id == reminder_id)
            .order_by(ReminderFire.fire_at, ReminderFire.offset_minutes)
        )
        return res.scalars().all()

    async def due_fire_ids(self, now: datetime, limit: int) -> list[int]:
        res = await self._s.execute(
            select(ReminderFire.id)
            .join(Reminder, Reminder.id == ReminderFire.reminder_id)
            .where(
                ReminderFire.status == "pending",
                ReminderFire.fire_at <= now,
                or_(ReminderFire.locked_until.is_(None), ReminderFire.locked_until < now),
                Reminder.status.in_(("active", "fired")),
            )
            .order_by(ReminderFire.fire_at)
            .limit(limit)
        )
        return [int(i) for i in res.scalars()]

    async def claim_fire(
        self, fire_id: int, now: datetime, lease_until: datetime
    ) -> ClaimedFire | None:
        res = await self._s.execute(
            update(ReminderFire)
            .where(
                ReminderFire.id == fire_id,
                ReminderFire.status == "pending",
                ReminderFire.fire_at <= now,
                or_(ReminderFire.locked_until.is_(None), ReminderFire.locked_until < now),
            )
            .values(locked_until=lease_until)
            .returning(
                ReminderFire.reminder_id,
                ReminderFire.offset_minutes,
                ReminderFire.fire_at,
                ReminderFire.attempts,
                ReminderFire.is_snooze,
            )
            .execution_options(synchronize_session=False)
        )
        row = res.first()
        if row is None:
            return None
        return ClaimedFire(
            fire_id,
            row.reminder_id,
            row.offset_minutes,
            row.fire_at,
            row.attempts,
            row.is_snooze,
            lease_until,
        )

    async def finish_fire(
        self,
        fire: ClaimedFire,
        *,
        status: str,
        sent_at: datetime | None = None,
        tg_message_id: int | None = None,
        attempts: int | None = None,
    ) -> bool:
        """Compare-and-set: lease hali bizniki bo'lsagina (ikkinchi marta 'sent' yozilmaydi)."""
        values: dict[str, Any] = {"status": status, "locked_until": None}
        if sent_at is not None:
            values["sent_at"] = sent_at
        if tg_message_id is not None:
            values["tg_message_id"] = tg_message_id
        if attempts is not None:
            values["attempts"] = attempts
        res = await self._s.execute(
            update(ReminderFire)
            .where(
                ReminderFire.id == fire.id,
                ReminderFire.status == "pending",
                ReminderFire.locked_until == fire.lease_until,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        return bool(res.rowcount)  # type: ignore[attr-defined]

    async def retry_fire(self, fire: ClaimedFire, *, attempts: int, retry_at: datetime) -> bool:
        res = await self._s.execute(
            update(ReminderFire)
            .where(
                ReminderFire.id == fire.id,
                ReminderFire.status == "pending",
                ReminderFire.locked_until == fire.lease_until,
            )
            .values(attempts=attempts, locked_until=retry_at)
            .execution_options(synchronize_session=False)
        )
        return bool(res.rowcount)  # type: ignore[attr-defined]

    async def telegram_id(self, user_id: int) -> int | None:
        res = await self._s.execute(select(User.telegram_user_id).where(User.id == user_id))
        return res.scalar_one_or_none()

    async def purge_old_fires(self, before: datetime) -> int:
        res = await self._s.execute(
            delete(ReminderFire)
            .where(ReminderFire.status != "pending", ReminderFire.fire_at < before)
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0)  # type: ignore[attr-defined]
