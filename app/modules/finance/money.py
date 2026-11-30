"""Pul yordamchilari. Hammasi integer minor-unit; float ishlatilmaydi.

UZS minor unit = 2: SIX (ISO 4217 maintenance agency) list-one.xml `CcyMnrUnts=2`, 2026-11-30
tekshirilgan; `docs/DB_SCHEMA.md` qarori. Hozirgi 4 valyutaning hammasi x100.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

CURRENCIES = ("UZS", "USD", "EUR", "RUB")
MINOR_FACTOR = 100  # UZS, USD, EUR, RUB
MAX_MAJOR = 100_000_000_000  # 100 mlrd (har qanday valyutada) — undan katta summa gumonli
MAX_MINOR = MAX_MAJOR * MINOR_FACTOR

_SUFFIX = {"UZS": "so'm", "USD": "USD", "EUR": "EUR", "RUB": "RUB"}


def to_minor(value: Decimal) -> int:
    """Asosiy birlikdagi Decimal -> minor (yarim yuqoriga)."""
    return int((value * MINOR_FACTOR).to_integral_value(rounding=ROUND_HALF_UP))


def format_amount(amount_minor: int, currency: str = "UZS") -> str:
    """25000000 -> '250 000 so'm'; tiyin bo'lsa '250 000,50 so'm'. Matn log'ga YOZILMAYDI."""
    sign = "-" if amount_minor < 0 else ""
    major, minor = divmod(abs(amount_minor), MINOR_FACTOR)
    text = f"{major:,}".replace(",", " ")
    if minor:
        text += f",{minor:02d}"
    return f"{sign}{text} {_SUFFIX.get(currency, currency)}"


def major_str(amount_minor: int) -> str:
    """CSV uchun: 2500000 -> '25000.00' (nuqtali, guruhlashsiz)."""
    major, minor = divmod(abs(amount_minor), MINOR_FACTOR)
    sign = "-" if amount_minor < 0 else ""
    return f"{sign}{major}.{minor:02d}"
