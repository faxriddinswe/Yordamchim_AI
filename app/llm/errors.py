"""LLM xatolari. Xabarlarda prompt, kiruvchi matn yoki javob mazmuni bo'lmaydi."""

from __future__ import annotations

from app.core.errors import AppError, ExternalServiceError
from app.llm.types import TokenUsage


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


def is_maybe_billed(status: object) -> bool:
    """HTTP status bo'yicha: 4xx (408 dan tashqari) provayder generatsiya boshlamagan => haq yo'q.
    Status yo'q (tarmoq/timeout) yoki 5xx/408 => haq olingan bo'lishi mumkin (konservativ)."""
    return not (isinstance(status, int) and 400 <= status < 500 and status != 408)


class LLMProviderError(LLMError, ExternalServiceError):
    """Provayder API xatosi (tarmoq, 4xx/5xx). SDK'ning ichki retry'lari tugagandan keyin."""

    code = "llm_provider_error"

    def __init__(
        self,
        message: str,
        *,
        usage: TokenUsage | None = None,
        maybe_billed: bool = True,
    ) -> None:
        """`usage`: provayder xatoda ham token ma'lumotini bergan bo'lsa (aniq narx).
        `maybe_billed=False`: provayder aniq haq olmaydigan xato (4xx: auth, validatsiya, 429).
        Aks holda (timeout/5xx/noma'lum) service konservativ taxminiy narx yozadi (L-2)."""
        super().__init__(message)
        self.usage = usage
        self.maybe_billed = maybe_billed


class LLMRateLimited(LLMError):
    """Owner uchun lokal tezlik limiti (daqiqada N chaqiruv) oshdi. Fallback'ga o'tiladi."""

    code = "llm_rate_limited"
