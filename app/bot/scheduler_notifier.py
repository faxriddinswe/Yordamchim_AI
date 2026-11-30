"""Scheduler/reminders/reports uchun Telegram adapteri (`TextSender` va `ReminderNotifier`).

bot-ux: eslatma xabariga Snooze/Done/Delete tugmalari kerak bo'lsa `reminder_markup` hook'ini
bering (callback_data faqat `reminder_id` va amal, <=64 bayt, matn YO'Q).
"""

from __future__ import annotations

from collections.abc import Callable

from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup

from app.modules.reminders.notifier import FireMessage
from app.modules.reminders.texts import format_fire

MAX_TEXT = 4000  # Telegram limiti 4096
MAX_CAPTION = 1000  # Telegram caption limiti 1024

MarkupFactory = Callable[[FireMessage], InlineKeyboardMarkup | None]


class TelegramNotifier:
    def __init__(self, bot: Bot, *, reminder_markup: MarkupFactory | None = None) -> None:
        self._bot = bot
        self._markup = reminder_markup

    async def send_text(self, telegram_user_id: int, text: str) -> int | None:
        msg = await self._bot.send_message(telegram_user_id, text[:MAX_TEXT])
        return msg.message_id

    async def send_reminder(self, msg: FireMessage) -> int | None:
        markup = self._markup(msg) if self._markup is not None else None
        sent = await self._bot.send_message(
            msg.telegram_user_id, format_fire(msg)[:MAX_TEXT], reply_markup=markup
        )
        return sent.message_id

    async def send_photo(self, telegram_user_id: int, photo: bytes, caption: str) -> int | None:
        """PNG rasm (moliya diagrammasi). Caption/rasm mazmuni log'ga YOZILMAYDI."""
        sent = await self._bot.send_photo(
            telegram_user_id,
            BufferedInputFile(photo, filename="chart.png"),
            caption=caption[:MAX_CAPTION],
        )
        return sent.message_id
