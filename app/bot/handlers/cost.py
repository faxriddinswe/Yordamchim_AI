"""/cost handleri: `CostReporter` protokoli (adapter: app/bot/cost_reporter.py)."""

from __future__ import annotations

from typing import Protocol

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from app.bot.commands import CommandRegistry
from app.bot.i18n import t
from app.core.context import UserContext


class CostReporter(Protocol):
    async def render_summary(self, user_ctx: UserContext) -> str:
        """Tayyor (formatlangan) oylik xarajat matni; maxfiy ma'lumotsiz."""
        ...


def build_cost_router(reporter: CostReporter, registry: CommandRegistry) -> Router:
    router = Router(name="cost")
    registry.register("cost", "cmd.cost")

    @router.message(Command("cost"))
    async def cmd_cost(message: Message, user_ctx: UserContext | None = None) -> None:
        if user_ctx is None:
            await message.answer(t("cost.unavailable"))
            return
        await message.answer(await reporter.render_summary(user_ctx))

    return router
