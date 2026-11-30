"""Moliya oqimi: matn/buyruq -> FinanceService chaqiruvi -> javob (Reply). Biznes qoidalar
`app.modules.finance` da; bu yerda faqat argumentlarni o'qish va formatlash.

Tasdiq: `finance.stash` -> [Confirm]/[Edit]/[Cancel]. `ConfirmationService.handle` pending'ni O'ZI
claim qiladi (bir martalik), shuning uchun tasdiqda `FinanceService.confirm_pending` (u ham claim
qiladi) emas, `add_parsed` + `ParsedEntry.from_payload` ishlatiladi (kalit `pending:<id>`,
`confirm_pending` bilan bir xil). [Edit]: foydalanuvchi matnni qayta yozadi -> `trusted=True`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

from app.bot.i18n import t
from app.bot.keyboards.confirm import ConfirmAction, confirm_keyboard
from app.bot.services.confirmations import ConfirmationService
from app.bot.services.pending import PendingStore
from app.bot.services.reply import Reply
from app.bot.states import FINANCE_EDIT_STATE
from app.core.clock import Clock
from app.core.context import UserContext
from app.core.errors import ValidationFailed
from app.core.repositories import ClaimedAction
from app.core.tz import to_local
from app.modules.finance.api import (
    PENDING_KIND,
    CategoryNotFound,
    CategoryView,
    EntryNotFound,
    FinanceService,
    ParsedEntry,
    PeriodKind,
    fmt_budget_line,
    fmt_entry_line,
    fmt_report,
    format_amount,
    parse_amount,
)

EntrySource = Literal["text", "voice"]
DELETE_KIND = "finance.delete"
LIST_LIMIT = 10
_GENERAL = {"umumiy", "jami", "all", "total", "общий"}
_AMOUNT_FIRST = set("0123456789$€₽")
_FIELDS = {
    "summa": "amount", "amount": "amount", "сумма": "amount",
    "kategoriya": "category", "category": "category", "категория": "category",
    "izoh": "note", "note": "note", "заметка": "note",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class ReportOut:
    text: str
    caption: str
    png: bytes | None


class FinanceFlow:
    def __init__(
        self,
        finance: FinanceService,
        pending: PendingStore,
        confirmations: ConfirmationService,
        clock: Clock,
    ) -> None:
        self._fin = finance
        self._pending = pending
        self._clock = clock
        confirmations.register(PENDING_KIND, self._on_confirm)
        confirmations.register(DELETE_KIND, self._on_delete_confirm)

    # --- matn -> yozuv ---

    async def add_text(
        self,
        ctx: UserContext,
        text: str,
        *,
        message_id: int,
        trusted: bool = False,
        source: EntrySource = "text",
    ) -> Reply:
        loc = ctx.locale
        out = await self._fin.add_from_text(
            ctx, text, idempotency_key=f"tg:{message_id}", source=source, trusted=trusted
        )
        if out.result is not None:
            key = "fin.duplicate" if out.result.duplicate else "fin.recorded"
            return Reply(t(key, loc, line=fmt_entry_line(out.result.entry, ctx.tz)))
        if out.parsed.amount_minor <= 0:
            return Reply(t("fin.not_understood", loc))
        pid = await self._fin.stash(ctx, out.parsed, source=source)
        p = out.parsed
        kind = t("fin.kind_income" if p.kind == "income" else "fin.kind_expense", loc)
        return Reply(
            t(
                "fin.confirm_ask",
                loc,
                kind=kind,
                amount=format_amount(p.amount_minor, p.currency),
                category=p.category_name or t("fin.uncategorized", loc),
            ),
            confirm_keyboard(pid, ctx.user_id, locale=loc),
        )

    async def _on_confirm(
        self, ctx: UserContext, action: ConfirmAction, claimed: ClaimedAction
    ) -> Reply:
        loc = ctx.locale
        if action is ConfirmAction.CANCEL:
            return Reply(t("confirm.cancelled", loc))
        if action is ConfirmAction.EDIT:
            return Reply(t("fin.edit_prompt", loc), await_state=FINANCE_EDIT_STATE)
        payload = dict(claimed.payload)
        parsed = ParsedEntry.from_payload(payload)
        source: EntrySource = "voice" if payload.get("entry_source") == "voice" else "text"
        try:
            res = await self._fin.add_parsed(
                ctx, parsed, source=source, key=f"pending:{claimed.id}"
            )
        except ValidationFailed:
            return Reply(t("fin.bad_amount", loc))
        return Reply(t("fin.recorded", loc, line=fmt_entry_line(res.entry, ctx.tz)))

    # --- ro'yxat ---

    def _period_start(self, ctx: UserContext, arg: str) -> tuple[bool, date | None]:
        """(to'g'ri_argument, boshlanish sanasi; None = filtr yo'q)."""
        today = to_local(self._clock.now_utc(), ctx.tz).date()
        word = arg.strip().casefold()
        if not word:
            return True, None
        if word == "week":
            return True, today - timedelta(days=6)
        if word == "month":
            return True, today.replace(day=1)
        return False, None

    async def list_entries(self, ctx: UserContext, kind: str | None, arg: str, cmd: str) -> Reply:
        loc = ctx.locale
        valid, start = self._period_start(ctx, arg)
        if not valid:
            return Reply(t("fin.usage_list", loc, cmd=cmd))
        page = await self._fin.list_entries(ctx, start=start, kind=kind, limit=LIST_LIMIT)
        if not page.items:
            return Reply(t("fin.list_empty", loc))
        lines = [t("fin.list_title", loc, shown=len(page.items), total=page.total)]
        lines += [fmt_entry_line(e, ctx.tz) for e in page.items]
        lines += ["", t("fin.list_hint", loc)]
        return Reply("\n".join(lines))

    # --- tahrirlash / o'chirish ---

    async def edit_entry(self, ctx: UserContext, arg: str) -> str:
        loc = ctx.locale
        parts = arg.split(maxsplit=2)
        if (
            len(parts) < 3
            or not parts[0].lstrip("#").isdigit()
            or parts[1].casefold() not in _FIELDS
        ):
            return t("fin.edit_usage", loc)
        entry_id, field, value = int(parts[0].lstrip("#")), _FIELDS[parts[1].casefold()], parts[2]
        try:
            if field == "amount":
                amount = parse_amount(value)
                if amount is None:
                    return t("fin.bad_amount", loc)
                res = await self._fin.update_entry(ctx, entry_id, amount_minor=amount[0])
            elif field == "note":
                res = await self._fin.update_entry(ctx, entry_id, note=value)
            else:
                entry = await self._fin.get(ctx, entry_id)
                cats = await self._fin.list_categories(ctx, kind=entry.kind)
                cat = _find_category(cats, value)
                if cat is None:
                    return t("fin.cat_not_found", loc)
                res = await self._fin.update_entry(ctx, entry_id, category_id=cat.id)
        except EntryNotFound:
            return t("fin.not_found", loc)
        except CategoryNotFound:
            return t("fin.cat_not_found", loc)
        except ValidationFailed:
            return t("fin.invalid", loc)
        return t("fin.edited", loc, line=fmt_entry_line(res.entry, ctx.tz))

    async def ask_delete(self, ctx: UserContext, arg: str) -> Reply:
        loc = ctx.locale
        raw = arg.strip().lstrip("#")
        if not raw.isdigit():
            return Reply(t("fin.del_usage", loc))
        try:
            entry = await self._fin.get(ctx, int(raw))
        except EntryNotFound:
            return Reply(t("fin.not_found", loc))
        pid = await self._pending.create(ctx.user_id, DELETE_KIND, {"entry_id": entry.id})
        return Reply(
            t("fin.del_ask", loc, id=entry.id) + "\n" + fmt_entry_line(entry, ctx.tz),
            confirm_keyboard(pid, ctx.user_id, locale=loc, with_edit=False),
        )

    async def _on_delete_confirm(
        self, ctx: UserContext, action: ConfirmAction, claimed: ClaimedAction
    ) -> Reply:
        loc = ctx.locale
        if action is not ConfirmAction.CONFIRM:
            return Reply(t("confirm.cancelled", loc))
        ok = await self._fin.delete_entry(ctx, int(claimed.payload["entry_id"]))
        return Reply(t("fin.deleted" if ok else "fin.not_found", loc))

    # --- kategoriyalar ---

    async def categories(self, ctx: UserContext, arg: str) -> str:
        loc = ctx.locale
        parts = arg.split(maxsplit=1)
        sub = parts[0].casefold() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        try:
            if sub == "add" and rest:
                words = rest.split()
                kind = "expense"
                if len(words) > 1 and words[-1].casefold() in ("kirim", "income"):
                    kind, words = "income", words[:-1]
                cat = await self._fin.add_category(ctx, " ".join(words), kind)
                return t("fin.cat_added", loc, id=cat.id, name=cat.name)
            if sub == "rename" and rest:
                raw_id, _, name = rest.partition(" ")
                if raw_id.isdigit() and name.strip():
                    cat = await self._fin.rename_category(ctx, int(raw_id), name)
                    return t("fin.cat_renamed", loc, id=cat.id, name=cat.name)
            elif sub in ("archive", "restore") and rest.isdigit():
                if sub == "archive":
                    cat = await self._fin.archive_category(ctx, int(rest))
                    return t("fin.cat_archived_ok", loc, name=cat.name)
                cat = await self._fin.unarchive_category(ctx, int(rest))
                return t("fin.cat_restored", loc, name=cat.name)
            elif not sub:
                return await self._render_categories(ctx)
        except CategoryNotFound:
            return t("fin.cat_not_found", loc)
        except ValidationFailed as exc:
            if exc.code == "category_exists":
                return t("fin.cat_exists", loc)
            if exc.code == "category_protected":
                return t("fin.cat_protected", loc)
            return t("fin.invalid", loc)
        return t("fin.cat_hint", loc)

    async def _render_categories(self, ctx: UserContext) -> str:
        loc = ctx.locale
        cats = await self._fin.list_categories(ctx, include_archived=True)
        lines = [t("fin.cat_title", loc)]
        for c in cats:
            state = t("fin.cat_archived", loc) if c.archived else ""
            kind = t("fin.kind_income" if c.kind == "income" else "fin.kind_expense", loc)
            lines.append(
                t("fin.cat_line", loc, id=c.id, name=c.name, kind=kind.lower(), state=state)
            )
        lines += ["", t("fin.cat_hint", loc)]
        return "\n".join(lines)

    # --- byudjet ---

    async def budget(self, ctx: UserContext, arg: str) -> str:
        loc = ctx.locale
        tokens = arg.split()
        if not tokens:
            return t("fin.budget_usage", loc)
        removing = tokens[0].casefold() == "remove"
        if removing:
            tokens = tokens[1:]
        split = next((i for i, tok in enumerate(tokens) if tok[0] in _AMOUNT_FIRST), None)
        name_tokens = tokens if removing else tokens[:split] if split else []
        if not name_tokens:
            return t("fin.budget_usage", loc)
        name = " ".join(name_tokens)
        category_id: int | None = None
        if name.casefold() not in _GENERAL:
            cats = await self._fin.list_categories(ctx, kind="expense")
            cat = _find_category(cats, name)
            if cat is None:
                return t("fin.cat_not_found", loc)
            category_id = cat.id
        if removing:
            ok = await self._fin.remove_budget(ctx, category_id)
            return t("fin.budget_removed" if ok else "fin.budget_none", loc)
        amount = parse_amount(" ".join(tokens[split or 0 :]))
        if amount is None:
            return t("fin.bad_amount", loc)
        try:
            status = await self._fin.set_budget(
                ctx, category_id=category_id, limit_minor=amount[0], currency=amount[1]
            )
        except ValidationFailed:
            return t("fin.bad_amount", loc)
        except CategoryNotFound:
            return t("fin.cat_not_found", loc)
        return t("fin.budget_set", loc, line=fmt_budget_line(status))

    async def budgets(self, ctx: UserContext) -> str:
        loc = ctx.locale
        items = await self._fin.budget_overview(ctx)
        if not items:
            return t("fin.budget_none", loc)
        return "\n".join([t("fin.budgets_title", loc), *(fmt_budget_line(b) for b in items)])

    # --- hisobot / eksport ---

    async def report(self, ctx: UserContext, arg: str) -> ReportOut | None:
        kind: Any = arg.strip().casefold()
        if kind not in ("week", "month"):
            return None
        period: PeriodKind = kind
        rep = await self._fin.report(ctx, period)
        text = fmt_report(rep)
        png = await self._fin.report_chart(rep) if rep.entry_count > 0 else None
        return ReportOut(text, text.splitlines()[0], png)

    async def export(self, ctx: UserContext) -> bytes | None:
        """None = yozuv yo'q. CSV UTF-8 BOM bilan (formula-injection himoyalangan)."""
        page = await self._fin.list_entries(ctx, limit=1)
        if page.total == 0:
            return None
        return await self._fin.export_csv(ctx)


def _find_category(cats: list[CategoryView], name: str) -> CategoryView | None:
    """Faol kategoriya: aniq nom (kichik harf), aks holda YAGONA prefiks mosligi."""
    low = name.strip().casefold()
    active = [c for c in cats if not c.archived]
    exact = [c for c in active if c.name.casefold() == low]
    if exact:
        return exact[0]
    prefix = [c for c in active if c.name.casefold().startswith(low)] if low else []
    return prefix[0] if len(prefix) == 1 else None
