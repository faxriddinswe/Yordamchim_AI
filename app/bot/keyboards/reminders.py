"""Eslatma tugmalari. callback_data: faqat amal + reminder_id (matn YO'Q, <=64 bayt)."""

from __future__ import annotations

from enum import StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.i18n import t
from app.modules.reminders.api import FireMessage


class ReminderAction(StrEnum):
    DONE = "done"
    SNOOZE_10M = "s10"
    SNOOZE_1H = "s1h"
    SNOOZE_TOMORROW = "stm"
    DELETE = "del"


class ReminderCb(CallbackData, prefix="rm"):
    action: ReminderAction
    reminder_id: int
    due: int = 0  # occurrence due_at (epoch soniya); 0 = noma'lum (ro'yxat tugmalari)


def _btn(
    action: ReminderAction, reminder_id: int, key: str, locale: str, due: int = 0
) -> InlineKeyboardButton:
    cb = ReminderCb(action=action, reminder_id=reminder_id, due=due)
    return InlineKeyboardButton(text=t(key, locale), callback_data=cb.pack())


def reminder_keyboard(
    reminder_id: int, *, locale: str = "uz", due: int = 0
) -> InlineKeyboardMarkup:
    a = ReminderAction
    b = InlineKeyboardBuilder()
    b.row(
        _btn(a.DONE, reminder_id, "btn.done", locale, due),
        _btn(a.SNOOZE_10M, reminder_id, "btn.snooze_10m", locale, due),
        _btn(a.SNOOZE_1H, reminder_id, "btn.snooze_1h", locale, due),
    )
    b.row(
        _btn(a.SNOOZE_TOMORROW, reminder_id, "btn.snooze_tomorrow", locale, due),
        _btn(a.DELETE, reminder_id, "btn.delete", locale, due),
    )
    return b.as_markup()


def list_keyboard(reminder_ids: list[int], *, locale: str = "uz") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for rid in reminder_ids[:10]:
        b.row(
            InlineKeyboardButton(
                text=f"#{rid} " + t("btn.done", locale),
                callback_data=ReminderCb(action=ReminderAction.DONE, reminder_id=rid).pack(),
            ),
            InlineKeyboardButton(
                text=f"#{rid} " + t("btn.delete", locale),
                callback_data=ReminderCb(action=ReminderAction.DELETE, reminder_id=rid).pack(),
            ),
        )
    return b.as_markup()


def reminder_markup(msg: FireMessage) -> InlineKeyboardMarkup:
    """`TelegramNotifier(bot, reminder_markup=...)` hook'i."""
    return reminder_keyboard(msg.reminder_id, due=int(msg.due_at.timestamp()))
