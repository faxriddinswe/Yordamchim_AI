"""Gmail jadvallari (revision 0005).

Maxfiylik (BRIEF): email TANASI hech qachon saqlanmaydi. `email_items` faqat message id, sender,
subject, tasnif va qisqa xulosa. Sezgir (bank/OTP/parol) xatlar uchun sender/subject/summary
NULL: faqat `sensitive=True` belgisi va qoida sababi saqlanadi (mazmunsiz).
Token: `gmail_accounts.token_encrypted` = Fernet(JSON); ochiq token DBda yo'q.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, PkType

ACCOUNT_STATUSES = ("connected", "reauth_required")
EMAIL_CATEGORIES = ("important", "other", "ignore")


class GmailAccount(Base):
    __tablename__ = "gmail_accounts"
    __table_args__ = (
        UniqueConstraint("user_id"),
        CheckConstraint("status IN ('connected','reauth_required')", name="status_values"),
    )

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    email_masked: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="connected")
    scopes: Mapped[str] = mapped_column(String(255), nullable=False)
    token_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    access_expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    refresh_obtained_at: Mapped[datetime] = mapped_column(nullable=False)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    connected_at: Mapped[datetime] = mapped_column(nullable=False)
    updated_at: Mapped[datetime] = mapped_column(nullable=False)


class GmailState(Base):
    __tablename__ = "gmail_state"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    history_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_full_sync_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)


class EmailItem(Base):
    __tablename__ = "email_items"
    __table_args__ = (
        UniqueConstraint("user_id", "gmail_message_id"),
        CheckConstraint("category IN ('important','other','ignore')", name="category_values"),
        Index("ix_email_items_user_id_received_at", "user_id", "received_at"),
        Index("ix_email_items_user_id_category_notified_at", "user_id", "category", "notified_at"),
        Index("ix_email_items_user_id_content_hash", "user_id", "content_hash"),
    )

    id: Mapped[int] = mapped_column(PkType, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    gmail_message_id: Mapped[str] = mapped_column(String(64), nullable=False)
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sender: Mapped[str | None] = mapped_column(String(200), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(300), nullable=True)
    received_at: Mapped[datetime] = mapped_column(nullable=False)
    category: Mapped[str] = mapped_column(String(10), nullable=False)
    summary: Mapped[str | None] = mapped_column(String(300), nullable=True)
    filter_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    llm_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tag: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # HMAC-SHA256(kalit, sender|subject|snippet): dublikat/kesh uchun; kontentni tiklab bo'lmaydi
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notified_at: Mapped[datetime | None] = mapped_column(nullable=True)
    # Authentication-Results: From domeniga mos dmarc/dkim/spf pass (P34-M3); False = push yo'q
    auth_pass: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False)
