"""Umumiy [Confirm]/[Edit]/[Cancel] callback handleri (kind bo'yicha yo'naltirish servisda)."""

from __future__ import annotations

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.i18n import t
from app.bot.keyboards.confirm import ConfirmCb, OwnerBoundFilter
from app.bot.services.confirmations import ConfirmationService
from app.bot.states import FINANCE_EDIT_STATE, REMINDER_EDIT_STATE, FinanceEdit, ReminderEdit
from app.core.context import UserContext


async def on_confirm(
    query: CallbackQuery,
    callback_data: ConfirmCb,
    user_ctx: UserContext,
    confirmations: ConfirmationService,
    state: FSMContext,
) -> None:
    reply = await confirmations.handle(user_ctx, callback_data.action, callback_data.pending_id)
    await query.answer()
    if reply.await_state == REMINDER_EDIT_STATE:
        await state.set_state(ReminderEdit.waiting)
    elif reply.await_state == FINANCE_EDIT_STATE:
        await state.set_state(FinanceEdit.waiting)
    if isinstance(query.message, Message):
        await query.message.edit_text(reply.text, reply_markup=reply.markup)


async def on_foreign_confirm(query: CallbackQuery, user_ctx: UserContext | None = None) -> None:
    locale = user_ctx.locale if user_ctx else "uz"
    await query.answer(t("confirm.not_yours", locale), show_alert=True)


def build_router() -> Router:
    router = Router(name="confirm")
    router.callback_query.register(on_confirm, ConfirmCb.filter(), OwnerBoundFilter())
    router.callback_query.register(on_foreign_confirm, ConfirmCb.filter())
    return router
