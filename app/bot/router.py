"""Ildiz router: barcha bot routerlarini bir joyda yig'adi.

Feature routerlari (finance, reminders, ...) `extra` orqali, fallback'dan OLDIN ulanadi.
"""

from __future__ import annotations

from collections.abc import Iterable

from aiogram import Router

from app.bot.commands import CommandRegistry
from app.bot.handlers import basic, errors, fallback


def build_registry() -> CommandRegistry:
    registry = CommandRegistry()
    registry.register("start", "cmd.start")
    registry.register("help", "cmd.help")
    registry.register("health", "cmd.health")
    return registry


def build_root_router(extra: Iterable[Router] = ()) -> Router:
    root = Router(name="root")
    root.include_router(errors.build_router())
    root.include_router(basic.build_router())
    for r in extra:
        root.include_router(r)
    root.include_router(fallback.build_router())
    return root
