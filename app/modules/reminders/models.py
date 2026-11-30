"""reminders va reminder_fires (DB_SCHEMA.md; migratsiya 0002)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, JsonType, PkType

REMINDER_STATUSES = ("active", "fired", "done", "cancelled")
FIRE_STATUSES = ("pending", "sent", "skipped", "failed")


class Reminder(Base):
    """Bir martalik yoki takroriy eslatma.

    - `due_at`: JORIY occurrence (UTC). Takroriyda fire'lar yuborilgach keyingisiga suriladi.
    - `tz`: eslatma yaratilgandagi foydalanuvchi tz (takroriy "09:00" devor soati shu bilan).
    - `series_start_at`: takroriyning birinchi occurrence'i (oy oxiri siljishini oldini oladi).
    - `rrule`: RFC 5545 qismi: "FREQ=DAILY[;INTERVAL=n]" (DAILY|WEEKLY|MONTHLY|YEARLY).
    - `offsets`: daqiqalar ro'yxati (<=0), masalan [-1440, -60, 0].
    - status: active (rejada) | fired (yuborildi, done/snooze kutilmoqda; faqat bir martalik)
      | done | cancelled (hozir ishlatilmaydi: o'chirish hard delete).
    """

    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint("status IN ('active','fired','done','cancelled')", name="status_values"),
        UniqueConstraint("user_id", "idempotency_key"),
        Index("ix_reminders_user_id_status_due_at", "user_id", "status", "due_at"),
    )

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    text: Mapped[str] = mapped_column(String(300), nullable=False)
    due_at: Mapped[datetime] = mapped_column(nullable=False)
    tz: Mapped[str] = mapped_column(String(64), nullable=False)
    rrule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    series_start_at: Mapped[datetime | None] = mapped_column(nullable=True)
    offsets: Mapped[Any] = mapped_column(JsonType, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False)
    updated_at: Mapped[datetime] = mapped_column(nullable=False)


class ReminderFire(Base):
    __tablename__ = "reminder_fires"
    __table_args__ = (
        CheckConstraint("status IN ('pending','sent','skipped','failed')", name="status_values"),
        UniqueConstraint("reminder_id", "offset_minutes", "fire_at"),
        Index("ix_reminder_fires_status_fire_at", "status", "fire_at"),
    )

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    reminder_id: Mapped[int] = mapped_column(
        ForeignKey("reminders.id", ondelete="CASCADE"), nullable=False
    )
    offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    fire_at: Mapped[datetime] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(nullable=True)
    tg_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_snooze: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
