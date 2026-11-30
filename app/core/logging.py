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
from datetime import UTC, datetime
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
    (re.compile(r"\b\d{5,}:[A-Za-z0-9_-]{20,}\b"), REDACTED),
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
    # sk-... uslubidagi API kalitlar
    (re.compile(r"\b(?:sk|pk|AIza|ghp|gho|github_pat)[-_][A-Za-z0-9_-]{16,}"), REDACTED),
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


def redact_text(text: str) -> str:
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
            # Faqat xato turi; matn/stack qiymatlari sezgir ma'lumot tutishi mumkin.
            data["exc_type"] = record.exc_info[0].__name__
            data["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(data, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO", stream: Any = None) -> None:
    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(level)
    # aiogram DEBUG'da update tanasini chiqaradi; INFO'dan past ruxsat bermaymiz.
    logging.getLogger("aiogram").setLevel(max(logging.getLevelNamesMapping()[level], logging.INFO))
    logging.getLogger("aiosqlite").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)  # SQL parametrlari
