"""Model narxlari ($ / 1M token) va narx hisobi (mikro-dollar, butun son).

Narxlar tez o'zgaradi: implementatsiya kunida rasmiy sahifadan qayta tekshiriladi.
Noma'lum model uchun KONSERVATIV zaxira narx ishlatiladi (hech qachon 0 emas).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

from app.llm.types import TokenUsage


@dataclass(frozen=True, slots=True)
class ModelPrice:
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cached_input_per_mtok: Decimal | None = None  # None -> input narxi (konservativ)
    # Uzun prompt (> threshold token) uchun alohida narx (Haiku 5.5)
    long_threshold: int | None = None
    long_input_per_mtok: Decimal | None = None
    long_output_per_mtok: Decimal | None = None


def _p(i: str, o: str, c: str | None = None) -> ModelPrice:
    return ModelPrice(Decimal(i), Decimal(o), Decimal(c) if c is not None else None)


# VERIFY: narxlar docs/COSTS.md dan (2026-11-30); implementatsiya kunida qayta tekshirilmadi.
PRICING: dict[str, ModelPrice] = {
    # source: https://platform.claude.com/docs/en/about-claude/pricing (checked 2026-11-30)
    "claude-haiku-5-5": ModelPrice(
        Decimal("0.10"),
        Decimal("0.50"),
        Decimal("0.01"),  # VERIFY: cache-read = 0.1 x input deb faraz qilindi
        long_threshold=100_000,
        long_input_per_mtok=Decimal("0.50"),
        long_output_per_mtok=Decimal("2.50"),
    ),
    "claude-sonnet-5-5": _p("2", "10", "0.2"),  # VERIFY: cache-read 0.1 x
    # source: https://developers.openai.com/api/docs/pricing (checked 2026-11-30 via docs/COSTS.md)
    "gpt-5-nano": _p("0.05", "0.40"),  # VERIFY: cached input narxi
    "gpt-5-mini": _p("0.25", "2.00"),  # VERIFY: cached input narxi
    # source: https://aistudio.google.com/docs/pricing (checked 2026-11-30 via docs/COSTS.md)
    "gemini-3.1-flash-lite": _p("0.25", "1.50"),  # VERIFY: cached input narxi
    # VERIFY: 2027-01-01 dan $1.50 / $7.50 ga ko'tariladi, shunda shu qatorni yangilang
    "gemini-3.8-flash": _p("0.75", "3.75"),
}

# Noma'lum model: ma'lum eng qimmat narxdan ham yuqori (byudjetni ortiqcha sarflamaslik uchun)
FALLBACK_PRICE = ModelPrice(Decimal("3"), Decimal("15"))


def price_for(model: str, pricing: Mapping[str, ModelPrice] = PRICING) -> ModelPrice | None:
    return pricing.get(model)


def cost_micros(
    model: str,
    usage: TokenUsage,
    pricing: Mapping[str, ModelPrice] = PRICING,
) -> int:
    """Narx mikro-dollarda (1e-6 USD), yuqoriga yaxlitlanadi. $/MTok = mikro-$/token."""
    price = pricing.get(model, FALLBACK_PRICE)
    total_in = usage.input_tokens + usage.cached_input_tokens
    in_rate, out_rate = price.input_per_mtok, price.output_per_mtok
    if (
        price.long_threshold is not None
        and total_in > price.long_threshold
        and price.long_input_per_mtok is not None
        and price.long_output_per_mtok is not None
    ):
        in_rate, out_rate = price.long_input_per_mtok, price.long_output_per_mtok
    cached_rate = (
        price.cached_input_per_mtok if price.cached_input_per_mtok is not None else in_rate
    )
    total = (
        usage.input_tokens * in_rate
        + usage.cached_input_tokens * cached_rate
        + usage.output_tokens * out_rate
    )
    return int(total.to_integral_value(rounding=ROUND_CEILING))
