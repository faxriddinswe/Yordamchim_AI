"""LLM xatolari. Xabarlarda prompt, kiruvchi matn yoki javob mazmuni bo'lmaydi."""

from __future__ import annotations

from app.core.errors import AppError, ExternalServiceError


class LLMError(AppError):
    code = "llm_error"


class LLMDisabled(LLMError):
    """LLM sozlanmagan (LLM_PROVIDER yo'q). Chaqiruvchi qoidaviy fallback'ga o'tadi."""

    code = "llm_disabled"


class BudgetExceeded(LLMError):
    """Oylik byudjet yoki qattiq limit tugagan. Chaqiruvchi qoidaviy fallback'ga o'tadi."""

    code = "llm_budget_exceeded"

    def __init__(self, message: str, *, hard_cap: bool) -> None:
        super().__init__(message)
        self.hard_cap = hard_cap


class InvalidLLMOutput(LLMError):
    """Model chiqishi (retry'lardan keyin ham) sxemadan o'tmadi."""

    code = "llm_invalid_output"


class LLMProviderError(LLMError, ExternalServiceError):
    """Provayder API xatosi (tarmoq, 4xx/5xx). SDK'ning ichki retry'lari tugagandan keyin."""

    code = "llm_provider_error"
