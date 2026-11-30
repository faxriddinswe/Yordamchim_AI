"""Testlar uchun FakeProvider: tarmoqsiz, deterministik, so'rovlarni yozib boradi."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from app.llm.errors import LLMProviderError
from app.llm.types import CompletionRequest, CompletionResult, TokenUsage

Responder = Callable[[CompletionRequest], str]


class FakeProvider:
    """`responses`: ketma-ket matnlar (tugagach oxirgisi takrorlanadi) yoki `responder(request)`.

    Element `Exception` bo'lsa ko'tariladi (provayder xatosini simulyatsiya).
    """

    name = "fake"

    def __init__(
        self,
        responses: Sequence[str | Exception] | None = None,
        *,
        responder: Responder | None = None,
        usage: TokenUsage | None = None,
    ) -> None:
        self._responses = list(responses or [])
        self._responder = responder
        self._usage = usage
        self.requests: list[CompletionRequest] = []

    @property
    def calls(self) -> int:
        return len(self.requests)

    async def complete_json(self, request: CompletionRequest) -> CompletionResult:
        self.requests.append(request)
        if self._responder is not None:
            text: str | Exception = self._responder(request)
        elif self._responses:
            idx = min(len(self.requests) - 1, len(self._responses) - 1)
            text = self._responses[idx]
        else:
            raise LLMProviderError("FakeProvider: javob berilmagan")
        if isinstance(text, Exception):
            raise text
        usage = self._usage or TokenUsage(
            input_tokens=max(len(request.system + request.user) // 4, 1),
            output_tokens=max(len(text) // 4, 1),
        )
        return CompletionResult(text=text, usage=usage)
