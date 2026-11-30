"""Gmail sozlamalari (GMAIL_* muhit o'zgaruvchilari). Core `Settings` ga tegmaydi.

Ro'yxatlar vergul bilan ajratilgan matn (domen yoki to'liq manzil). Sirlar `SecretStr`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.errors import ConfigError

# Bank/to'lov/pul o'tkazma provayderlari (yumshoq sezgir: allow-list bilan chetlab o'tiladi
# FAQAT kalit so'z/domen qoidalaridan; OTP/parol-tiklash/karta qoidalaridan HECH QACHON).
DEFAULT_SENSITIVE_SENDERS = (
    "humocard.uz,uzcard.uz,click.uz,payme.uz,paynet.uz,uzumbank.uz,uzum.uz,"
    "apelsin.uz,anorbank.uz,anorbank.com,nbu.uz,xb.uz,agrobank.uz,asakabank.uz,"
    "hamkorbank.uz,aloqabank.uz,ipakyulibank.uz,kapitalbank.uz,tbcbank.uz,infinbank.uz,"
    "ofb.uz,mkbank.uz,turonbank.uz,sqb.uz,ravnaq-bank.uz,trustbank.uz,davrbank.uz,"
    "paypal.com,stripe.com,wise.com,visa.com,mastercard.com,payoneer.com,revolut.com"
)
# Ish e'lonlari manbalari (hh.uz xabarnomalari, ADR-0006): yumshoq qoidalardan chetlanadi.
DEFAULT_JOB_SENDERS = "hh.uz,hh.ru,headhunter.uz,headhunter.ru"
DEFAULT_IMPORTANT_KEYWORDS = (
    "interview,suhbat,taklif,dars,offer,invitation,deadline,muddat,urgent,shoshilinch,"
    "собеседование,приглашение,оффер,урок,занятие,срочно,дедлайн"
)


def split_list(raw: str) -> tuple[str, ...]:
    return tuple(p for p in (x.strip().lower() for x in raw.split(",")) if p)


class GmailSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="GMAIL_",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    enabled: bool = False
    # Desktop-app OAuth client JSON (Google Cloud Console). Repoga EMAS (secrets/ gitignored).
    client_file: str = "secrets/google_client.json"
    client_id: str | None = None
    client_secret: SecretStr | None = None
    sync_interval_seconds: Annotated[int, Field(ge=60, le=86400)] = 600  # S8: 10 daqiqa
    initial_window_days: Annotated[int, Field(ge=1, le=30)] = 2  # S8: newer_than:2d
    max_messages_per_sync: Annotated[int, Field(ge=10, le=1000)] = 200
    retention_days: Annotated[int, Field(ge=1, le=3650)] = 90  # S17
    notify_limit_per_sync: Annotated[int, Field(ge=0, le=20)] = 5
    llm_enabled: bool = True
    # ro'yxatlar (domen yoki to'liq manzil, vergul bilan)
    sensitive_senders: str = DEFAULT_SENSITIVE_SENDERS  # LLM'ga HECH QACHON (yumshoq)
    job_senders: str = DEFAULT_JOB_SENDERS  # ish e'lonlari manbalari (tag, LLM'siz, yumshoq ozod)
    allow_senders: str = ""  # qo'shimcha: yumshoq sezgir qoidalardan va pre-filtrdan ozod
    deny_senders: str = ""  # LLM'siz 'ignore'
    important_senders: str = ""  # fallback + 'muhim'
    important_keywords: str = DEFAULT_IMPORTANT_KEYWORDS

    def client_credentials(self) -> tuple[str, str]:
        """(client_id, client_secret): env, bo'lmasa `client_file` (Google 'installed' JSON)."""
        if self.client_id and self.client_secret:
            return self.client_id, self.client_secret.get_secret_value()
        path = Path(self.client_file)
        try:
            import json

            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            block = data.get("installed") or data.get("web") or {}
            return str(block["client_id"]), str(block["client_secret"])
        except (OSError, ValueError, KeyError):
            raise ConfigError(
                "Gmail OAuth client topilmadi: GMAIL_CLIENT_ID/GMAIL_CLIENT_SECRET yoki "
                "GMAIL_CLIENT_FILE (Desktop app JSON) kerak"
            ) from None


def load_gmail_settings() -> GmailSettings:
    try:
        return GmailSettings()
    except ValidationError as exc:
        names = ", ".join(".".join(str(p) for p in e["loc"]).upper() for e in exc.errors())
        raise ConfigError(f"Gmail sozlamalari xato: {names}") from None
