"""O'zbekcha matnlar (oddiy matn, parse_mode yo'q). Izoh (note) hisobotlarga KIRMAYDI."""

from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

from app.core.tz import to_local
from app.modules.finance.money import format_amount
from app.modules.finance.schemas import BudgetStatus, EntryView, FinanceReport

TOTAL_LABEL = "Umumiy chiqim"
UNCATEGORIZED = "Kategoriyasiz"


def fmt_date(d: date) -> str:
    return f"{d.day:02d}.{d.month:02d}"


def fmt_budget_alert(name: str | None, pct: int, spent: int, limit: int, currency: str) -> str:
    label = name or TOTAL_LABEL
    amounts = f"{format_amount(spent, currency)} / {format_amount(limit, currency)}"
    if pct >= 100:
        return f"Byudjet limiti tugadi: {label} ({amounts})."
    return f"Byudjet ogohlantirishi: {label} oylik limitning {pct}% ga yetdi ({amounts})."


def fmt_entry_line(e: EntryView, tz: ZoneInfo) -> str:
    sign = "+" if e.kind == "income" else "-"
    when = to_local(e.occurred_at, tz)
    cat = e.category_name or UNCATEGORIZED
    note = f" ({e.note})" if e.note else ""
    return (
        f"#{e.id} {when:%d.%m %H:%M} {sign}{format_amount(e.amount_minor, e.currency)} "
        f"- {cat}{note}"
    )


def _pct_change(now: int, prev: int) -> str:
    if prev <= 0:
        return ""
    delta = (now - prev) * 100 // prev
    return f"{'+' if delta >= 0 else ''}{delta}%"


def fmt_report(r: FinanceReport) -> str:
    name = "Haftalik" if r.kind == "week" else "Oylik"
    lines = [f"{name} moliya hisoboti ({fmt_date(r.start)} - {fmt_date(r.end)}.{r.end.year})"]
    if r.entry_count == 0:
        lines.append("Bu davrda yozuvlar yo'q.")
        return "\n".join(lines)
    cur = r.currency
    lines.append(f"Kirim: {format_amount(r.income_minor, cur)}")
    exp = f"Chiqim: {format_amount(r.expense_minor, cur)}"
    if r.prev_expense_minor:
        exp += f" (oldingi davrga nisbatan {_pct_change(r.expense_minor, r.prev_expense_minor)})"
    lines.append(exp)
    sign = "+" if r.balance_minor >= 0 else ""
    lines.append(f"Balans: {sign}{format_amount(r.balance_minor, cur)}")
    if r.by_category and r.expense_minor > 0:
        lines.append("Chiqim kategoriyalari:")
        for c in r.by_category[:8]:
            share = c.amount_minor * 100 // r.expense_minor
            lines.append(f"- {c.name}: {format_amount(c.amount_minor, cur)} ({share}%)")
    for other, (inc, exp_m) in sorted(r.other_currencies.items()):
        lines.append(
            f"{other}: kirim {format_amount(inc, other)}, chiqim {format_amount(exp_m, other)}"
        )
    return "\n".join(lines)


def fmt_budget_line(b: BudgetStatus) -> str:
    label = b.category_name or TOTAL_LABEL
    return (
        f"{label}: {b.percent}% "
        f"({format_amount(b.spent_minor, b.currency)} / {format_amount(b.limit_minor, b.currency)})"
    )
