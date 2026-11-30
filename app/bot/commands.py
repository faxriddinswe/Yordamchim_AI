"""Buyruqlar reestri: /help va Telegram buyruqlar menyusi shu yerdan olinadi."""

from __future__ import annotations

from dataclasses import dataclass, field

from aiogram.types import BotCommand


@dataclass(frozen=True, slots=True)
class CommandSpec:
    name: str  # slashsiz, kichik harf
    description_key: str  # i18n kaliti


@dataclass(slots=True)
class CommandRegistry:
    _items: dict[str, CommandSpec] = field(default_factory=dict)

    def register(self, name: str, description_key: str) -> None:
        self._items[name] = CommandSpec(name, description_key)

    def all(self) -> list[CommandSpec]:
        return list(self._items.values())

    def to_bot_commands(self, describe: dict[str, str]) -> list[BotCommand]:
        return [BotCommand(command=c.name, description=describe[c.name]) for c in self.all()]
