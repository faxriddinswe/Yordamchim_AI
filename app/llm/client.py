"""Feature modullari uchun yagona interfeys: `LLMClient` (port). Provayder bilmaydi."""

from __future__ import annotations

from typing import Protocol, TypeVar

from pydantic import BaseModel

from app.llm.errors import LLMDisabled
from app.llm.types import TaskName

T = TypeVar("T", bound=BaseModel)


class LLMClient(Protocol):
    async def run(
        self,
        task: TaskName,
        payload: BaseModel,
        *,
        output: type[T],
        user_id: int,
        batch_size: int = 1,
    ) -> T:
        """Sxema bilan tasdiqlangan natija.

        Ko'taradigan xatolar (hammasi `LLMError`): `LLMDisabled`, `BudgetExceeded`,
        `InvalidLLMOutput`, `LLMProviderError`. Chaqiruvchi qoidaviy fallback'ga o'tishi kerak.
        `payload` allaqachon kesilgan va sezgir qismlardan tozalangan bo'lishi shart.
        """
        ...


class DisabledLLM:
    """LLM_PROVIDER yo'q: har chaqiruv `LLMDisabled`."""

    async def run(
        self,
        task: TaskName,
        payload: BaseModel,
        *,
        output: type[T],
        user_id: int,
        batch_size: int = 1,
    ) -> T:
        raise LLMDisabled("LLM o'chiq (LLM_PROVIDER sozlanmagan)")
