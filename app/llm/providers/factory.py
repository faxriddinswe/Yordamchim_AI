from __future__ import annotations

from app.core.config import Settings
from app.llm.errors import LLMDisabled
from app.llm.providers.base import LLMProvider


def create_provider(settings: Settings) -> LLMProvider:
    """LLM_PROVIDER bo'yicha adapter. Provayder importi shu yerda (kech)."""
    name = settings.llm_provider
    timeout = float(settings.llm_request_timeout_seconds)
    if name == "anthropic" and settings.anthropic_api_key is not None:
        from app.llm.providers.anthropic import AnthropicProvider

        return AnthropicProvider(settings.anthropic_api_key.get_secret_value(), timeout=timeout)
    if name == "openai" and settings.openai_api_key is not None:
        from app.llm.providers.openai import OpenAIProvider

        return OpenAIProvider(settings.openai_api_key.get_secret_value(), timeout=timeout)
    if name == "gemini" and settings.gemini_api_key is not None:
        from app.llm.providers.gemini import GeminiProvider

        return GeminiProvider(settings.gemini_api_key.get_secret_value(), timeout=timeout)
    raise LLMDisabled("LLM sozlanmagan (LLM_PROVIDER / kalit yo'q)")
