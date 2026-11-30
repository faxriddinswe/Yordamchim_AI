"""Moliya xatolari. Xabarlarda summa, izoh yoki foydalanuvchi matni BO'LMAYDI."""

from __future__ import annotations

from app.core.errors import AppError, ValidationFailed


class FinanceError(AppError):
    code = "finance_error"


class EntryNotFound(FinanceError):
    code = "finance_entry_not_found"


class CategoryNotFound(FinanceError):
    code = "finance_category_not_found"


class BudgetNotFound(FinanceError):
    code = "finance_budget_not_found"


__all__ = [
    "BudgetNotFound",
    "CategoryNotFound",
    "EntryNotFound",
    "FinanceError",
    "ValidationFailed",
]
