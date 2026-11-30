"""`email_items` va `gmail_state` uchun SQL. Har metod user_id oladi; o'z tranzaksiyasida."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import session_scope
from app.core.models import LlmCache
from app.core.repositories import dialect_insert
from app.modules.gmail.models import EmailItem, GmailState

EMAIL_TASK = "email_classify_summarize"


@dataclass(frozen=True, slots=True)
class NewEmailItem:
    message_id: str
    thread_id: str | None
    sender: str | None
    subject: str | None
    received_at: datetime
    category: str
    summary: str | None
    filter_reason: str | None
    sensitive: bool
    llm_used: bool
    tag: str | None
    content_hash: str | None
    notified_at: datetime | None = None
    auth_pass: bool = False
    labels: frozenset[str] = frozenset()  # DBga yozilmaydi


@dataclass(frozen=True, slots=True)
class CachedClass:
    category: str
    summary: str | None
    tag: str | None


@dataclass(frozen=True, slots=True)
class StateView:
    history_id: str | None
    last_synced_at: datetime | None
    last_full_sync_at: datetime | None
    last_error_code: str | None


class EmailRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory

    # --- email_items ---

    async def existing_ids(self, user_id: int, ids: Collection[str]) -> set[str]:
        if not ids:
            return set()
        async with session_scope(self._factory) as s:
            found: set[str] = set()
            id_list = list(ids)
            for i in range(0, len(id_list), 500):  # SQLite o'zgaruvchi chegarasi
                res = await s.execute(
                    select(EmailItem.gmail_message_id).where(
                        EmailItem.user_id == user_id,
                        EmailItem.gmail_message_id.in_(id_list[i : i + 500]),
                    )
                )
                found.update(res.scalars().all())
            return found

    async def add_many(self, user_id: int, items: Sequence[NewEmailItem], now: datetime) -> int:
        """Idempotent (UNIQUE(user_id, message_id) -> ON CONFLICT DO NOTHING). Yozilganlar soni."""
        added = 0
        async with session_scope(self._factory) as s:
            for it in items:
                res = await s.execute(
                    dialect_insert(s, EmailItem.__table__)
                    .values(
                        user_id=user_id,
                        gmail_message_id=it.message_id,
                        thread_id=it.thread_id,
                        sender=it.sender,
                        subject=it.subject,
                        received_at=it.received_at,
                        category=it.category,
                        summary=it.summary,
                        filter_reason=it.filter_reason,
                        sensitive=it.sensitive,
                        llm_used=it.llm_used,
                        tag=it.tag,
                        content_hash=it.content_hash,
                        notified_at=it.notified_at,
                        auth_pass=it.auth_pass,
                        created_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=["user_id", "gmail_message_id"])
                )
                added += int(res.rowcount or 0)  # type: ignore[attr-defined]
        return added

    async def find_by_hash(
        self, user_id: int, hashes: Collection[str], since: datetime
    ) -> dict[str, CachedClass]:
        """Shu xeshli oldingi (sezgir bo'lmagan) xatlar tasnifi: dublikat uchun LLM'siz."""
        if not hashes:
            return {}
        async with session_scope(self._factory) as s:
            res = await s.execute(
                select(EmailItem.content_hash, EmailItem.category, EmailItem.summary, EmailItem.tag)
                .where(
                    EmailItem.user_id == user_id,
                    EmailItem.content_hash.in_(list(hashes)),
                    EmailItem.sensitive.is_(False),
                    EmailItem.llm_used.is_(True),
                    EmailItem.created_at >= since,
                )
                .order_by(EmailItem.id.desc())
            )
            out: dict[str, CachedClass] = {}
            for h, cat, summ, tag in res.all():
                if h is not None and h not in out:
                    out[h] = CachedClass(cat, summ, tag)
            return out

    async def unnotified_important(
        self, user_id: int, since: datetime, limit: int
    ) -> list[EmailItem]:
        async with session_scope(self._factory) as s:
            res = await s.execute(
                select(EmailItem)
                .where(
                    EmailItem.user_id == user_id,
                    EmailItem.category == "important",
                    EmailItem.notified_at.is_(None),
                    EmailItem.received_at >= since,
                )
                .order_by(EmailItem.received_at.desc())
                .limit(limit)
            )
            rows = list(res.scalars().all())
            for r in rows:
                s.expunge(r)
            return rows

    async def mark_notified(self, user_id: int, ids: Collection[int], now: datetime) -> None:
        if not ids:
            return
        async with session_scope(self._factory) as s:
            await s.execute(
                update(EmailItem)
                .where(EmailItem.user_id == user_id, EmailItem.id.in_(list(ids)))
                .values(notified_at=now)
            )

    async def mark_all_unnotified_as_notified(
        self, user_id: int, before: datetime, now: datetime
    ) -> int:
        """Eski (<before) hali xabar qilinmagan muhim xatlar: bildirishnomasiz (digestda)."""
        async with session_scope(self._factory) as s:
            res = await s.execute(
                update(EmailItem)
                .where(
                    EmailItem.user_id == user_id,
                    EmailItem.category == "important",
                    EmailItem.notified_at.is_(None),
                    EmailItem.received_at < before,
                )
                .values(notified_at=now)
            )
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def since(
        self,
        user_id: int,
        since: datetime,
        *,
        categories: Collection[str],
        limit: int,
        tag: str | None = None,
    ) -> list[EmailItem]:
        async with session_scope(self._factory) as s:
            q = select(EmailItem).where(
                EmailItem.user_id == user_id,
                EmailItem.received_at >= since,
                EmailItem.category.in_(list(categories)),
                EmailItem.sensitive.is_(False),
            )
            if tag is not None:
                q = q.where(EmailItem.tag == tag)
            res = await s.execute(q.order_by(EmailItem.received_at.desc()).limit(limit))
            rows = list(res.scalars().all())
            for r in rows:
                s.expunge(r)
            return rows

    async def counts_since(self, user_id: int, since: datetime) -> dict[str, int]:
        """{'important','other','ignore','sensitive'} sonlari (mazmunsiz)."""
        async with session_scope(self._factory) as s:
            res = await s.execute(
                select(EmailItem.category, EmailItem.sensitive, func.count())
                .where(EmailItem.user_id == user_id, EmailItem.received_at >= since)
                .group_by(EmailItem.category, EmailItem.sensitive)
            )
            out = {"important": 0, "other": 0, "ignore": 0, "sensitive": 0}
            for cat, sens, n in res.all():
                out["sensitive" if sens else cat] += int(n)
            return out

    async def purge_older_than(self, cutoff: datetime) -> int:
        async with session_scope(self._factory) as s:
            res = await s.execute(delete(EmailItem).where(EmailItem.received_at < cutoff))
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def delete_items(self, user_id: int) -> int:
        async with session_scope(self._factory) as s:
            res = await s.execute(delete(EmailItem).where(EmailItem.user_id == user_id))
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def wipe(self, user_id: int) -> int:
        """`/wipe gmail`: email_items + sinx metama'lumoti (kursor qoladi) + LLM keshidagi
        `email_classify_summarize` xulosalari (kesh user-scoped emas: butun vazifa keshi).
        Token QOLADI (disconnect alohida)."""
        n = await self.delete_items(user_id)
        await self.reset_state_keep_cursor(user_id)
        async with session_scope(self._factory) as s:
            await s.execute(delete(LlmCache).where(LlmCache.task == EMAIL_TASK))
        return n

    # --- gmail_state ---

    async def get_state(self, user_id: int) -> StateView | None:
        async with session_scope(self._factory) as s:
            row = await s.get(GmailState, user_id)
            if row is None:
                return None
            return StateView(
                row.history_id, row.last_synced_at, row.last_full_sync_at, row.last_error_code
            )

    async def save_state(
        self,
        user_id: int,
        *,
        history_id: str | None,
        synced_at: datetime,
        full: bool,
    ) -> None:
        async with session_scope(self._factory) as s:
            row = await s.get(GmailState, user_id)
            if row is None:
                row = GmailState(user_id=user_id)
                s.add(row)
            if history_id is not None:
                row.history_id = history_id
            row.last_synced_at = synced_at
            if full:
                row.last_full_sync_at = synced_at
            row.last_error_code = None

    async def set_error(self, user_id: int, code: str) -> None:
        async with session_scope(self._factory) as s:
            row = await s.get(GmailState, user_id)
            if row is None:
                row = GmailState(user_id=user_id)
                s.add(row)
            row.last_error_code = code[:64]

    async def reset_state_keep_cursor(self, user_id: int) -> int:
        """/wipe: sinx metama'lumotlari tozalanadi, `history_id` kursori QOLADI (u raqam, shaxsiy
        ma'lumot emas; o'chirilsa keyingi sinx so'nggi kunlar xatlarini QAYTA yuklab, wipe'ni
        bekor qilar edi)."""
        async with session_scope(self._factory) as s:
            res = await s.execute(
                update(GmailState)
                .where(GmailState.user_id == user_id)
                .values(last_synced_at=None, last_full_sync_at=None, last_error_code=None)
            )
            return int(res.rowcount or 0)  # type: ignore[attr-defined]

    async def delete_state(self, user_id: int) -> int:
        async with session_scope(self._factory) as s:
            res = await s.execute(delete(GmailState).where(GmailState.user_id == user_id))
            return int(res.rowcount or 0)  # type: ignore[attr-defined]
