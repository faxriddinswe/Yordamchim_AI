"""Egasiga xizmat xabarlari. Byudjet hook'i: `BudgetEvent` -> Telegram xabar.

Hook xato bersa istisno ko'tariladi: `BudgetGuard` uni ushlaydi, xabarni "yuborilmagan" deb
qoldiradi va keyingi chaqiruvda qayta urinadi. Summalar faqat xabarda, logga yozilmaydi.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from aiogram import Bot

from app.bot.i18n import t
from app.llm.budget import BudgetEvent


def format_budget_event(ev: BudgetEvent, locale: str = "uz") -> str:
    return t(
        f"budget.{ev.kind}",
        locale,
        month=ev.month,
        spent=f"{ev.spent_usd:.2f}",
        limit=f"{ev.limit_usd:.2f}",
    )


def make_budget_hook(
    bot: Bot, owner_chat_id: int, locale: str = "uz"
) -> Callable[[BudgetEvent], Awaitable[None]]:
    async def hook(ev: BudgetEvent) -> None:
        await bot.send_message(owner_chat_id, format_budget_event(ev, locale))

    return hook
