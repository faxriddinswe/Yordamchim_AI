"""Sozlamalar: pydantic-settings, startda fail-fast.

Majburiy: TELEGRAM_BOT_TOKEN, OWNER_TELEGRAM_ID, DATABASE_URL, APP_ENCRYPTION_KEY.
Qiymatlar hech qachon logga yozilmaydi (SecretStr).
"""

from __future__ import annotations

import base64
import binascii
import re
import sys
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.errors import ConfigError

_BOT_TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{20,}$")
_ALLOWED_DB_PREFIXES = ("sqlite+aiosqlite://", "postgresql+asyncpg://")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    telegram_bot_token: SecretStr
    owner_telegram_id: Annotated[int, Field(gt=0)]
    database_url: str
    app_encryption_key: SecretStr

    app_env: Literal["dev", "prod", "test"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    default_tz: str = "Asia/Tashkent"
    default_locale: str = "uz"

    health_host: str = "127.0.0.1"
    health_port: Annotated[int, Field(ge=1, le=65535)] = 8080
    scheduler_tick_seconds: Annotated[int, Field(ge=1, le=3600)] = 30

    @field_validator("telegram_bot_token")
    @classmethod
    def _check_token(cls, v: SecretStr) -> SecretStr:
        if not _BOT_TOKEN_RE.match(v.get_secret_value()):
            raise ValueError(
                "format noto'g'ri (kutilgan: '<raqamlar>:<belgilar>', @BotFather tokeni)"
            )
        return v

    @field_validator("database_url")
    @classmethod
    def _check_db_url(cls, v: str) -> str:
        if not v.startswith(_ALLOWED_DB_PREFIXES):
            raise ValueError(
                "faqat async drayverlar: 'sqlite+aiosqlite:///...' yoki 'postgresql+asyncpg://...'"
            )
        return v

    @field_validator("app_encryption_key")
    @classmethod
    def _check_fernet_key(cls, v: SecretStr) -> SecretStr:
        try:
            raw = base64.urlsafe_b64decode(v.get_secret_value().encode())
        except (binascii.Error, ValueError):
            raise ValueError("urlsafe-base64 emas (Fernet kaliti kerak)") from None
        if len(raw) != 32:
            raise ValueError("Fernet kaliti 32 bayt (urlsafe-base64) bo'lishi kerak")
        return v

    @field_validator("default_tz")
    @classmethod
    def _check_tz(cls, v: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"noma'lum timezone: {v!r}") from None
        return v

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


def format_validation_error(exc: ValidationError) -> str:
    """Qiymatlarni YOZMAYDI, faqat maydon nomi va sabab."""
    lines = ["Konfiguratsiya xatosi (.env / muhit o'zgaruvchilarini tekshiring):"]
    for err in exc.errors(include_input=False, include_url=False):
        name = ".".join(str(p) for p in err["loc"]).upper() or "?"
        if err["type"] == "missing":
            lines.append(f"  - {name}: majburiy, berilmagan")
        else:
            lines.append(f"  - {name}: {err['msg']}")
    return "\n".join(lines)


def load_settings() -> Settings:
    """Settings yaratadi; xatoda ConfigError (xabarda qiymat yo'q)."""
    try:
        return Settings()
    except ValidationError as exc:
        raise ConfigError(format_validation_error(exc)) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


def load_settings_or_exit() -> Settings:
    """Entrypoint uchun: xatoda aniq xabar stderr'ga va exit code 1."""
    try:
        return get_settings()
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
