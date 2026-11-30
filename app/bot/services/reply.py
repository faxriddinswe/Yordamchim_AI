"""Handler va bot-servislar orasidagi javob DTO'si."""

from __future__ import annotations

from dataclasses import dataclass

from aiogram.types import InlineKeyboardMarkup


@dataclass(frozen=True, slots=True)
class Reply:
    text: str
    markup: InlineKeyboardMarkup | None = None
    await_state: str | None = None  # handler FSM holatiga o'tadi (masalan "reminder_edit")
