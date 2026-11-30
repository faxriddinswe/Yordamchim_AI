"""Notes DB qatlami. Har metod user_id oladi. FTS5 triggerlar orqali avtomatik sinxron."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DatabaseError
from app.modules.notes.models import Note, NoteTag


@dataclass(frozen=True, slots=True)
class NoteRow:
    id: int
    body: str
    tags: tuple[str, ...]
    created_at: datetime


class NotesRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def _tags_for(self, ids: Sequence[int]) -> dict[int, list[str]]:
        if not ids:
            return {}
        res = await self._s.execute(
            select(NoteTag.note_id, NoteTag.tag)
            .where(NoteTag.note_id.in_(ids))
            .order_by(NoteTag.tag)
        )
        out: dict[int, list[str]] = {}
        for nid, tag in res.all():
            out.setdefault(int(nid), []).append(tag)
        return out

    async def _rows(self, notes: Sequence[Note]) -> list[NoteRow]:
        tags = await self._tags_for([n.id for n in notes])
        return [NoteRow(n.id, n.body, tuple(tags.get(n.id, [])), n.created_at) for n in notes]

    async def add(
        self, user_id: int, body: str, search_text: str, tags: Sequence[str], now: datetime
    ) -> NoteRow:
        note = Note(
            user_id=user_id, body=body, search_text=search_text, created_at=now, updated_at=now
        )
        self._s.add(note)
        await self._s.flush()
        for tag in tags:
            self._s.add(NoteTag(note_id=note.id, tag=tag))
        await self._s.flush()
        return NoteRow(note.id, body, tuple(sorted(tags)), now)

    async def get(self, user_id: int, note_id: int) -> NoteRow | None:
        res = await self._s.execute(select(Note).where(Note.user_id == user_id, Note.id == note_id))
        note = res.scalar_one_or_none()
        return (await self._rows([note]))[0] if note else None

    def _tag_filter(self, tags: Sequence[str]) -> list[object]:
        return [Note.id.in_(select(NoteTag.note_id).where(NoteTag.tag == t)) for t in tags]

    async def list_recent(
        self, user_id: int, *, limit: int, offset: int, tags: Sequence[str] = ()
    ) -> list[NoteRow]:
        stmt = (
            select(Note)
            .where(Note.user_id == user_id, *self._tag_filter(tags))  # type: ignore[arg-type]
            .order_by(Note.created_at.desc(), Note.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return await self._rows((await self._s.execute(stmt)).scalars().all())

    async def search(
        self, user_id: int, fts_query: str, *, limit: int, tags: Sequence[str] = ()
    ) -> list[NoteRow]:
        """`fts_query` ALLAQACHON tozalangan (build_fts_query), bind parametr sifatida beriladi."""
        if self._s.get_bind().dialect.name != "sqlite":
            raise DatabaseError("notes qidiruv: faqat SQLite FTS5 (Postgres keyingi faza)")
        params: dict[str, object] = {"q": fts_query, "uid": user_id, "lim": limit}
        tag_sql = ""
        for i, tag in enumerate(tags):
            tag_sql += f" AND n.id IN (SELECT note_id FROM note_tags WHERE tag = :t{i})"  # noqa: S608
            params[f"t{i}"] = tag
        # faqat o'zgarmas matn + bind nomlari; qiymatlar parametr sifatida
        sql = (
            "SELECT n.id FROM notes_fts JOIN notes n ON n.id = notes_fts.rowid "  # noqa: S608
            "WHERE notes_fts MATCH :q AND n.user_id = :uid"
            + tag_sql
            + " ORDER BY bm25(notes_fts), n.id DESC LIMIT :lim"
        )
        ids_res = await self._s.execute(text(sql), params)
        ids = [int(r[0]) for r in ids_res.all()]
        if not ids:
            return []
        stmt = select(Note).where(Note.user_id == user_id, Note.id.in_(ids))
        by_id = {n.id: n for n in (await self._s.execute(stmt)).scalars().all()}
        ordered = [by_id[i] for i in ids if i in by_id]
        return await self._rows(ordered)

    async def tag_counts(self, user_id: int) -> list[tuple[str, int]]:
        res = await self._s.execute(
            select(NoteTag.tag, func.count())
            .join(Note, Note.id == NoteTag.note_id)
            .where(Note.user_id == user_id)
            .group_by(NoteTag.tag)
            .order_by(func.count().desc(), NoteTag.tag)
        )
        return [(t, int(c)) for t, c in res.all()]

    async def delete(self, user_id: int, note_id: int) -> bool:
        res = await self._s.execute(delete(Note).where(Note.user_id == user_id, Note.id == note_id))
        return bool(getattr(res, "rowcount", 0))

    async def delete_all(self, user_id: int) -> int:
        res = await self._s.execute(delete(Note).where(Note.user_id == user_id))
        return int(getattr(res, "rowcount", 0) or 0)

    async def fts_optimize(self) -> None:
        """P2-M1: FTS5 `'delete'` faqat belgi qo'yadi; `optimize` segmentlarni birlashtirib eski
        tokenlarni (secure_delete bilan) fizik o'chiradi. Faqat SQLite va jadval mavjud bo'lsa."""
        if self._s.get_bind().dialect.name != "sqlite":
            return
        exists = await self._s.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notes_fts'")
        )
        if exists.first() is not None:
            await self._s.execute(text("INSERT INTO notes_fts(notes_fts) VALUES('optimize')"))
