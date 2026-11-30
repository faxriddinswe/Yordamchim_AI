"""FSM holatlari (MemoryStorage: restartda yo'qoladi, bu qabul qilingan: oddiy [Edit] oqimi)."""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class ReminderEdit(StatesGroup):
    waiting = State()


REMINDER_EDIT_STATE = "reminder_edit"


class FinanceEdit(StatesGroup):
    waiting = State()


FINANCE_EDIT_STATE = "finance_edit"
