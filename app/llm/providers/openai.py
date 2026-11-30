"""OpenAI Chat Completions adapteri (SDK `openai==3.60.0` manbasidan tekshirilgan).

`response_format=json_schema (strict)`, `max_completion_tokens` (reasoning tokenlarini ham
o'z ichiga oladi), `reasoning_effort`, `store=False` (so'rovlarni OpenAI'da saqlamaslik).
`tools` HECH QACHON berilmaydi.
"""

from __future__ import annotations

import openai

from app.llm.errors import LLMProviderError, is_maybe_billed
from app.llm.types import CompletionRequest, CompletionResult, TokenUsage


class OpenAIProvider:
    name = "openai"

    def __init__(
        self,
        api_key: str | None = None,
        *,
        timeout: float = 30.0,
        max_retries: int = 2,
        client: openai.AsyncOpenAI | None = None,
    ) -> None:
        self._client = client or openai.AsyncOpenAI(
            api_key=api_key, timeout=timeout, max_retries=max_retries
        )

    async def complete_json(self, request: CompletionRequest) -> CompletionResult:
        try:
            resp = await self._client.chat.completions.create(
                model=request.model,
                messages=[
                    {"role": "system", "content": request.system},
                    {"role": "user", "content": request.user},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "result",
                        "schema": request.json_schema,
                        "strict": True,
                    },
                },
                max_completion_tokens=request.max_output_tokens,
                reasoning_effort=request.effort,
                store=False,
            )
        except openai.OpenAIError as exc:
            status = getattr(exc, "status_code", None)
            raise LLMProviderError(
                f"openai API xatosi: {type(exc).__name__} status={status}",
                maybe_billed=is_maybe_billed(status),
            ) from None
        if not resp.choices:
            raise LLMProviderError("openai: bo'sh javob (choices yo'q)")
        choice = resp.choices[0]
        text = choice.message.content or ""  # refusal bo'lsa matn bo'sh -> validatsiya xatosi
        u = resp.usage
        if u is None:
            usage = TokenUsage()
        else:
            cached = (u.prompt_tokens_details.cached_tokens or 0) if u.prompt_tokens_details else 0
            # prompt_tokens keshlangan qismni ham o'z ichiga oladi
            usage = TokenUsage(
                input_tokens=max(u.prompt_tokens - cached, 0),
                cached_input_tokens=cached,
                output_tokens=u.completion_tokens,
            )
        return CompletionResult(text=text, usage=usage, truncated=choice.finish_reason == "length")
