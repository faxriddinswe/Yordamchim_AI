"""Buyruq argumentlarini tahlil qilish (sof funksiyalar, biznes logika emas)."""

from __future__ import annotations

import re
from collections.abc import Callable

from app.core.errors import ValidationFailed

_OFFSET_RE = re.compile(r"(\d{1,3})(kun|soat|daq)", re.IGNORECASE)
_UNIT_MIN = {"kun": 1440, "soat": 60, "daq": 1}


def parse_offsets(raw: str) -> list[int]:
    """'1kun 1soat 30daq 0' -> [-1440, -60, -30, 0]. Bo'sh/noto'g'ri -> ValidationFailed."""
    tokens = raw.replace(",", " ").split()
    if not tokens:
        raise ValidationFailed("offset ko'rsatilmagan")
    out: list[int] = []
    for tok in tokens:
        if tok == "0":
            out.append(0)
            continue
        m = _OFFSET_RE.fullmatch(tok)
        if m is None:
            raise ValidationFailed("offset formati noto'g'ri")
        out.append(-int(m[1]) * _UNIT_MIN[m[2].lower()])
    return out


_TIME_WORDS = (
    "ertaga", "bugun", "indin", "kech", "tong", "soat", "daqiqa", "kun", "hafta", "oy", "yil",
    "har ", "eslat", "dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba",
    "yakshanba", "завтра", "сегодня", "через", "напомни", "tomorrow", "today", "remind",
    "minute", "hour",
)  # fmt: skip


def looks_like_reminder(text: str) -> bool:
    """Arzon oldindan filtr: raqam yoki vaqt so'zi bo'lmagan matn eslatma emas (LLM'ga bormaydi)."""
    low = text.casefold()
    return any(ch.isdigit() for ch in low) or any(w in low for w in _TIME_WORDS)


# --- Erkin matnni yo'naltirish: moliya yoki eslatma (docs/handoff/bot-ux-engineer.md) ---

_REMINDER_CUES = (
    "ertaga", "indin", "eslat", "напомни", "remind", "завтра", "через", "tomorrow", "har ",
    "dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba",
    "daqiqa", "soat", "minute", "hour", "минут", "час",
)  # fmt: skip
_CLOCK_RE = re.compile(r"\b\d{1,2}:\d{2}\b|\b\d{1,2}\s?(?:da|dan)\b|\b\d{1,2}\s?(?:am|pm)\b")
_CLOCK_TOKEN_RE = re.compile(r"\b\d{1,2}(?::\d{2})?\s?(?:da|dan|am|pm)\b|\b\d{1,2}:\d{2}\b")

ROUTE_FINANCE = "finance"
ROUTE_REMINDER = "reminder"
ROUTE_ASK = "ask"


def has_reminder_cue(text: str) -> bool:
    """Eslatma ishorasi: vaqt so'zi yoki soat ("10:00", "10da"). 'bugun/kecha' (xarajat sanasi
    bo'lishi mumkin) ISHORA EMAS."""
    low = text.casefold()
    return any(w in low for w in _REMINDER_CUES) or _CLOCK_RE.search(low) is not None


def strip_clock_tokens(text: str) -> str:
    """ "ertaga 5da dars" -> "ertaga  dars": soat belgisi summa emas (xarajat tekshiruvi uchun)."""
    return _CLOCK_TOKEN_RE.sub(" ", text.casefold())


def route_text(text: str, is_expense: Callable[[str], bool]) -> str:
    """Qoida (LLM yo'q). `is_expense` = qoidaviy "summa + kalit so'z" tekshiruvi (soat
    belgilari olib tashlangan matnda): faqat xarajat -> finance; xarajat VA eslatma ishorasi
    -> ask (foydalanuvchidan so'raladi); boshqasi -> reminder (eski fallback darvozasi)."""
    expense = is_expense(strip_clock_tokens(text))
    if expense and has_reminder_cue(text):
        return ROUTE_ASK
    return ROUTE_FINANCE if expense else ROUTE_REMINDER
