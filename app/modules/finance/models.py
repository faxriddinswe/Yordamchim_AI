"""finance_categories, finance_entries, budgets, budget_alerts (DB_SCHEMA.md; migratsiya 0004).

Pul: integer minor-unit (`amount_minor`, UZS uchun x100), float YO'Q. Vaqt: UTC.
Karta raqami / CVV uchun ustun YO'Q; `note` saqlashdan oldin maskalanadi (qarang parser).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, PkType

KINDS = ("income", "expense")
SOURCES = ("text", "voice", "manual", "import", "auto")
ENTRY_STATUSES = ("pending", "confirmed")


class FinanceCategory(Base):
    """Kategoriya. `code` NULL emas = standart kategoriya (nomi o'zgarsa ham kalit so'z xaritasi
    ishlayveradi); NULL = foydalanuvchi qo'shgan. Arxivlangan kategoriya yangi yozuvga berilmaydi,
    eski yozuvlar saqlanadi."""

    __tablename__ = "finance_categories"
    __table_args__ = (
        CheckConstraint("kind IN ('income','expense')", name="kind_values"),
        UniqueConstraint("user_id", "name", "kind"),
        Index("ix_finance_categories_user_id_kind", "user_id", "kind"),
    )

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(7), nullable=False)
    code: Mapped[str | None] = mapped_column(String(24), nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False)


class FinanceEntry(Base):
    __tablename__ = "finance_entries"
    __table_args__ = (
        CheckConstraint("kind IN ('income','expense')", name="kind_values"),
        CheckConstraint(
            "source IN ('text','voice','manual','import','auto')", name="source_values"
        ),
        CheckConstraint("status IN ('pending','confirmed')", name="status_values"),
        CheckConstraint("amount_minor > 0", name="amount_positive"),
        UniqueConstraint("user_id", "idempotency_key"),
        Index("ix_finance_entries_user_id_occurred_at", "user_id", "occurred_at"),
        Index(
            "ix_finance_entries_user_id_category_id_occurred_at",
            "user_id",
            "category_id",
            "occurred_at",
        ),
    )

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(7), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_categories.id", ondelete="SET NULL"), nullable=True
    )
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="text")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(9), nullable=False, default="confirmed")
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False)
    updated_at: Mapped[datetime] = mapped_column(nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)


class Budget(Base):
    """Oylik limit. `category_id` NULL = umumiy chiqim limiti. Bir (user, category) uchun bitta."""

    __tablename__ = "budgets"
    __table_args__ = (
        CheckConstraint("period IN ('month')", name="period_values"),
        CheckConstraint("limit_minor > 0", name="limit_positive"),
        UniqueConstraint("user_id", "category_id", "period"),
    )

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("finance_categories.id", ondelete="CASCADE"), nullable=True
    )
    period: Mapped[str] = mapped_column(String(5), nullable=False, default="month")
    limit_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(nullable=False)


class BudgetAlert(Base):
    """(budget, oy boshi, chegara) uchun BIR marta yuborilgan alert (restart-safe, UNIQUE)."""

    __tablename__ = "budget_alerts"
    __table_args__ = (UniqueConstraint("budget_id", "period_start", "threshold_pct"),)

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    budget_id: Mapped[int] = mapped_column(
        ForeignKey("budgets.id", ondelete="CASCADE"), nullable=False
    )
    period_start: Mapped[date] = mapped_column(Date, nullable=False)  # mahalliy oy 1-kuni
    threshold_pct: Mapped[int] = mapped_column(Integer, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(nullable=False)
