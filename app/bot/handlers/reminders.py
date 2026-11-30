"""Eslatma handlerlari: /remind, /reminders, /offsets, tugmalar, [Edit] holati va fallback matn.

Fallback matn handleri (`on_free_text`) feature routerlari ichida OXIRGI ulanadi (qoida:
app/bot/services/reminder_flow.py docstring).
"""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.i18n import t
from app.bot.keyboards.reminders import ReminderCb, list_keyboard
from app.bot.services.reminder_flow import ReminderFlow
from app.bot.states import ReminderEdit
from app.core.context import UserContext


async def cmd_remind(
    message: Message, command: CommandObject, user_ctx: UserContext, reminder_flow: ReminderFlow
) -> None:
    text = (command.args or "").strip()
    if not text:
        await message.answer(t("reminder.remind_usage", user_ctx.locale))
        return
    reply = await reminder_flow.submit(user_ctx, text, message_id=message.message_id, gate=False)
    await message.answer(reply.text, reply_markup=reply.markup)


async def cmd_reminders(
    message: Message, user_ctx: UserContext, reminder_flow: ReminderFlow
) -> None:
    text, items = await reminder_flow.render_list(user_ctx)
    markup = list_keyboard([v.id for v in items], locale=user_ctx.locale) if items else None
    await message.answer(text, reply_markup=markup)


async def cmd_offsets(
    message: Message, command: CommandObject, user_ctx: UserContext, reminder_flow: ReminderFlow
) -> None:
    parts = (command.args or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.answer(t("reminder.offsets_usage", user_ctx.locale))
        return
    await message.answer(await reminder_flow.set_offsets(user_ctx, parts[0].lstrip("#"), parts[1]))


async def on_reminder_button(
    query: CallbackQuery,
    callback_data: ReminderCb,
    user_ctx: UserContext,
    reminder_flow: ReminderFlow,
) -> None:
    text = await reminder_flow.act(
        user_ctx, callback_data.action, callback_data.reminder_id, due_ts=callback_data.due
    )
    await query.answer(text)
    if isinstance(query.message, Message):
        await query.message.edit_reply_markup(reply_markup=None)


async def on_edit_text(
    message: Message, state: FSMContext, user_ctx: UserContext, reminder_flow: ReminderFlow
) -> None:
    await state.clear()
    reply = await reminder_flow.submit(
        user_ctx, message.text or "", message_id=message.message_id, gate=False
    )
    await message.answer(reply.text, reply_markup=reply.markup)


async def on_free_text(
    message: Message, user_ctx: UserContext, reminder_flow: ReminderFlow
) -> None:
    reply = await reminder_flow.submit(user_ctx, message.text or "", message_id=message.message_id)
    await message.answer(reply.text, reply_markup=reply.markup)


def build_router() -> Router:
    router = Router(name="reminders")
    # [Edit] holatidagi oddiy matn birinchi; buyruqlar (/...) holatni o'zgartirmaydi
    router.message.register(
        on_edit_text, StateFilter(ReminderEdit.waiting), F.text, ~F.text.startswith("/")
    )
    router.message.register(cmd_remind, Command("remind"))
    router.message.register(cmd_reminders, Command("reminders"))
    router.message.register(cmd_offsets, Command("offsets"))
    router.callback_query.register(on_reminder_button, ReminderCb.filter())
    router.message.register(on_free_text, F.text, ~F.text.startswith("/"))
    return router
