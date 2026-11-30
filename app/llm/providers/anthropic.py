"""Anthropic Messages API adapteri (SDK `anthropic==2.14.0` manbasidan tekshirilgan).

Structured output: `output_config={"format": {"type": "json_schema", "schema": ...}}`,
`output_config.effort` thinking sarfini cheklaydi. `tools`/`tool_choice` HECH QACHON berilmaydi.
"""

from __future__ import annotations

from typing import Any

import anthropic

from app.llm.errors import LLMProviderError, is_maybe_billed
from app.llm.types import CompletionRequest, CompletionResult, TokenUsage


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str | None = None,
        *,
        timeout: float = 30.0,
        max_retries: int = 2,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self._client = client or anthropic.AsyncAnthropic(
            api_key=api_key, timeout=timeout, max_retries=max_retries
        )

    async def complete_json(self, request: CompletionRequest) -> CompletionResult:
        try:
            msg = await self._client.messages.create(
                model=request.model,
                max_tokens=request.max_output_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.user}],
                output_config={
                    "effort": request.effort,
                    "format": {"type": "json_schema", "schema": request.json_schema},
                },
            )
        except anthropic.APIError as exc:
            status = getattr(exc, "status_code", None)
            raise LLMProviderError(
                f"anthropic API xatosi: {type(exc).__name__} status={status}",
                maybe_billed=is_maybe_billed(status),
            ) from None
        text = "".join(block.text for block in msg.content if block.type == "text")
        u: Any = msg.usage
        usage = TokenUsage(
            input_tokens=u.input_tokens or 0,
            cache_write_tokens=u.cache_creation_input_tokens or 0,
            cached_input_tokens=u.cache_read_input_tokens or 0,
            output_tokens=u.output_tokens or 0,
        )
        return CompletionResult(text=text, usage=usage, truncated=msg.stop_reason == "max_tokens")
