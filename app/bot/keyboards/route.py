"""Matn yo'naltirish tugmalari (xarajatmi yoki eslatma?).

callback_data: `rt:<fin|rem|no>:<pending_id>:<owner_id>` (<=64 bayt)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from aiogram.filters import BaseFilter
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.i18n import t
from app.core.context import UserContext


class RouteChoice(StrEnum):
    FINANCE = "fin"
    REMINDER = "rem"
    CANCEL = "no"


class RouteCb(CallbackData, prefix="rt"):
    choice: RouteChoice
    pending_id: str
    owner_id: int


def route_keyboard(pending_id: str, owner_id: int, *, locale: str = "uz") -> InlineKeyboardMarkup:
    def btn(choice: RouteChoice, key: str) -> InlineKeyboardButton:
        cb = RouteCb(choice=choice, pending_id=pending_id, owner_id=owner_id)
        return InlineKeyboardButton(text=t(key, locale), callback_data=cb.pack())

    builder = InlineKeyboardBuilder()
    builder.row(
        btn(RouteChoice.FINANCE, "route.btn_finance"),
        btn(RouteChoice.REMINDER, "route.btn_reminder"),
        btn(RouteChoice.CANCEL, "btn.cancel"),
    )
    return builder.as_markup()


class RouteOwnerFilter(BaseFilter):
    async def __call__(
        self, query: CallbackQuery, callback_data: RouteCb, user_ctx: UserContext | None = None
    ) -> bool | dict[str, Any]:
        return user_ctx is not None and callback_data.owner_id == user_ctx.user_id
