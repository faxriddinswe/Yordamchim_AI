"""ReminderService: biznes logika va tranzaksiya chegarasi. Handlerlar FAQAT shuni chaqiradi.

LLM faqat `parse()`/`create_from_text()` ichida, bir marta (parser orqali). Qolgan hamma metod
(sof kod + DB): create/list/done/snooze/delete/set_offsets/due_*.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.context import UserContext
from app.core.db import UnitOfWork
from app.core.tz import local_day_bounds_utc, local_to_utc, to_local
from app.modules.reminders.errors import InvalidReminder, ReminderNotFound
from app.modules.reminders.lifecycle import advance_series
from app.modules.reminders.models import Reminder
from app.modules.reminders.parser import CONFIRM_THRESHOLD, ParsedReminder, ReminderParser
from app.modules.reminders.planning import normalize_offsets, plan_fires
from app.modules.reminders.recurrence import Recurrence
from app.modules.reminders.repository import ReminderRepository
from app.modules.reminders.schemas import CreateOutcome, DoneResult, ReminderView

log = logging.getLogger(__name__)

SnoozePreset = Literal["10m", "1h", "tomorrow"]
MAX_SNOOZE_MINUTES = 7 * 24 * 60
TOMORROW_HOUR = 9  # S2: "ertaga 09:00"
LIVE_STATUSES = ("active", "fired")
MAX_TEXT = 300
ANY_STATUS = ("skipped", "sent", "failed")


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class ReminderService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        parser: ReminderParser,
    ) -> None:
        self._factory = session_factory
        self._clock = clock
        self._parser = parser

    # --- yaratish ---

    async def parse(self, ctx: UserContext, text: str) -> ParsedReminder:
        """LLM (kerak bo'lsa) shu yerda BIR marta chaqiriladi; DBga yozmaydi."""
        now_local = to_local(self._clock.now_utc(), ctx.tz).replace(tzinfo=None)
        return await self._parser.parse(
            text, user_id=ctx.user_id, now_local=now_local, tz_name=str(ctx.tz)
        )

    async def create_from_text(
        self,
        ctx: UserContext,
        text: str,
        *,
        idempotency_key: str | None = None,
        offsets: Iterable[int] | None = None,
        confirm_threshold: float = CONFIRM_THRESHOLD,
    ) -> CreateOutcome:
        parsed = await self.parse(ctx, text)
        if parsed.due_local is None or parsed.confidence < confirm_threshold:
            return CreateOutcome(parsed, None)
        view = await self.create(
            ctx,
            text=parsed.text,
            due_local=parsed.due_local,
            recurrence=parsed.recurrence,
            offsets=offsets,
            idempotency_key=idempotency_key,
        )
        return CreateOutcome(parsed, view)

    async def create(
        self,
        ctx: UserContext,
        *,
        text: str,
        due_local: datetime,
        recurrence: str | None = None,
        offsets: Iterable[int] | None = None,
        idempotency_key: str | None = None,
    ) -> ReminderView:
        """`due_local`: NAIVE mahalliy (ctx.tz) vaqt. `recurrence`: 'daily'|... yoki 'FREQ=DAILY'.
        `idempotency_key`: Telegram qayta yetkazish/double-tap dublikatini oldini oladi."""
        clean = " ".join(text.split())
        if not clean:
            raise InvalidReminder("eslatma matni bo'sh")
        clean = clean[:MAX_TEXT]
        if due_local.tzinfo is not None:
            raise InvalidReminder("due_local naive (mahalliy) bo'lishi kerak")
        now = self._clock.now_utc()
        due_at = local_to_utc(due_local, ctx.tz)
        if due_at <= now:
            raise InvalidReminder("vaqt o'tmishda")
        rrule: str | None = None
        if recurrence is not None:
            rec = (
                Recurrence.parse(recurrence)
                if recurrence.startswith("FREQ=")
                else Recurrence.from_llm(recurrence)
            )
            rrule = rec.format()
        offs = normalize_offsets(offsets)
        key = idempotency_key[:64] if idempotency_key else None
        try:
            async with UnitOfWork(self._factory) as uow:
                repo = ReminderRepository(uow.session, self._clock)
                if key is not None and (old := await repo.get_by_key(ctx.user_id, key)):
                    return ReminderView.of(old)
                r = await repo.add(
                    user_id=ctx.user_id,
                    text=clean,
                    due_at=due_at,
                    tz=str(ctx.tz),
                    rrule=rrule,
                    offsets=offs,
                    idempotency_key=key,
                )
                await repo.add_fires(r.id, plan_fires(due_at, offs, ctx.tz, now))
                view = ReminderView.of(r)
        except IntegrityError:
            if key is None:
                raise
            async with UnitOfWork(self._factory) as uow:  # poyga: boshqasi yaratib bo'lgan
                old = await ReminderRepository(uow.session, self._clock).get_by_key(
                    ctx.user_id, key
                )
                if old is None:
                    raise
                return ReminderView.of(old)
        log.info("reminder_created", extra={"event": "reminders.create", "reminder_id": view.id})
        return view

    # --- o'qish ---

    async def get(self, ctx: UserContext, reminder_id: int) -> ReminderView:
        async with UnitOfWork(self._factory) as uow:
            r = await ReminderRepository(uow.session, self._clock).get(ctx.user_id, reminder_id)
            if r is None:
                raise ReminderNotFound("eslatma topilmadi")
            return ReminderView.of(r)

    async def list_active(self, ctx: UserContext, *, limit: int = 50) -> list[ReminderView]:
        """Kutilayotgan (active) va yuborilgan-lekin-bajarilmagan (fired), vaqt bo'yicha."""
        async with UnitOfWork(self._factory) as uow:
            rows = await ReminderRepository(uow.session, self._clock).list_for_user(
                ctx.user_id, LIVE_STATUSES, limit
            )
            return [ReminderView.of(r) for r in rows]

    async def due_between(
        self, ctx: UserContext, start: datetime, end: datetime, *, limit: int = 50
    ) -> list[ReminderView]:
        """due_at in [start, end) (UTC), faqat 'active' (hisobotlar uchun)."""
        async with UnitOfWork(self._factory) as uow:
            rows = await ReminderRepository(uow.session, self._clock).between(
                ctx.user_id, start, end, ("active",), limit
            )
            return [ReminderView.of(r) for r in rows]

    async def due_on(self, ctx: UserContext, day: date) -> list[ReminderView]:
        start, end = local_day_bounds_utc(day, ctx.tz)
        return await self.due_between(ctx, start, end)

    async def due_today(self, ctx: UserContext) -> list[ReminderView]:
        return await self.due_on(ctx, to_local(self._clock.now_utc(), ctx.tz).date())

    async def unfinished(self, ctx: UserContext, *, limit: int = 10) -> list[ReminderView]:
        """Yuborilgan, lekin done qilinmagan (bir martalik) eslatmalar."""
        async with UnitOfWork(self._factory) as uow:
            rows = await ReminderRepository(uow.session, self._clock).fired_before(
                ctx.user_id, self._clock.now_utc(), limit
            )
            return [ReminderView.of(r) for r in rows]

    # --- o'zgartirish ---

    async def _load(self, repo: ReminderRepository, ctx: UserContext, rid: int) -> Reminder:
        r = await repo.get(ctx.user_id, rid)
        if r is None:
            raise ReminderNotFound("eslatma topilmadi")
        return r

    async def done(
        self, ctx: UserContext, reminder_id: int, *, occurrence_due: datetime | None = None
    ) -> DoneResult:
        """Bir martalik: 'done'. Takroriy: joriy occurrence yopiladi, keyingisiga o'tadi.

        `occurrence_due`: tugma bosilgan xabardagi occurrence due_at (UTC). Takroriyda u
        `r.due_at` dan KICHIK bo'lsa, o'sha occurrence allaqachon yuborilib seriya o'tib
        bo'lgan: qayta o'tkazilmaydi, keyingi occurrence fire'lari tegilmaydi (faqat snooze
        fire'lari bekor)."""
        if occurrence_due is not None and occurrence_due.tzinfo is None:
            occurrence_due = occurrence_due.replace(tzinfo=UTC)
        now = self._clock.now_utc()
        async with UnitOfWork(self._factory) as uow:
            repo = ReminderRepository(uow.session, self._clock)
            r = await self._load(repo, ctx, reminder_id)
            if r.status == "done":
                return DoneResult(ReminderView.of(r), None)
            if (
                r.rrule is not None
                and occurrence_due is not None
                and occurrence_due.replace(second=0, microsecond=0)
                < _utc(r.due_at).replace(second=0, microsecond=0)
            ):
                await repo.skip_pending(r.id, only_snooze=True)
                return DoneResult(ReminderView.of(r), r.due_at)
            await repo.skip_pending(r.id)
            nxt: datetime | None = None
            if r.rrule is not None:
                nxt = await advance_series(repo, r, now)
            else:
                r.status = "done"
                r.updated_at = now
            return DoneResult(ReminderView.of(r), nxt)

    async def delete(self, ctx: UserContext, reminder_id: int) -> bool:
        """Hard delete (fire'lar CASCADE). Topilmasa False."""
        async with UnitOfWork(self._factory) as uow:
            return await ReminderRepository(uow.session, self._clock).delete(
                ctx.user_id, reminder_id
            )

    async def snooze(
        self,
        ctx: UserContext,
        reminder_id: int,
        *,
        minutes: int | None = None,
        until_local: datetime | None = None,
    ) -> datetime:
        """Yangi 'vaqtida' fire (UTC qaytaradi). Bir martalik: eski fire'lar bekor, due_at
        suriladi. Takroriy: seriya buzilmaydi, qo'shimcha bitta fire."""
        if (minutes is None) == (until_local is None):
            raise InvalidReminder("minutes yoki until_local (faqat bittasi) kerak")
        now = self._clock.now_utc()
        if minutes is not None:
            if not 1 <= minutes <= MAX_SNOOZE_MINUTES:
                raise InvalidReminder("snooze 1 daqiqadan 7 kungacha")
            new_at = (now + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
            if new_at <= now:
                new_at += timedelta(minutes=1)
        else:
            assert until_local is not None  # noqa: S101
            if until_local.tzinfo is not None:
                raise InvalidReminder("until_local naive (mahalliy) bo'lishi kerak")
            new_at = local_to_utc(until_local, ctx.tz)
            if new_at <= now:
                raise InvalidReminder("vaqt o'tmishda")
        async with UnitOfWork(self._factory) as uow:
            repo = ReminderRepository(uow.session, self._clock)
            r = await self._load(repo, ctx, reminder_id)
            if r.status in ("done", "cancelled"):
                raise InvalidReminder("bajarilgan eslatmani kechiktirib bo'lmaydi")
            if r.rrule is None:
                await repo.skip_pending(r.id)
                r.due_at = new_at
            else:
                await repo.skip_pending(r.id, only_snooze=True)
            r.status = "active"
            r.updated_at = now
            await repo.add_fires(r.id, [(0, new_at)], is_snooze=True, revive=ANY_STATUS)
        return new_at

    async def snooze_preset(
        self, ctx: UserContext, reminder_id: int, preset: SnoozePreset
    ) -> datetime:
        """S2 tugmalari: 10 daqiqa / 1 soat / ertaga 09:00 (mahalliy)."""
        if preset == "10m":
            return await self.snooze(ctx, reminder_id, minutes=10)
        if preset == "1h":
            return await self.snooze(ctx, reminder_id, minutes=60)
        local_now = to_local(self._clock.now_utc(), ctx.tz)
        tomorrow = (local_now + timedelta(days=1)).replace(
            hour=TOMORROW_HOUR, minute=0, second=0, microsecond=0, tzinfo=None
        )
        return await self.snooze(ctx, reminder_id, until_local=tomorrow)

    async def set_offsets(
        self, ctx: UserContext, reminder_id: int, offsets: Sequence[int]
    ) -> ReminderView:
        """Reminder bo'yicha offsetlarni almashtiradi (masalan [-30, 0]); joriy occurrence
        fire'lari qayta rejalanadi."""
        offs = normalize_offsets(offsets)
        now = self._clock.now_utc()
        async with UnitOfWork(self._factory) as uow:
            repo = ReminderRepository(uow.session, self._clock)
            r = await self._load(repo, ctx, reminder_id)
            if r.status != "active":
                raise InvalidReminder("faqat rejadagi eslatma offsetini o'zgartirish mumkin")
            r.offsets = offs
            r.updated_at = now
            await repo.skip_pending(r.id, only_snooze=False)
            await repo.add_fires(
                r.id, plan_fires(r.due_at, offs, ZoneInfo(r.tz), now), revive=("skipped",)
            )
            return ReminderView.of(r)
