"""Tasdiqlash klaviaturasi va tuzilmali, owner'ga bog'langan callback ma'lumotlari.

callback_data: `cf:<action>:<pending_id>:<owner_id>`; Telegram chegarasi 64 bayt (aiogram
`pack()` oshsa ValueError beradi). Payload callback'da emas: faqat `pending_actions.id`
(String(16), base32; ARCHITECTURE 6.1). `owner_id` = ichki `users.id`; handler
`OwnerBoundFilter` bilan tekshiradi (OwnerOnlyMiddleware'ga qo'shimcha, ikkinchi himoya qatlami).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from aiogram.filters import BaseFilter
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.i18n import t
from app.core.context import UserContext


class ConfirmAction(StrEnum):
    CONFIRM = "ok"
    EDIT = "edit"
    CANCEL = "no"


class ConfirmCb(CallbackData, prefix="cf"):
    action: ConfirmAction
    pending_id: str
    owner_id: int


def confirm_keyboard(
    pending_id: str, owner_id: int, *, locale: str = "uz", with_edit: bool = True
) -> InlineKeyboardMarkup:
    def btn(action: ConfirmAction, key: str) -> InlineKeyboardButton:
        cb = ConfirmCb(action=action, pending_id=pending_id, owner_id=owner_id)
        return InlineKeyboardButton(text=t(key, locale), callback_data=cb.pack())

    builder = InlineKeyboardBuilder()
    row = [btn(ConfirmAction.CONFIRM, "btn.confirm")]
    if with_edit:
        row.append(btn(ConfirmAction.EDIT, "btn.edit"))
    row.append(btn(ConfirmAction.CANCEL, "btn.cancel"))
    builder.row(*row)
    return builder.as_markup()


class OwnerBoundFilter(BaseFilter):
    """Callback ichidagi owner_id joriy `user_ctx.user_id` ga teng bo'lsagina o'tadi."""

    async def __call__(
        self, query: CallbackQuery, callback_data: ConfirmCb, user_ctx: UserContext | None = None
    ) -> bool | dict[str, Any]:
        return user_ctx is not None and callback_data.owner_id == user_ctx.user_id
