"""Fire'larni yuborish (scheduler poller). ADR-0001 semantikasi:

- atomik claim (lease 120s); crash bo'lsa lease tugagach qayta olinadi (at-least-once);
- yuborishdan keyin DARHOL `sent` (CAS) + keyingi occurrence bitta tranzaksiyada;
  yuborish va yozish orasida crash bo'lsa BITTA dublikat mumkin (qabul qilingan xavf);
- misfire: oldingi offsetlar (<0) 15 daqiqadan ko'p kechiksa `skipped`; offset 0 / snooze 24
  soatgacha "kechikib" belgisi bilan yuboriladi, undan keyin `skipped`;
- xato: eksponensial qayta urinish (30s, 60s), 3 urinishdan keyin `failed` + alert.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.alerts import NullAlerter, OwnerNotifier
from app.core.clock import Clock
from app.core.db import UnitOfWork
from app.modules.reminders.lifecycle import finalize_occurrence
from app.modules.reminders.notifier import FireMessage, ReminderNotifier
from app.modules.reminders.repository import ClaimedFire, ReminderRepository

log = logging.getLogger(__name__)

LEASE = timedelta(seconds=120)
PRE_OFFSET_GRACE = timedelta(minutes=15)
MAIN_GRACE = timedelta(hours=24)
LATE_FLAG_AFTER = timedelta(seconds=120)
MAX_ATTEMPTS = 3
RETRY_BASE_SECONDS = 30
BATCH = 50


class FireProcessor:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        notifier: ReminderNotifier,
        alerts: OwnerNotifier | None = None,
    ) -> None:
        self._factory = session_factory
        self._clock = clock
        self._notifier = notifier
        self._alerts: OwnerNotifier = alerts or NullAlerter()
        self._missed = 0  # joriy tick'da 24 soatdan ko'p kechikib skipped bo'lgan offset-0 soni

    async def process_due(self, now: datetime | None = None) -> int:
        """Scheduler poller: `register_poller("reminders", proc.process_due)`. Ishlanganlar soni."""
        now = now or self._clock.now_utc()
        async with UnitOfWork(self._factory) as uow:
            ids = await ReminderRepository(uow.session, self._clock).due_fire_ids(now, BATCH)
        handled = 0
        self._missed = 0
        for fire_id in ids:
            try:
                if await self._process_one(fire_id, now):
                    handled += 1
            except Exception as exc:  # bitta fire boshqalarni to'xtatmasin
                log.error(
                    "fire_failed",
                    extra={
                        "event": "reminders.fire_error",
                        "fire_id": fire_id,
                        "error_type": type(exc).__name__,
                    },
                )
        if self._missed:
            # matnsiz: faqat soni (maxfiylik); Alerter rate-limit qiladi
            await self._alerts.notify_owner(
                "reminders.missed", f"O'tkazib yuborilgan eslatmalar: {self._missed}"
            )
            self._missed = 0
        return handled

    async def _process_one(self, fire_id: int, now: datetime) -> bool:
        lease_until = now + LEASE
        async with UnitOfWork(self._factory) as uow:
            repo = ReminderRepository(uow.session, self._clock)
            fire = await repo.claim_fire(fire_id, now, lease_until)
            if fire is None:
                return False  # boshqa worker/tick oldi
            reminder = await repo.get_any(fire.reminder_id)
            tg_id = await repo.telegram_id(reminder.user_id) if reminder is not None else None
            if reminder is None or tg_id is None or reminder.status not in ("active", "fired"):
                await repo.finish_fire(fire, status="skipped")
                return True
            msg = FireMessage(
                reminder_id=reminder.id,
                fire_id=fire.id,
                user_id=reminder.user_id,
                telegram_user_id=tg_id,
                text=reminder.text,
                due_at=reminder.due_at,
                tz=reminder.tz,
                offset_minutes=fire.offset_minutes,
                late=(now - fire.fire_at) > LATE_FLAG_AFTER,
                is_snooze=fire.is_snooze,
                recurring=reminder.rrule is not None,
            )
            stale = self._is_stale(fire, now, due_at=reminder.due_at)
            if stale:
                if await repo.finish_fire(fire, status="skipped"):
                    await finalize_occurrence(repo, reminder, now)
                    if fire.offset_minutes == 0:
                        self._missed += 1
                log.info("fire_skipped_late", extra={"event": "reminders.skip", "fire_id": fire.id})
                return True
        # --- tarmoq (DB tranzaksiyasidan tashqarida) ---
        try:
            tg_message_id = await self._notifier.send_reminder(msg)
        except Exception as exc:
            await self._on_send_error(fire, exc)
            return True
        async with UnitOfWork(self._factory) as uow:
            repo = ReminderRepository(uow.session, self._clock)
            done_at = self._clock.now_utc()
            if await repo.finish_fire(
                fire, status="sent", sent_at=done_at, tg_message_id=tg_message_id
            ):
                reminder = await repo.get_any(fire.reminder_id)
                if reminder is not None:
                    await finalize_occurrence(repo, reminder, done_at)
            else:
                log.warning("fire_lease_lost", extra={"event": "reminders.lease_lost"})
        return True

    @staticmethod
    def _is_stale(fire: ClaimedFire, now: datetime, *, due_at: datetime) -> bool:
        late = now - fire.fire_at
        if fire.offset_minutes < 0 and not fire.is_snooze:
            return late > PRE_OFFSET_GRACE or due_at <= now
        return late > MAIN_GRACE

    async def _on_send_error(self, fire: ClaimedFire, exc: Exception) -> None:
        attempts = fire.attempts + 1
        now = self._clock.now_utc()
        log.error(
            "fire_send_failed",
            extra={
                "event": "reminders.send_fail",
                "fire_id": fire.id,
                "attempt": attempts,
                "error_type": type(exc).__name__,
            },
        )
        async with UnitOfWork(self._factory) as uow:
            repo = ReminderRepository(uow.session, self._clock)
            if attempts < MAX_ATTEMPTS:
                delay = RETRY_BASE_SECONDS * 2 ** (attempts - 1)
                await repo.retry_fire(
                    fire, attempts=attempts, retry_at=now + timedelta(seconds=delay)
                )
                return
            if await repo.finish_fire(fire, status="failed", attempts=attempts):
                reminder = await repo.get_any(fire.reminder_id)
                if reminder is not None:
                    await finalize_occurrence(repo, reminder, now)
        await self._alerts.notify_owner(
            "reminders.send", f"Eslatma yuborilmadi ({type(exc).__name__}), {attempts} urinish"
        )
