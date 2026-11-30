from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import aiohttp
import anthropic
import httpx2
import openai
import pytest
from app.core.clock import FixedClock
from app.core.config import Settings, load_settings
from app.core.errors import ConfigError
from app.llm import build_llm
from app.llm.cache import cache_key
from app.llm.client import DisabledLLM
from app.llm.errors import LLMDisabled, LLMProviderError
from app.llm.pricing import FALLBACK_PRICE, PRICING, cost_micros
from app.llm.providers.anthropic import AnthropicProvider
from app.llm.providers.factory import create_provider
from app.llm.providers.gemini import GeminiProvider
from app.llm.providers.openai import OpenAIProvider
from app.llm.router import DEFAULT_MODELS, Router
from app.llm.schema import provider_json_schema
from app.llm.schemas.tasks import (
    FinanceInput,
    FinanceOutput,
    IntentInput,
    ReminderOutput,
)
from app.llm.tasks import TASKS
from app.llm.types import CompletionRequest, TaskName, Tier, TokenUsage
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

REQ = CompletionRequest(
    model="m", system="sys", user="usr", json_schema={"type": "object"}, max_output_tokens=123
)


def test_every_task_has_prompt_and_spec() -> None:
    assert set(TASKS) == set(TaskName)
    for spec in TASKS.values():
        assert spec.load_prompt()
        assert spec.max_output_tokens > 0
    assert TASKS[TaskName.COVER_LETTER].tier is Tier.STRONG
    cheap = [t for t, s in TASKS.items() if s.tier is Tier.CHEAP]
    assert len(cheap) == 7
    critical = {t.value for t, s in TASKS.items() if s.critical}
    assert critical == {"intent_classify", "reminder_parse", "finance_parse"}


def test_router_defaults_and_overrides() -> None:
    spec = TASKS[TaskName.INTENT_CLASSIFY]
    assert Router("openai").model_for(spec).model == DEFAULT_MODELS["openai"][Tier.CHEAP]
    assert Router("gemini", model_cheap="custom").model_for(spec).model == "custom"
    cover = TASKS[TaskName.COVER_LETTER]
    assert Router("anthropic").model_for(cover).model == "claude-sonnet-5-5"


def test_cost_micros() -> None:
    u = TokenUsage(input_tokens=50_000, cached_input_tokens=0, output_tokens=10_000)
    assert cost_micros("claude-haiku-5-5", u) == 10_000  # 5000 + 5000
    assert cost_micros("claude-sonnet-5-5", u) == 200_000
    # uzun prompt (>100k) Haiku narxi
    long = TokenUsage(input_tokens=200_000, output_tokens=0)
    assert cost_micros("claude-haiku-5-5", long) == 100_000
    # noma'lum model: nol emas, konservativ
    assert cost_micros("unknown-model", TokenUsage(1000, 0, 1000)) == int(
        (FALLBACK_PRICE.input_per_mtok + FALLBACK_PRICE.output_per_mtok) * 1000
    )
    assert cost_micros("claude-haiku-5-5", TokenUsage(1, 0, 1)) >= 1  # yuqoriga yaxlitlanadi
    assert all(isinstance(p.input_per_mtok, Decimal) for p in PRICING.values())


def test_provider_schema_is_strict_and_still_validates() -> None:
    schema = provider_json_schema(FinanceOutput)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    text = str(schema)
    assert "pattern" not in text and "maximum" not in text and "default" not in text
    rem = provider_json_schema(ReminderOutput)
    assert rem["additionalProperties"] is False
    with pytest.raises(ValueError, match="naive"):
        ReminderOutput.model_validate(
            {
                "text": "x",
                "due_local": "2026-12-01T09:00:00+05:00",
                "time_specified": True,
                "tz": "Asia/Tashkent",
                "recurrence": None,
                "recurrence_interval": 1,
                "recurrence_weekdays": [],
                "confidence": 1,
            }
        )


def test_cache_key_stable_and_sensitive() -> None:
    a = cache_key("t", "v1", "m", IntentInput(text="salom"))
    assert a == cache_key("t", "v1", "m", IntentInput(text="salom"))
    assert len(a) == 64
    assert a != cache_key("t", "v2", "m", IntentInput(text="salom"))
    assert a != cache_key("t", "v1", "m2", IntentInput(text="salom"))
    assert a != cache_key("t", "v1", "m", IntentInput(text="salom!"))
    assert a != cache_key("t2", "v1", "m", FinanceInput(text="salom"))


# --- adapterlar (soxta SDK klientlari) ---


async def test_anthropic_adapter_request_and_usage() -> None:
    seen: dict[str, Any] = {}

    async def create(**kw: Any) -> Any:
        seen.update(kw)
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking", thinking="..."),
                SimpleNamespace(type="text", text='{"a":1}'),
            ],
            usage=SimpleNamespace(
                input_tokens=10,
                cache_creation_input_tokens=None,
                cache_read_input_tokens=5,
                output_tokens=7,
            ),
            stop_reason="max_tokens",
        )

    client: Any = SimpleNamespace(messages=SimpleNamespace(create=create))
    res = await AnthropicProvider(client=client).complete_json(REQ)
    assert res.text == '{"a":1}'
    assert res.usage == TokenUsage(10, 5, 7)
    assert res.truncated
    assert "tools" not in seen and "tool_choice" not in seen
    assert seen["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": {"type": "object"}},
    }
    assert seen["max_tokens"] == 123 and seen["system"] == "sys"


async def test_openai_adapter_request_and_usage() -> None:
    seen: dict[str, Any] = {}

    async def create(**kw: Any) -> Any:
        seen.update(kw)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content='{"a":1}'), finish_reason="stop")
            ],
            usage=SimpleNamespace(
                prompt_tokens=100,
                completion_tokens=20,
                prompt_tokens_details=SimpleNamespace(cached_tokens=40),
            ),
        )

    client: Any = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    res = await OpenAIProvider(client=client).complete_json(REQ)
    assert res.usage == TokenUsage(60, 40, 20)
    assert not res.truncated
    assert "tools" not in seen and "tool_choice" not in seen
    assert seen["store"] is False
    assert seen["response_format"]["json_schema"]["strict"] is True
    assert seen["max_completion_tokens"] == 123
    assert seen["messages"][0]["role"] == "system"


async def test_gemini_adapter_request_and_usage() -> None:
    seen: dict[str, Any] = {}

    async def generate_content(**kw: Any) -> Any:
        seen.update(kw)
        return SimpleNamespace(
            text='{"a":1}',
            usage_metadata=SimpleNamespace(
                prompt_token_count=100,
                cached_content_token_count=None,
                candidates_token_count=15,
                thoughts_token_count=30,
            ),
            candidates=[SimpleNamespace(finish_reason="STOP")],
        )

    client: Any = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    )
    res = await GeminiProvider(client=client).complete_json(REQ)
    assert res.usage == TokenUsage(100, 0, 45)  # thinking chiqishga qo'shiladi
    cfg = seen["config"]
    assert cfg.tools is None and cfg.automatic_function_calling is None
    assert cfg.response_mime_type == "application/json"
    assert cfg.response_json_schema == {"type": "object"}
    assert cfg.max_output_tokens == 123


_HTTPX_REQ = httpx2.Request("POST", "https://example.invalid")


def _raising(exc: Exception) -> Any:
    async def fn(**_: Any) -> Any:
        raise exc

    return fn


@pytest.mark.parametrize(
    "exc",
    [
        httpx2.ConnectError("boom secret-prompt", request=_HTTPX_REQ),
        httpx2.ReadTimeout("slow", request=_HTTPX_REQ),
        aiohttp.ClientConnectionError("down"),
        TimeoutError("t"),
        ConnectionResetError("r"),
    ],
)
async def test_gemini_wraps_network_errors(exc: Exception) -> None:
    client: Any = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=_raising(exc)))
    )
    with pytest.raises(LLMProviderError) as ei:
        await GeminiProvider(client=client).complete_json(REQ)
    assert "secret-prompt" not in str(ei.value)


async def test_gemini_wraps_api_error() -> None:
    from google.genai import errors as genai_errors

    exc = genai_errors.APIError(500, {"error": {"message": "x", "status": "INTERNAL"}})
    client: Any = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=_raising(exc)))
    )
    with pytest.raises(LLMProviderError):
        await GeminiProvider(client=client).complete_json(REQ)


async def test_anthropic_wraps_connection_and_timeout() -> None:
    for exc in (
        anthropic.APIConnectionError(request=_HTTPX_REQ),
        anthropic.APITimeoutError(request=_HTTPX_REQ),
    ):
        client: Any = SimpleNamespace(messages=SimpleNamespace(create=_raising(exc)))
        with pytest.raises(LLMProviderError):
            await AnthropicProvider(client=client).complete_json(REQ)


async def test_openai_wraps_connection_and_timeout() -> None:
    for exc in (
        openai.APIConnectionError(request=_HTTPX_REQ),
        openai.APITimeoutError(request=_HTTPX_REQ),
    ):
        client: Any = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=_raising(exc)))
        )
        with pytest.raises(LLMProviderError):
            await OpenAIProvider(client=client).complete_json(REQ)


def test_thinking_headroom_by_tier() -> None:
    r = Router("anthropic")
    assert r.model_for(TASKS[TaskName.INTENT_CLASSIFY]).max_output_tokens == 100 + 300
    assert r.model_for(TASKS[TaskName.COVER_LETTER]).max_output_tokens == 600 + 600


# --- config / composition ---


def test_config_llm_requires_key_for_selected_provider(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir("/")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ConfigError) as ei:
        load_settings()
    assert "ANTHROPIC_API_KEY" in str(ei.value)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret-value")
    s = load_settings()
    assert s.llm_provider == "anthropic"
    assert "sk-ant-secret-value" not in repr(s)
    assert s.llm_monthly_budget_usd == Decimal(3) and s.llm_hard_cap_usd == Decimal(5)
    monkeypatch.setenv("LLM_HARD_CAP_USD", "2")
    with pytest.raises(ConfigError):
        load_settings()


async def test_llm_disabled_without_provider(
    valid_env: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
) -> None:
    settings = Settings(_env_file=None)
    assert settings.llm_provider is None
    client, _, _ = build_llm(settings, session_factory, clock)
    assert isinstance(client, DisabledLLM)
    with pytest.raises(LLMDisabled):
        await client.run(
            TaskName.INTENT_CLASSIFY, IntentInput(text="x"), output=FinanceOutput, user_id=1
        )
    with pytest.raises(LLMDisabled):
        create_provider(settings)


def test_factory_builds_selected_provider(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for prov, key, cls in (
        ("anthropic", "ANTHROPIC_API_KEY", AnthropicProvider),
        ("openai", "OPENAI_API_KEY", OpenAIProvider),
        ("gemini", "GEMINI_API_KEY", GeminiProvider),
    ):
        monkeypatch.setenv("LLM_PROVIDER", prov)
        monkeypatch.setenv(key, "dummy-key-not-real")
        assert isinstance(create_provider(Settings(_env_file=None)), cls)
        monkeypatch.delenv(key)


def test_no_provider_imports_in_feature_layer() -> None:
    """Feature modullari provayder SDK'sini to'g'ridan-to'g'ri import qilmasligi kerak."""
    import pathlib

    root = pathlib.Path(__file__).parent.parent / "app"
    for path in root.rglob("*.py"):
        if "llm" in path.parts[len(root.parts) :]:
            continue
        text = path.read_text(encoding="utf-8")
        for sdk in (
            "import anthropic",
            "import openai",
            "from google import genai",
            "google.genai",
        ):
            assert sdk not in text, f"{path}: {sdk}"
