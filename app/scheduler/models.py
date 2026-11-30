"""`scheduled_jobs` jadvali (DB_SCHEMA.md; ADR-0001)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, PkType

JOB_STATUSES = ("ok", "error", "retry", "misfire_skipped")


class ScheduledJob(Base):
    """Takroriy (cron/interval) yoki bir martalik (ikkalasi NULL) tizim joblari.

    - `ref_id` NOT NULL, standart '' (SQLite UNIQUE NULL'larni farqlaydi).
    - `cron`: "HH:MM" (har kuni) yoki "HH:MM@mon,thu" (haftalik), `users.tz` bo'yicha.
    - `misfire_grace_seconds`: NULL = coalesce (kechiksa ham bir marta bajariladi);
      son = shundan ko'p kechiksa bu davr SKIP qilinadi.
    - `locked_until`: lease; muddati o'tgan lease qayta olinadi (crash o'rtasida).
    """

    __tablename__ = "scheduled_jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "ref_id"),
        CheckConstraint(
            "last_status IS NULL OR last_status IN ('ok','error','retry','misfire_skipped')",
            name="last_status_values",
        ),
        CheckConstraint(
            "interval_seconds IS NULL OR interval_seconds > 0", name="interval_positive"
        ),
        Index("ix_scheduled_jobs_enabled_next_run_at", "enabled", "next_run_at"),
    )

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    ref_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    cron: Mapped[str | None] = mapped_column(String(64), nullable=True)
    interval_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_run_at: Mapped[datetime] = mapped_column(nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    misfire_grace_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
