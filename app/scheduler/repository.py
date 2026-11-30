"""scheduled_jobs uchun SQL. Har metod o'z qisqa tranzaksiyasida (session_factory)."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import session_scope
from app.core.models import User
from app.core.repositories import dialect_insert
from app.scheduler.models import ScheduledJob


@dataclass(frozen=True, slots=True)
class ClaimedJob:
    id: int
    user_id: int
    kind: str
    ref_id: str
    cron: str | None
    interval_seconds: int | None
    scheduled_for: datetime
    misfire_grace_seconds: int | None
    attempts: int
    lease_until: datetime


class JobRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory

    async def ensure(
        self,
        *,
        user_id: int,
        kind: str,
        ref_id: str = "",
        next_run_at: datetime,
        cron: str | None = None,
        interval_seconds: int | None = None,
        misfire_grace_seconds: int | None = None,
        enabled: bool = True,
    ) -> int:
        """Idempotent: mavjud qatorni O'ZGARTIRMAYDI (next_run_at saqlanadi). Job id qaytadi."""
        async with session_scope(self._factory) as s:
            await s.execute(
                dialect_insert(s, ScheduledJob.__table__)
                .values(
                    user_id=user_id,
                    kind=kind,
                    ref_id=ref_id,
                    cron=cron,
                    interval_seconds=interval_seconds,
                    next_run_at=next_run_at,
                    misfire_grace_seconds=misfire_grace_seconds,
                    attempts=0,
                    enabled=enabled,
                )
                .on_conflict_do_nothing(index_elements=["user_id", "kind", "ref_id"])
            )
            res = await s.execute(
                select(ScheduledJob.id).where(
                    ScheduledJob.user_id == user_id,
                    ScheduledJob.kind == kind,
                    ScheduledJob.ref_id == ref_id,
                )
            )
            return int(res.scalar_one())

    async def get(self, user_id: int, kind: str, ref_id: str = "") -> ScheduledJob | None:
        async with session_scope(self._factory) as s:
            res = await s.execute(
                select(ScheduledJob).where(
                    ScheduledJob.user_id == user_id,
                    ScheduledJob.kind == kind,
                    ScheduledJob.ref_id == ref_id,
                )
            )
            return res.scalar_one_or_none()

    async def reschedule(
        self,
        user_id: int,
        kind: str,
        ref_id: str,
        *,
        cron: str | None,
        next_run_at: datetime,
        enabled: bool | None = None,
    ) -> bool:
        values: dict[str, object] = {
            "cron": cron,
            "next_run_at": next_run_at,
            "attempts": 0,
            "locked_until": None,
        }
        if enabled is not None:
            values["enabled"] = enabled
        async with session_scope(self._factory) as s:
            res = await s.execute(
                update(ScheduledJob)
                .where(
                    ScheduledJob.user_id == user_id,
                    ScheduledJob.kind == kind,
                    ScheduledJob.ref_id == ref_id,
                )
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            return bool(res.rowcount)  # type: ignore[attr-defined]

    async def set_enabled(self, user_id: int, kind: str, ref_id: str, enabled: bool) -> bool:
        async with session_scope(self._factory) as s:
            res = await s.execute(
                update(ScheduledJob)
                .where(
                    ScheduledJob.user_id == user_id,
                    ScheduledJob.kind == kind,
                    ScheduledJob.ref_id == ref_id,
                )
                .values(enabled=enabled)
                .execution_options(synchronize_session=False)
            )
            return bool(res.rowcount)  # type: ignore[attr-defined]

    async def due_ids(self, now: datetime, kinds: Collection[str], limit: int) -> list[int]:
        if not kinds:
            return []
        async with session_scope(self._factory) as s:
            res = await s.execute(
                select(ScheduledJob.id)
                .where(
                    ScheduledJob.enabled.is_(True),
                    ScheduledJob.next_run_at <= now,
                    ScheduledJob.kind.in_(list(kinds)),
                    or_(ScheduledJob.locked_until.is_(None), ScheduledJob.locked_until < now),
                )
                .order_by(ScheduledJob.next_run_at)
                .limit(limit)
            )
            return [int(i) for i in res.scalars()]

    async def claim(self, job_id: int, now: datetime, lease_until: datetime) -> ClaimedJob | None:
        """Atomik claim (ADR-0001 qoida 2): bitta UPDATE ... WHERE ... RETURNING."""
        async with session_scope(self._factory) as s:
            res = await s.execute(
                update(ScheduledJob)
                .where(
                    ScheduledJob.id == job_id,
                    ScheduledJob.enabled.is_(True),
                    ScheduledJob.next_run_at <= now,
                    or_(ScheduledJob.locked_until.is_(None), ScheduledJob.locked_until < now),
                )
                .values(locked_until=lease_until)
                .returning(
                    ScheduledJob.user_id,
                    ScheduledJob.kind,
                    ScheduledJob.ref_id,
                    ScheduledJob.cron,
                    ScheduledJob.interval_seconds,
                    ScheduledJob.next_run_at,
                    ScheduledJob.misfire_grace_seconds,
                    ScheduledJob.attempts,
                )
                .execution_options(synchronize_session=False)
            )
            row = res.first()
        if row is None:
            return None
        return ClaimedJob(
            id=job_id,
            user_id=row.user_id,
            kind=row.kind,
            ref_id=row.ref_id,
            cron=row.cron,
            interval_seconds=row.interval_seconds,
            scheduled_for=row.next_run_at,
            misfire_grace_seconds=row.misfire_grace_seconds,
            attempts=row.attempts,
            lease_until=lease_until,
        )

    async def finish(
        self,
        job: ClaimedJob,
        *,
        status: str,
        error_code: str | None,
        next_run_at: datetime,
        attempts: int,
        enabled: bool,
        ran_at: datetime | None,
    ) -> bool:
        """Compare-and-set: faqat lease hali bizniki bo'lsa yozadi (zombie natijasi e'tiborsiz)."""
        values: dict[str, object] = {
            "locked_until": None,
            "last_status": status,
            "last_error_code": error_code,
            "next_run_at": next_run_at,
            "attempts": attempts,
            "enabled": enabled,
        }
        if ran_at is not None:
            values["last_run_at"] = ran_at
        async with session_scope(self._factory) as s:
            res = await s.execute(
                update(ScheduledJob)
                .where(
                    and_(
                        ScheduledJob.id == job.id,
                        ScheduledJob.locked_until == job.lease_until,
                    )
                )
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            return bool(res.rowcount)  # type: ignore[attr-defined]

    async def kind_of(self, job_id: int) -> str | None:
        async with session_scope(self._factory) as s:
            res = await s.execute(select(ScheduledJob.kind).where(ScheduledJob.id == job_id))
            return res.scalar_one_or_none()

    async def user_tz(self, user_id: int) -> ZoneInfo:
        async with session_scope(self._factory) as s:
            tz = (await s.execute(select(User.tz).where(User.id == user_id))).scalar_one_or_none()
        return ZoneInfo(tz or "Asia/Tashkent")

    async def purge_finished_one_shots(self, before: datetime) -> int:
        """Bajarilgan (o'chirilgan) bir martalik joblar."""
        async with session_scope(self._factory) as s:
            res = await s.execute(
                delete(ScheduledJob)
                .where(
                    ScheduledJob.enabled.is_(False),
                    ScheduledJob.cron.is_(None),
                    ScheduledJob.interval_seconds.is_(None),
                    ScheduledJob.last_run_at.is_not(None),
                    ScheduledJob.last_run_at < before,
                )
                .execution_options(synchronize_session=False)
            )
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def delete_wipeable(self, user_id: int, user_prefixes: Collection[str]) -> int:
        """`/wipe`: egasining eslatma-turdagi joblari (kind prefiksi bo'yicha) va bir martalik
        (cron/interval yo'q) joblari. Tizim joblari (`maintenance.*`) HECH QACHON o'chmaydi."""
        cond: list[ColumnElement[bool]] = [ScheduledJob.kind.like(f"{p}%") for p in user_prefixes]
        cond.append(and_(ScheduledJob.cron.is_(None), ScheduledJob.interval_seconds.is_(None)))
        async with session_scope(self._factory) as s:
            res = await s.execute(
                delete(ScheduledJob)
                .where(
                    ScheduledJob.user_id == user_id,
                    or_(*cond),
                    ~ScheduledJob.kind.like("maintenance.%"),
                )
                .execution_options(synchronize_session=False)
            )
            return int(res.rowcount or 0)  # type: ignore[attr-defined]
