"""Erkin matn yo'naltirish: moliya yoki eslatma (qoida: app/bot/parsing.py::route_text).

Bu router `reminders` routeridan OLDIN ulanadi; moliya bo'lmagan matn `SkipHandler` bilan
eslatma fallback'iga o'tadi. [Edit] holatidagi (state != None) matnga tegmaydi.
"""

from __future__ import annotations

from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import StateFilter
from aiogram.types import CallbackQuery, Message

from app.bot.i18n import t
from app.bot.keyboards.route import RouteCb, RouteOwnerFilter
from app.bot.services.text_router import TextRouter
from app.core.context import UserContext


async def on_free_text(message: Message, user_ctx: UserContext, text_router: TextRouter) -> None:
    reply = await text_router.route(user_ctx, message.text or "", message_id=message.message_id)
    if reply is None:
        raise SkipHandler
    await message.answer(reply.text, reply_markup=reply.markup)


async def on_route_choice(
    query: CallbackQuery, callback_data: RouteCb, user_ctx: UserContext, text_router: TextRouter
) -> None:
    reply = await text_router.resolve(user_ctx, callback_data.choice, callback_data.pending_id)
    await query.answer()
    if isinstance(query.message, Message):
        await query.message.edit_text(reply.text, reply_markup=reply.markup)


async def on_foreign_route(query: CallbackQuery, user_ctx: UserContext | None = None) -> None:
    locale = user_ctx.locale if user_ctx else "uz"
    await query.answer(t("confirm.not_yours", locale), show_alert=True)


def build_router() -> Router:
    router = Router(name="routing")
    router.callback_query.register(on_route_choice, RouteCb.filter(), RouteOwnerFilter())
    router.callback_query.register(on_foreign_route, RouteCb.filter())
    router.message.register(on_free_text, StateFilter(None), F.text, ~F.text.startswith("/"))
    return router
