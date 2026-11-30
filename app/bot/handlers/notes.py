"""Qaydlar handlerlari: /note, /notes, /find, /delnote va "Saqla: ..." matni."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.bot.i18n import t
from app.core.context import UserContext
from app.core.errors import ValidationFailed
from app.core.tz import format_local
from app.modules.notes.service import Note, NotesService

PREVIEW = 200


def format_notes(notes: list[Note], ctx: UserContext, title_key: str) -> str:
    lines = [t(title_key, ctx.locale)]
    for n in notes:
        body = n.body if len(n.body) <= PREVIEW else n.body[:PREVIEW] + "..."
        tags = " ".join(f"#{x}" for x in n.tags)
        head = f"#{n.id} ({format_local(n.created_at, ctx.tz)})"
        lines.append(f"{head} {body}" + (f"\n{tags}" if tags else ""))
    return "\n\n".join(lines)


async def _save(message: Message, ctx: UserContext, notes: NotesService, body: str) -> None:
    try:
        note = await notes.save(ctx.user_id, body)
    except ValidationFailed as exc:
        key = "note.too_long" if exc.code == "note_too_long" else "note.empty"
        await message.answer(t(key, ctx.locale))
        return
    await message.answer(t("note.saved", ctx.locale, id=note.id))


async def cmd_note(
    message: Message, command: CommandObject, user_ctx: UserContext, notes: NotesService
) -> None:
    await _save(message, user_ctx, notes, command.args or "")


async def on_save_text(message: Message, user_ctx: UserContext, notes: NotesService) -> None:
    note = await notes.save_from_message(user_ctx.user_id, message.text or "")
    if note is None:
        raise SkipHandler  # "Saqla:" shaklida emas: keyingi handlerlar (eslatma) ko'radi
    await message.answer(t("note.saved", user_ctx.locale, id=note.id))


async def cmd_notes(
    message: Message, command: CommandObject, user_ctx: UserContext, notes: NotesService
) -> None:
    tag = (command.args or "").strip().lstrip("#") or None
    items = await notes.list_recent(user_ctx.user_id, limit=10, tag=tag)
    if not items:
        await message.answer(t("note.list_empty", user_ctx.locale))
        return
    await message.answer(format_notes(items, user_ctx, "note.list_title"))


async def cmd_find(
    message: Message, command: CommandObject, user_ctx: UserContext, notes: NotesService
) -> None:
    query = (command.args or "").strip()
    if not query:
        await message.answer(t("note.find_usage", user_ctx.locale))
        return
    items = await notes.search(user_ctx.user_id, query, limit=10)
    if not items:
        await message.answer(t("note.find_empty", user_ctx.locale))
        return
    await message.answer(format_notes(items, user_ctx, "note.find_title"))


async def cmd_delnote(
    message: Message, command: CommandObject, user_ctx: UserContext, notes: NotesService
) -> None:
    arg = (command.args or "").strip().lstrip("#")
    if not arg.isdigit():
        await message.answer(t("note.delete_usage", user_ctx.locale))
        return
    ok = await notes.delete(user_ctx.user_id, int(arg))
    await message.answer(t("note.deleted" if ok else "note.not_found", user_ctx.locale))


def build_router() -> Router:
    router = Router(name="notes")
    router.message.register(cmd_note, Command("note"))
    router.message.register(cmd_notes, Command("notes"))
    router.message.register(cmd_find, Command("find"))
    router.message.register(cmd_delnote, Command("delnote"))
    router.message.register(on_save_text, F.text, ~F.text.startswith("/"))
    return router
