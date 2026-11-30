"""Matn yo'naltirish va qo'lda summa kiritish uchun LLM'siz, DBsiz sof yordamchilar.

`looks_like_expense`: summa + moliya kalit so'zi (kategoriya) bor matn. Bot uni eslatma
fallback'idan OLDIN tekshiradi (docs/handoff/bot-ux-engineer.md, "Yo'naltirish qoidasi").
`parse_amount`: `/budget`, `/editentry` argumenti ("30k", "5 mln", "$12.50") uchun.
Hech narsa logga yozilmaydi.
"""

from __future__ import annotations

from app.modules.finance.rules import parse_rules


def looks_like_expense(text: str) -> bool:
    """Qoidaviy: summa topildi VA kamida bitta kategoriya kalit so'zi bor."""
    r = parse_rules(text[:2000])
    return r.amount_minor > 0 and r.category_code is not None


def parse_amount(text: str) -> tuple[int, str] | None:
    """'30k' -> (3000000, 'UZS'); summa topilmasa None. Karta raqami summa deb o'qilmaydi."""
    r = parse_rules(text[:200])
    if r.amount_minor <= 0:
        return None
    return r.amount_minor, r.currency
