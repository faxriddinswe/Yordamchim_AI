"""Buyruq argumentlarini tahlil qilish (sof funksiyalar, biznes logika emas)."""

from __future__ import annotations

import re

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
