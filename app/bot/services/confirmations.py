"""[Confirm]/[Edit]/[Cancel] callbacklarini pending_actions.kind bo'yicha yo'naltiradi.

Claim bir martalik: ikki marta bosish yoki eskirgan tugma -> `confirm.stale`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from app.bot.i18n import t
from app.bot.keyboards.confirm import ConfirmAction
from app.bot.services.pending import PendingStore
from app.bot.services.reply import Reply
from app.core.context import UserContext
from app.core.repositories import ClaimedAction

ConfirmHandler = Callable[[UserContext, ConfirmAction, ClaimedAction], Awaitable[Reply]]


class ConfirmationService:
    def __init__(self, pending: PendingStore) -> None:
        self._pending = pending
        self._handlers: dict[str, ConfirmHandler] = {}

    def register(self, kind: str, handler: ConfirmHandler) -> None:
        self._handlers[kind] = handler

    async def handle(self, ctx: UserContext, action: ConfirmAction, pending_id: str) -> Reply:
        claimed = await self._pending.claim(ctx.user_id, pending_id)
        if claimed is None:
            return Reply(t("confirm.stale", ctx.locale))
        handler = self._handlers.get(claimed.kind)
        if handler is None:
            return Reply(t("confirm.stale", ctx.locale))
        return await handler(ctx, action, claimed)
