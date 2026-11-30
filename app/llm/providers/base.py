from __future__ import annotations

from typing import Protocol

from app.llm.types import CompletionRequest, CompletionResult


class LLMProvider(Protocol):
    """Provayder adapteri. Faqat matn -> JSON matn. Asbob/function calling YO'Q."""

    name: str

    async def complete_json(self, request: CompletionRequest) -> CompletionResult:
        """Xatoda `LLMProviderError` ko'taradi (xabarda kontent yo'q)."""
        ...
