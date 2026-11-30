"""JSON logging (stdout) + redaction.

Qoida: INFO darajada faqat meta (modul, event, id, davomiylik). Xabar tanasi, token,
summa, karta/telefon raqamlari logga TUSHMAYDI. Redaction ikki qatlamli:
1) `extra` maydonlarida sezgir kalit nomlari qiymati o'chiriladi;
2) matn (message, exception)dagi tokenlar/karta/telefon/summa naqshlari maskalanadi.
Bu "belt and braces": asosiy himoya - sezgir ma'lumotni umuman log'ga bermaslik.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import traceback
from collections.abc import Iterable
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

REDACTED = "[REDACTED]"

# extra kalitlarida shu bo'laklardan biri bo'lsa, qiymat o'chadi.
_SENSITIVE_KEY_PARTS = (
    "token",
    "secret",
    "password",
    "passwd",
    "authorization",
    "api_key",
    "apikey",
    "encryption_key",
    "cookie",
    "body",
    "snippet",
    "subject",
    "summary",
    "amount",
    "balance",
    "price",
    "cost",
    "card",
    "phone",
    "caption",
    "payload",
    "prompt",
    "response",
)

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Telegram bot token
    # (URL ichida `/bot<token>/` ham: oldida harf/raqam bo'lmasa, ixtiyoriy `bot` prefiksi bilan)
    (re.compile(r"(?<![A-Za-z0-9])(?:bot)?\d{5,}:[A-Za-z0-9_-]{20,}"), REDACTED),
    # Authorization / Bearer
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 " + REDACTED),
    # key=value ko'rinishidagi sirlar
    (
        re.compile(
            r"(?i)\b(token|secret|password|passwd|api[_-]?key|authorization|access_token|"
            r"refresh_token)\b\s*[=:]\s*\S+"
        ),
        r"\1=" + REDACTED,
    ),
    # OAuth redirect: ?code=4/0A...&state=... (Gmail ulash; code/state bir martalik, lekin sir)
    (re.compile(r"(?i)([?&](?:code|state)=)[^&\s]+"), r"\1" + REDACTED),
    # sk-... uslubidagi API kalitlar
    # (sk-ant-..., sk-proj-..., sk-...)
    (re.compile(r"(?<![A-Za-z0-9])(?:sk|pk)-[A-Za-z0-9_-]{16,}"), REDACTED),
    # Google/Gemini kaliti: `AIza` + ajratuvchisiz ~35 belgi
    (re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_-]{30,}"), REDACTED),
    (re.compile(r"(?<![A-Za-z0-9])(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{16,}"), REDACTED),
    # umuman uzun sir-ga o'xshash token (>=32 belgi, harf va raqam aralash)
    (
        re.compile(
            r"(?<![A-Za-z0-9_+/=-])(?=[A-Za-z0-9_+/=-]*[A-Za-z])(?=[A-Za-z0-9_+/=-]*\d)"
            r"[A-Za-z0-9_+/=-]{32,}(?![A-Za-z0-9_+/=-])"
        ),
        REDACTED,
    ),
    # karta-ga o'xshash 13-19 raqam (bo'shliq/chiziq bilan)
    (re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"), "[CARD]"),
    # telefon: +998 90 123 45 67 va h.k.
    (re.compile(r"(?<!\w)\+\d[\d\s().-]{8,}\d"), "[PHONE]"),
    # summa + valyuta (25000 so'm, 5 mln, 10$ ...)
    (
        re.compile(
            r"(?i)(?<![\w.])\d[\d\s.,]*\s*(?:mln|ming|k|so['`ʻ’]?m|sum|uzs|usd|eur|\$|€)(?!\w)"
        ),
        "[AMOUNT]",
    ),
    (re.compile(r"(?i)(?:\$|€|uzs|usd|eur)\s*\d[\d\s.,]*"), "[AMOUNT]"),
)

_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


MAX_FRAMES = 25


def traceback_frames(tb: TracebackType | None) -> list[str]:
    """Traceback freymlari: `file:line:funksiya`. Istisno xabari va kod satrlari YO'Q
    (ular foydalanuvchi kontenti/sirni tutishi mumkin); production'da xato joyini topish uchun."""
    frames = []
    for fs in traceback.extract_tb(tb)[-MAX_FRAMES:]:
        parts = fs.filename.replace("\\", "/").split("/")
        frames.append(f"{'/'.join(parts[-2:])}:{fs.lineno}:{fs.name}")
    return frames


def exception_frames(exc: BaseException) -> list[str]:
    return traceback_frames(exc.__traceback__)


_known_secrets: list[str] = []


def register_secrets(values: Iterable[str]) -> None:
    """Runtime'da ma'lum sir qiymatlarini (kamida 8 belgi) literal sifatida maskalaydi."""
    for v in values:
        if len(v) >= 8 and v not in _known_secrets:
            _known_secrets.append(v)
    _known_secrets.sort(key=len, reverse=True)


def clear_secrets() -> None:
    _known_secrets.clear()


def redact_text(text: str) -> str:
    for secret in _known_secrets:
        text = text.replace(secret, REDACTED)
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def _is_sensitive_key(key: str) -> bool:
    k = key.lower()
    if k == "text" or k.endswith("_text"):
        return True
    return any(part in k for part in _SENSITIVE_KEY_PARTS)


def redact_value(key: str, value: Any) -> Any:
    if _is_sensitive_key(key):
        return REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {str(k): redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [redact_value(key, v) for v in value]
    if isinstance(value, int | float | bool) or value is None:
        return value
    return redact_text(str(value))


class RedactionFilter(logging.Filter):
    """Record'ni joyida tozalaydi (har handler'ga yetishidan oldin)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_text(record.getMessage())
        record.args = None
        for key in list(record.__dict__):
            if key not in _RESERVED:
                record.__dict__[key] = redact_value(key, record.__dict__[key])
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED:
                data[key] = value
        if record.exc_info and record.exc_info[0] is not None:
            # Faqat xato turi va freymlar (file:line:func). Istisno matni va traceback matni
            # (xabar, kod satrlari, lokal qiymatlar) YOZILMAYDI: sezgir ma'lumot tutishi mumkin.
            data["exc_type"] = record.exc_info[0].__name__
            data["exc_frames"] = traceback_frames(record.exc_info[2])
        return json.dumps(data, ensure_ascii=False, default=str)


_NOISY_LIBS = (
    "anthropic",
    "openai",
    "httpx",
    "httpcore",
    "httpx2",
    "httpcore2",
    "aiohttp",
    "google",
    "google_genai",
)


def setup_logging(
    level: str = "INFO",
    stream: Any = None,
    *,
    prod: bool = False,
    secrets: Iterable[str] = (),
) -> None:
    """`prod=True` da daraja kamida INFO (DEBUG ham clamp); kutubxonalar har doim >= WARNING."""
    register_secrets(secrets)
    numeric = logging.getLevelNamesMapping()[level]
    if prod:
        numeric = max(numeric, logging.INFO)
    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(numeric)
    # aiogram DEBUG'da update tanasini chiqaradi; INFO'dan past ruxsat bermaymiz.
    logging.getLogger("aiogram").setLevel(max(numeric, logging.INFO))
    logging.getLogger("aiosqlite").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)  # SQL parametrlari
    # LLM/HTTP SDK'lar DEBUG'da to'liq so'rov (prompt) va URL (token) yozadi.
    for name in _NOISY_LIBS:
        logging.getLogger(name).setLevel(max(numeric, logging.WARNING))
