"""Qaydlar servisi: bot-ux handlerlari shu interfeysni chaqiradi. Matn mazmuni LOGGA yozilmaydi."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import session_scope, wal_checkpoint_truncate
from app.core.errors import ValidationFailed
from app.core.wipe import WipeRegistry
from app.modules.notes.repository import NoteRow, NotesRepository
from app.modules.notes.text import (
    MAX_BODY,
    build_fts_query,
    extract_note_text,
    extract_tags,
    normalize_tag,
    normalize_text,
    split_query,
)

log = logging.getLogger(__name__)
WIPE_NAME = "notes"


@dataclass(frozen=True, slots=True)
class Note:
    id: int
    body: str
    tags: tuple[str, ...]
    created_at: datetime  # UTC; ko'rsatishda users.tz ga o'tkazing


def _view(r: NoteRow) -> Note:
    return Note(r.id, r.body, r.tags, r.created_at)


class NotesService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], clock: Clock) -> None:
        self._sf = session_factory
        self._clock = clock

    async def save(self, user_id: int, body: str, *, tags: tuple[str, ...] = ()) -> Note:
        """Matnni saqlaydi; `#teg`lar avtomatik ajratiladi. Bo'sh/uzun matn -> ValidationFailed."""
        body = body.strip()
        if not body:
            raise ValidationFailed("qayd matni bo'sh", code="note_empty")
        if len(body) > MAX_BODY:
            raise ValidationFailed("qayd juda uzun", code="note_too_long")
        all_tags = extract_tags(body, tags)
        async with session_scope(self._sf) as s:
            row = await NotesRepository(s).add(
                user_id, body, normalize_text(body), all_tags, self._clock.now_utc()
            )
        log.info("note_saved", extra={"mod": "notes", "note_id": row.id, "tags": len(all_tags)})
        return _view(row)

    async def save_from_message(self, user_id: int, message: str) -> Note | None:
        """ "Saqla: ..." xabarini ajratib saqlaydi; shu shaklda bo'lmasa None (saqlanmaydi)."""
        body = extract_note_text(message)
        return None if body is None else await self.save(user_id, body)

    async def search(
        self, user_id: int, query: str, *, limit: int = 10, tag: str | None = None
    ) -> list[Note]:
        """So'zlar (AND, oxirgisi prefiks) + `#teg` filtri. Foydalanuvchi matni FTS5 sintaksisi
        sifatida HECH QACHON talqin qilinmaydi."""
        limit = max(1, min(limit, 50))
        words, tags = split_query(query)
        if tag and (t := normalize_tag(tag)) and t not in tags:
            tags.append(t)
        async with session_scope(self._sf) as s:
            repo = NotesRepository(s)
            if not words:
                if not tags:
                    return []
                rows = await repo.list_recent(user_id, limit=limit, offset=0, tags=tags)
            else:
                rows = await repo.search(user_id, build_fts_query(words), limit=limit, tags=tags)
        return [_view(r) for r in rows]

    async def list_recent(
        self, user_id: int, *, limit: int = 10, offset: int = 0, tag: str | None = None
    ) -> list[Note]:
        limit = max(1, min(limit, 50))
        tags = [t] if tag and (t := normalize_tag(tag)) else []
        async with session_scope(self._sf) as s:
            rows = await NotesRepository(s).list_recent(
                user_id, limit=limit, offset=max(0, offset), tags=tags
            )
        return [_view(r) for r in rows]

    async def get(self, user_id: int, note_id: int) -> Note | None:
        async with session_scope(self._sf) as s:
            row = await NotesRepository(s).get(user_id, note_id)
        return _view(row) if row else None

    async def tags(self, user_id: int) -> list[tuple[str, int]]:
        async with session_scope(self._sf) as s:
            return await NotesRepository(s).tag_counts(user_id)

    async def delete(self, user_id: int, note_id: int) -> bool:
        async with session_scope(self._sf) as s:
            repo = NotesRepository(s)
            ok = await repo.delete(user_id, note_id)
            if ok:
                await repo.fts_optimize()
        if ok:
            await wal_checkpoint_truncate(self._sf)
        log.info("note_deleted", extra={"mod": "notes", "note_id": note_id, "found": ok})
        return ok

    async def delete_all(self, user_id: int) -> int:
        """`/wipe notes`: foydalanuvchining hamma qaydi (FTS triggerlar bilan). Soni qaytadi."""
        async with session_scope(self._sf) as s:
            repo = NotesRepository(s)
            n = await repo.delete_all(user_id)
            if n:
                await repo.fts_optimize()
        if n:
            await wal_checkpoint_truncate(self._sf)
        log.info("notes_wiped", extra={"mod": "notes", "count": n})
        return n

    def register_wipe(self, registry: WipeRegistry) -> None:
        registry.register(WIPE_NAME, self.delete_all)
