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

# Reasoning/thinking tokenlari chiqish limitiga kiradi (COSTS.md: effort=low da ~300 token)
THINKING_HEADROOM_TOKENS = 500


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
        base = spec.max_output_tokens * (batch_size if spec.per_item else 1)
        return ModelChoice(
            provider=self._provider,
            model=self._models[spec.tier],
            tier=spec.tier,
            max_output_tokens=base + THINKING_HEADROOM_TOKENS,
        )
