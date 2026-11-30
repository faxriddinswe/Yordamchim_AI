"""Eslatma oqimi: matn -> servis chaqiruvi -> javob. Biznes qoidalar ReminderService'da.

Fallback qoidasi (docs/handoff/bot-ux-engineer.md): boshqa handlerga mos kelmagan oddiy matn
1) `looks_like_reminder` arzon filtridan o'tmasa -> "tushunmadim" (LLM YO'Q);
2) o'tsa -> `ReminderService.create_from_text`: avval qoidaviy parser; ishonch >= 0.8 bo'lsa LLM
   chaqirilmaydi; past bo'lsa parser LLM'ni BIR marta chaqiradi (qayta urinish yo'q);
3) ishonch past -> pending_actions + [Confirm]/[Edit]; vaqt topilmasa -> vaqt so'raladi.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.bot.i18n import t
from app.bot.keyboards.confirm import ConfirmAction, confirm_keyboard
from app.bot.keyboards.reminders import ReminderAction
from app.bot.parsing import looks_like_reminder, parse_offsets
from app.bot.services.confirmations import ConfirmationService
from app.bot.services.pending import PendingStore
from app.bot.services.reply import Reply
from app.bot.states import REMINDER_EDIT_STATE
from app.core.context import UserContext
from app.core.errors import ValidationFailed
from app.core.repositories import ClaimedAction
from app.modules.reminders.api import (
    InvalidReminder,
    ReminderNotFound,
    ReminderParseFailed,
    ReminderService,
    ReminderView,
    format_reminder_line,
)

KIND = "reminder.create"


class ReminderFlow:
    def __init__(
        self, reminders: ReminderService, pending: PendingStore, confirmations: ConfirmationService
    ) -> None:
        self._reminders = reminders
        self._pending = pending
        confirmations.register(KIND, self._on_confirm)

    async def submit(
        self, ctx: UserContext, text: str, *, message_id: int, gate: bool = True
    ) -> Reply:
        loc = ctx.locale
        if gate and not looks_like_reminder(text):
            return Reply(t("reminder.not_understood", loc))
        try:
            out = await self._reminders.create_from_text(
                ctx, text, idempotency_key=f"tg:{message_id}"
            )
        except ReminderParseFailed as exc:
            key = "reminder.needs_time" if exc.reason == "needs_time" else "reminder.not_understood"
            return Reply(t(key, loc))
        except InvalidReminder:
            return Reply(t("reminder.invalid", loc))
        if out.reminder is not None:
            return Reply(self._created_text(ctx, out.reminder))
        p = out.parsed
        if p.due_local is None:
            return Reply(t("reminder.needs_time", loc))
        payload: dict[str, Any] = {
            "text": p.text,
            "due_local": p.due_local.isoformat(),
            "recurrence": p.recurrence,
        }
        pid = await self._pending.create(ctx.user_id, KIND, payload)
        return Reply(
            t("reminder.confirm_ask", loc, when=f"{p.due_local:%Y-%m-%d %H:%M}", text=p.text),
            confirm_keyboard(pid, ctx.user_id, locale=loc),
        )

    async def _on_confirm(
        self, ctx: UserContext, action: ConfirmAction, claimed: ClaimedAction
    ) -> Reply:
        loc = ctx.locale
        if action is ConfirmAction.CANCEL:
            return Reply(t("confirm.cancelled", loc))
        if action is ConfirmAction.EDIT:
            return Reply(t("reminder.edit_prompt", loc), await_state=REMINDER_EDIT_STATE)
        p = claimed.payload
        try:
            view = await self._reminders.create(
                ctx,
                text=str(p["text"]),
                due_local=datetime.fromisoformat(str(p["due_local"])),
                recurrence=p.get("recurrence"),
                idempotency_key=f"pend:{claimed.id}",
            )
        except InvalidReminder:
            return Reply(t("reminder.invalid", loc))
        return Reply(self._created_text(ctx, view))

    @staticmethod
    def _created_text(ctx: UserContext, view: ReminderView) -> str:
        line = format_reminder_line(view.text, view.due_at, ctx.tz, view.rrule)
        return t("reminder.created", ctx.locale, line=line, id=view.id)

    # --- tugmalar (eslatma xabari / ro'yxat) ---

    async def act(
        self, ctx: UserContext, action: ReminderAction, reminder_id: int, *, due_ts: int = 0
    ) -> str:
        loc = ctx.locale
        try:
            if action is ReminderAction.DONE:
                occ = datetime.fromtimestamp(due_ts, UTC) if due_ts > 0 else None
                res = await self._reminders.done(ctx, reminder_id, occurrence_due=occ)
                return t("reminder.done_next" if res.next_due_at else "reminder.done", loc)
            if action is ReminderAction.DELETE:
                ok = await self._reminders.delete(ctx, reminder_id)
                return t("reminder.deleted" if ok else "reminder.not_found", loc)
            preset = {
                ReminderAction.SNOOZE_10M: "10m",
                ReminderAction.SNOOZE_1H: "1h",
                ReminderAction.SNOOZE_TOMORROW: "tomorrow",
            }[action]
            await self._reminders.snooze_preset(ctx, reminder_id, preset)  # type: ignore[arg-type]
            return t("reminder.snoozed", loc)
        except ReminderNotFound:
            return t("reminder.not_found", loc)
        except InvalidReminder:
            return t("reminder.invalid", loc)

    async def set_offsets(self, ctx: UserContext, raw_id: str, raw_offsets: str) -> str:
        loc = ctx.locale
        if not raw_id.isdigit():
            return t("reminder.offsets_usage", loc)
        try:
            view = await self._reminders.set_offsets(ctx, int(raw_id), parse_offsets(raw_offsets))
        except ValidationFailed:
            return t("reminder.offsets_usage", loc)
        except ReminderNotFound:
            return t("reminder.not_found", loc)
        except InvalidReminder:
            return t("reminder.invalid", loc)
        return t("reminder.offsets_set", loc, id=view.id, count=len(view.offsets))

    async def render_list(self, ctx: UserContext) -> tuple[str, list[ReminderView]]:
        items = await self._reminders.list_active(ctx, limit=20)
        if not items:
            return t("reminder.list_empty", ctx.locale), []
        lines = [t("reminder.list_title", ctx.locale)]
        lines += [
            f"#{v.id} " + format_reminder_line(v.text, v.due_at, ctx.tz, v.rrule) for v in items
        ]
        lines += ["", t("reminder.list_hint", ctx.locale)]
        return "\n".join(lines), items
