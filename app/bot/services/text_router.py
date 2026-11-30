"""Erkin matnni moliya yoki eslatmaga yo'naltirish (qoida: `app.bot.parsing.route_text`).

- summa + moliya kalit so'zi bor, vaqt ishorasi yo'q -> moliya;
- ikkalasi ham bor -> foydalanuvchidan so'raladi (tugmalar, pending `route.choice`, TTL 15 daq);
- aks holda (`None`) -> eski eslatma fallback'i (`ReminderFlow.submit`, `looks_like_reminder`).
LLM bu qarorda ISHLATILMAYDI.
"""

from __future__ import annotations

from app.bot.i18n import t
from app.bot.keyboards.route import RouteChoice, route_keyboard
from app.bot.parsing import ROUTE_ASK, ROUTE_FINANCE, route_text
from app.bot.services.finance_flow import FinanceFlow
from app.bot.services.pending import PendingStore
from app.bot.services.reminder_flow import ReminderFlow
from app.bot.services.reply import Reply
from app.core.context import UserContext
from app.modules.finance.api import looks_like_expense

KIND = "route.choice"


class TextRouter:
    def __init__(
        self, finance_flow: FinanceFlow, reminder_flow: ReminderFlow, pending: PendingStore
    ) -> None:
        self._fin = finance_flow
        self._rem = reminder_flow
        self._pending = pending

    async def route(self, ctx: UserContext, text: str, *, message_id: int) -> Reply | None:
        """None -> moliya emas: chaqiruvchi eslatma fallback'iga o'tadi."""
        decision = route_text(text, looks_like_expense)
        if decision == ROUTE_FINANCE:
            return await self._fin.add_text(ctx, text, message_id=message_id)
        if decision == ROUTE_ASK:
            pid = await self._pending.create(
                ctx.user_id, KIND, {"text": text, "message_id": message_id}
            )
            return Reply(
                t("route.ask", ctx.locale), route_keyboard(pid, ctx.user_id, locale=ctx.locale)
            )
        return None

    async def resolve(self, ctx: UserContext, choice: RouteChoice, pending_id: str) -> Reply:
        claimed = await self._pending.claim(ctx.user_id, pending_id)
        if claimed is None or claimed.kind != KIND:
            return Reply(t("confirm.stale", ctx.locale))
        if choice is RouteChoice.CANCEL:
            return Reply(t("confirm.cancelled", ctx.locale))
        text = str(claimed.payload["text"])
        mid = int(claimed.payload["message_id"])
        if choice is RouteChoice.FINANCE:
            return await self._fin.add_text(ctx, text, message_id=mid)
        return await self._rem.submit(ctx, text, message_id=mid, gate=False)
