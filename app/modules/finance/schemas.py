"""Servis DTO'lari (bot-ux faqat shularni ko'radi; ORM modellari tashqariga chiqmaydi)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from app.modules.finance.parser import ParsedEntry

PeriodKind = Literal["week", "month"]


@dataclass(frozen=True, slots=True)
class CategoryView:
    id: int
    name: str
    kind: str
    code: str | None
    archived: bool


@dataclass(frozen=True, slots=True)
class EntryView:
    id: int
    kind: str
    amount_minor: int
    currency: str
    category_id: int | None
    category_name: str | None
    occurred_at: datetime  # UTC; ko'rsatishda user tz
    note: str | None
    source: str
    confidence: float | None


@dataclass(frozen=True, slots=True)
class EntryPage:
    items: list[EntryView]
    total: int


@dataclass(frozen=True, slots=True)
class BudgetAlertInfo:
    budget_id: int
    category_name: str | None  # None = umumiy limit
    threshold_pct: int
    spent_minor: int
    limit_minor: int
    currency: str
    message: str  # tayyor o'zbekcha matn (allaqachon yuborilgan)


@dataclass(frozen=True, slots=True)
class RecordResult:
    entry: EntryView
    duplicate: bool = False  # bir xil idempotency_key: yangi yozuv yaratilmadi
    alerts: tuple[BudgetAlertInfo, ...] = ()


@dataclass(frozen=True, slots=True)
class ParseOutcome:
    """`result is None` -> tasdiq kerak (`parsed.needs_confirmation`): bot [Confirm]/[Edit]
    ko'rsatadi va `FinanceService.stash(...)` bilan pending_actions'ga yozadi."""

    parsed: ParsedEntry
    result: RecordResult | None


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    budget_id: int
    category_id: int | None
    category_name: str | None  # None = umumiy
    limit_minor: int
    spent_minor: int
    currency: str

    @property
    def percent(self) -> int:
        return self.spent_minor * 100 // self.limit_minor


@dataclass(frozen=True, slots=True)
class CategoryTotal:
    category_id: int | None
    name: str
    amount_minor: int
    count: int


@dataclass(frozen=True, slots=True)
class DaySummary:
    day: date
    currency: str
    expense_minor: int
    income_minor: int
    count: int
    top_category: str | None
    top_category_minor: int


@dataclass(frozen=True, slots=True)
class FinanceReport:
    kind: PeriodKind
    start: date  # mahalliy, inclusive
    end: date  # mahalliy, inclusive
    currency: str  # asosiy valyuta (grafik/foizlar shu bo'yicha)
    income_minor: int
    expense_minor: int
    entry_count: int
    by_category: list[CategoryTotal]  # chiqim, kamayish tartibida
    daily_expense: dict[date, int]  # start..end har kun (0 bilan)
    prev_expense_minor: int | None  # oldingi to'liq davr (shu valyuta)
    other_currencies: dict[str, tuple[int, int]] = field(
        default_factory=dict
    )  # cur -> (kirim, chiqim)

    @property
    def balance_minor(self) -> int:
        return self.income_minor - self.expense_minor
