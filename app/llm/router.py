"""task -> tier -> (provayder, model, max tokens). Provayder va modellar env orqali."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.llm.tasks import TaskSpec
from app.llm.types import Tier

ProviderName = Literal["anthropic", "openai", "gemini"]

# ADR-0004, 3-bo'lim. # VERIFY: model nomlari provayder hujjatidan qayta tekshirilmadi
DEFAULT_MODELS: dict[ProviderName, dict[Tier, str]] = {
    "anthropic": {Tier.CHEAP: "claude-haiku-5-5", Tier.STRONG: "claude-sonnet-5-5"},
    "openai": {Tier.CHEAP: "gpt-5-nano", Tier.STRONG: "gpt-5-mini"},
    "gemini": {Tier.CHEAP: "gemini-3.1-flash-lite", Tier.STRONG: "gemini-3.8-flash"},
}

# Reasoning/thinking tokenlari chiqish limitiga kiradi (strict max_tokens). Barcha
# qo'llab-quvvatlanadigan modellar thinking ishlatadi (Claude 5.x adaptive, gpt-5 reasoning,
# Gemini 3 thinking), shuning uchun headroom effort'ga (= tier'ga) qarab beriladi va batch
# uchun BIR marta qo'shiladi (element soniga ko'paytirilmaydi). Bu faqat shift: to'lov haqiqiy
# sarfga. ADR-0004 / COSTS.md 5-bo'lim.
# VERIFY: o'lchanmagan faraz (cheap: COSTS.md effort=low ~300), 1-oy loglari bilan to'g'rilanadi.
THINKING_HEADROOM_TOKENS: dict[Tier, int] = {Tier.CHEAP: 300, Tier.STRONG: 600}


@dataclass(frozen=True, slots=True)
class ModelChoice:
    provider: ProviderName
    model: str
    tier: Tier
    max_output_tokens: int


class Router:
    def __init__(
        self,
        provider: ProviderName,
        model_cheap: str | None = None,
        model_strong: str | None = None,
    ) -> None:
        self._provider = provider
        defaults = DEFAULT_MODELS[provider]
        self._models = {
            Tier.CHEAP: model_cheap or defaults[Tier.CHEAP],
            Tier.STRONG: model_strong or defaults[Tier.STRONG],
        }

    def model_for(self, spec: TaskSpec, *, batch_size: int = 1) -> ModelChoice:
        # batch_size kirish sxemasi chegarasi bilan clamp (L-4): max_output_tokens cheksiz o'smaydi
        effective = max(1, min(batch_size, spec.max_batch)) if spec.per_item else 1
        base = spec.max_output_tokens * effective
        return ModelChoice(
            provider=self._provider,
            model=self._models[spec.tier],
            tier=spec.tier,
            max_output_tokens=base + THINKING_HEADROOM_TOKENS[spec.tier],
        )
