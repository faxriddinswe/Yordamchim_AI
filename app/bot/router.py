"""Ildiz router: barcha bot routerlarini bir joyda yig'adi.

Feature routerlari (finance, reminders, ...) `extra` orqali, fallback'dan OLDIN ulanadi.
"""

from __future__ import annotations

from collections.abc import Iterable

from aiogram import Router

from app.bot.commands import CommandRegistry
from app.bot.handlers import (
    basic,
    confirm,
    errors,
    fallback,
    finance,
    gmail,
    notes,
    reminders,
    reports,
    routing,
    wipe,
)


def build_registry() -> CommandRegistry:
    registry = CommandRegistry()
    registry.register("start", "cmd.start")
    registry.register("help", "cmd.help")
    registry.register("health", "cmd.health")
    for name in (
        "remind", "reminders", "offsets", "note", "notes", "find", "delnote",
        "reports", "morning", "evening", "wipe", "fin", "expenses", "income", "editentry",
        "delentry", "categories", "budget", "budgets", "report", "export", "gmail",
    ):  # fmt: skip
        registry.register(name, f"cmd.{name}")
    return registry


def build_root_router(extra: Iterable[Router] = ()) -> Router:
    root = Router(name="root")
    root.include_router(errors.build_router())
    root.include_router(basic.build_router())
    for r in extra:
        root.include_router(r)
    root.include_router(fallback.build_router())
    return root


def build_feature_routers() -> list[Router]:
    """Tartib muhim: wipe kodi, "Saqla:" va moliya/yo'naltirish erkin matn eslatmasidan OLDIN;
    eslatma oxirida."""
    return [
        confirm.build_router(),
        wipe.build_router(),
        notes.build_router(),
        reports.build_router(),
        gmail.build_router(),
        finance.build_router(),
        routing.build_router(),
        reminders.build_router(),
    ]
