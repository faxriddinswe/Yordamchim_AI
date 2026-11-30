"""Hisobot ma'lumotlarini yig'ish (SQL + Python agregatsiya; oy/hafta chegarasi Asia/Tashkent)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from app.core.tz import local_day_bounds_utc
from app.modules.finance.repository import FinanceRepository
from app.modules.finance.schemas import CategoryTotal, FinanceReport, PeriodKind
from app.modules.finance.texts import UNCATEGORIZED

DEFAULT_CURRENCY = "UZS"


def period_range(kind: PeriodKind, today: date, offset: int) -> tuple[date, date]:
    """(boshi, oxiri) mahalliy, ikkalasi inclusive. offset=0: joriy davr (bugungacha),
    -1: oldingi to'liq davr. Hafta: dushanba-yakshanba. Oy: kalendar oyi."""
    if kind == "week":
        start = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
        end = start + timedelta(days=6)
    else:
        idx = today.year * 12 + (today.month - 1) + offset
        start = date(idx // 12, idx % 12 + 1, 1)
        nxt = idx + 1
        end = date(nxt // 12, nxt % 12 + 1, 1) - timedelta(days=1)
    return start, min(end, today) if offset == 0 else end


async def build_report(
    repo: FinanceRepository,
    *,
    user_id: int,
    tz: ZoneInfo,
    today: date,
    kind: PeriodKind,
    offset: int = 0,
) -> FinanceReport:
    start, end = period_range(kind, today, offset)
    lo = local_day_bounds_utc(start, tz)[0]
    hi = local_day_bounds_utc(end, tz)[1]
    rows, _ = await repo.list_entries(user_id, start=lo, end=hi, limit=None)

    income: dict[str, int] = defaultdict(int)
    expense: dict[str, int] = defaultdict(int)
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r.currency] += 1
        (income if r.kind == "income" else expense)[r.currency] += r.amount_minor

    currencies = set(counts)
    primary = DEFAULT_CURRENCY
    if currencies:
        primary = max(
            sorted(currencies),
            key=lambda c: (expense[c], counts[c], c == DEFAULT_CURRENCY),
        )

    names = await repo.category_names(user_id)
    cat_sum: dict[int | None, int] = defaultdict(int)
    cat_cnt: dict[int | None, int] = defaultdict(int)
    daily: dict[date, int] = {start + timedelta(days=i): 0 for i in range((end - start).days + 1)}
    for r in rows:
        if r.currency != primary or r.kind != "expense":
            continue
        cat_sum[r.category_id] += r.amount_minor
        cat_cnt[r.category_id] += 1
        day = r.occurred_at.astimezone(tz).date()
        if day in daily:
            daily[day] += r.amount_minor
    by_category = sorted(
        (
            CategoryTotal(
                cid, names.get(cid, UNCATEGORIZED) if cid else UNCATEGORIZED, amt, cat_cnt[cid]
            )
            for cid, amt in cat_sum.items()
        ),
        key=lambda c: (-c.amount_minor, c.name),
    )

    prev: int | None = None
    if offset < 0:
        ps, pe = period_range(kind, today, offset - 1)
        prev = await repo.sum_expenses(
            user_id,
            local_day_bounds_utc(ps, tz)[0],
            local_day_bounds_utc(pe, tz)[1],
            primary,
            None,
        )

    return FinanceReport(
        kind=kind,
        start=start,
        end=end,
        currency=primary,
        income_minor=income[primary],
        expense_minor=expense[primary],
        entry_count=len(rows),
        by_category=by_category,
        daily_expense=daily,
        prev_expense_minor=prev,
        other_currencies={c: (income[c], expense[c]) for c in sorted(currencies) if c != primary},
    )
