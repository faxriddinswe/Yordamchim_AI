"""Google Gemini adapteri (SDK `google-genai==3.6.1` manbasidan tekshirilgan).

FAQAT paid tier kalit (free tier ma'lumotni mahsulotni yaxshilashga ishlatadi).
`tools` va automatic function calling HECH QACHON berilmaydi.
"""

from __future__ import annotations

import aiohttp
import httpx2
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as gtypes

from app.llm.errors import LLMProviderError, is_maybe_billed
from app.llm.types import CompletionRequest, CompletionResult, TokenUsage

_LEVELS = {"low": gtypes.ThinkingLevel.LOW, "medium": gtypes.ThinkingLevel.MEDIUM}


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str | None = None,
        *,
        timeout: float = 30.0,
        client: genai.Client | None = None,
    ) -> None:
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=gtypes.HttpOptions(timeout=int(timeout * 1000)),  # millisekund
        )

    async def complete_json(self, request: CompletionRequest) -> CompletionResult:
        config = gtypes.GenerateContentConfig(
            system_instruction=request.system,
            response_mime_type="application/json",
            response_json_schema=request.json_schema,
            max_output_tokens=request.max_output_tokens,
            thinking_config=gtypes.ThinkingConfig(thinking_level=_LEVELS[request.effort]),
        )
        try:
            resp = await self._client.aio.models.generate_content(
                model=request.model, contents=request.user, config=config
            )
        except genai_errors.APIError as exc:
            code = getattr(exc, "code", None)
            raise LLMProviderError(
                f"gemini API xatosi: {type(exc).__name__} status={code}",
                maybe_billed=is_maybe_billed(code),
            ) from None
        except (httpx2.HTTPError, aiohttp.ClientError, TimeoutError, OSError) as exc:
            # SDK tarmoq/timeout xatolarini o'ramasligi mumkin (httpx2/aiohttp to'g'ridan-to'g'ri)
            raise LLMProviderError(f"gemini tarmoq xatosi: {type(exc).__name__}") from None
        text = resp.text or ""
        um = resp.usage_metadata
        if um is None:
            usage = TokenUsage()
        else:
            cached = um.cached_content_token_count or 0
            usage = TokenUsage(
                input_tokens=max((um.prompt_token_count or 0) - cached, 0),
                cached_input_tokens=cached,
                # thinking tokenlari chiqish sifatida hisoblanadi
                output_tokens=(um.candidates_token_count or 0) + (um.thoughts_token_count or 0),
            )
        finish = resp.candidates[0].finish_reason if resp.candidates else None
        return CompletionResult(
            text=text, usage=usage, truncated=finish == gtypes.FinishReason.MAX_TOKENS
        )
