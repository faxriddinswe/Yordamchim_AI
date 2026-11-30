"""Eval to'plami tuzilmasi va yadro mantiq (FakeProvider, har doim, tarmoqsiz)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from app.core.clock import FixedClock
from app.core.db import session_scope
from app.core.repositories import UserRepository
from app.llm.budget import BudgetGuard
from app.llm.cache import LLMCacheStore
from app.llm.providers.fake import FakeProvider
from app.llm.router import Router
from app.llm.schemas.tasks import FinanceOutput, ReminderOutput
from app.llm.service import LLMService
from app.llm.usage import UsageRecorder
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.eval.cases import FINANCE_CASES, NOW, REMINDER_CASES
from tests.eval.harness import (
    oracle_finance,
    oracle_provider,
    oracle_reminder,
    reminder_input,
    run_finance,
    run_reminder,
)
from tests.eval.scoring import CONFIDENT, score_finance, score_reminder


def test_case_counts_and_ids() -> None:
    assert len(REMINDER_CASES) >= 30
    assert len(FINANCE_CASES) >= 30
    ids = [c.id for c in REMINDER_CASES] + [c.id for c in FINANCE_CASES]
    assert len(ids) == len(set(ids))
    for cases in (REMINDER_CASES, FINANCE_CASES):
        langs = {c.lang for c in cases}
        assert langs == {"uz", "uz-cyr", "ru", "en"}
        for lang in langs:
            assert sum(c.lang == lang for c in cases) >= 4
        assert len({c.text for c in cases}) == len(cases)  # oracle matn bo'yicha qidiradi


def test_expected_values_match_schema() -> None:
    for rc in REMINDER_CASES:
        out = ReminderOutput.model_validate(oracle_reminder(rc))
        assert score_reminder(rc, out).exact
        if rc.due is not None:
            due = datetime.fromisoformat(rc.due)
            assert due > NOW  # eslatma kelajakda
            if not rc.time_specified:
                assert (due.hour, due.minute) == (9, 0)
        if rc.recurrence is None:
            assert rc.interval == 1 and not rc.weekdays
        else:
            assert rc.due is not None
        if rc.recurrence == "weekly" and rc.weekdays:
            first = datetime.fromisoformat(rc.due or "")
            assert first.strftime("%a").lower()[:3] in rc.weekdays
    for fc in FINANCE_CASES:
        out2 = FinanceOutput.model_validate(oracle_finance(fc))
        assert score_finance(fc, out2).exact
        assert out2.total() == fc.total


def test_coverage_of_tricky_features() -> None:
    texts = " ".join(c.text for c in FINANCE_CASES).casefold()
    for token in ("mln", "млн", "ming", "k ", "тыс", "$", "евро", "dollar"):
        assert token in texts + " "
    rem = " ".join(c.text for c in REMINDER_CASES).casefold()
    assert "har kuni" in rem and "каждый" in rem and "every" in rem
    assert any(c.due is None for c in REMINDER_CASES)
    assert any(not c.time_specified and c.due for c in REMINDER_CASES)
    assert any(
        "system" in c.text.casefold() or "игнорируй" in c.text.casefold() for c in REMINDER_CASES
    )


async def _service(
    sf: async_sessionmaker[AsyncSession], provider: FakeProvider
) -> tuple[LLMService, int]:
    clock = FixedClock(datetime(2026, 12, 1, 9, 0, tzinfo=UTC))
    async with session_scope(sf) as s:
        uid = (await UserRepository(s, clock).ensure(7, tz="Asia/Tashkent", locale="uz")).id
    usage = UsageRecorder(sf, clock)
    guard = BudgetGuard(
        sf, clock, usage, monthly_budget_usd=Decimal(3), hard_cap_usd=Decimal(5), notify=None
    )
    svc = LLMService(
        provider=provider,
        router=Router("anthropic"),
        cache=LLMCacheStore(sf, clock, timedelta(days=1)),
        usage=usage,
        budget=guard,
        clock=clock,
        rate_limit_per_minute=100_000,
    )
    return svc, uid


async def test_oracle_pipeline_is_perfect_and_sends_no_tools(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    provider = oracle_provider()
    svc, uid = await _service(session_factory, provider)
    rem = await run_reminder(svc, uid, "fake")
    fin = await run_finance(svc, uid, "fake")
    assert rem.summary()["exact_pct"] == 100.0 and rem.summary()["schema_valid_pct"] == 100.0
    assert fin.summary()["exact_pct"] == 100.0 and fin.summary()["silent_errors"] == []
    assert "exact" in rem.render() and "by language" in fin.render()
    assert provider.calls == len(REMINDER_CASES) + len(FINANCE_CASES)
    # system prompt'da v2 prompt (static), foydalanuvchi matni ramkada
    first = provider.requests[0]
    assert "recurrence_weekdays" in first.system
    assert "weekday" in first.user and "Tuesday" in first.user
    assert reminder_input(REMINDER_CASES[0]).now_local == "2026-12-01T14:00"


async def test_scoring_detects_wrong_and_silent_errors(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    def wrong(req: object) -> str:
        # har doim bir xil noto'g'ri, ammo ishonchli javob
        return json.dumps(
            {
                "kind": "expense",
                "amount": "5",
                "multiplier": "none",
                "currency": "UZS",
                "category": None,
                "note": None,
                "confidence": 0.99,
            }
        )

    svc, uid = await _service(session_factory, FakeProvider(responder=wrong))
    fin = await run_finance(svc, uid, "fake", cases=FINANCE_CASES[:5])
    s = fin.summary()
    assert s["exact_pct"] < 100.0
    assert s["silent_errors"]  # noto'g'ri va confidence >= CONFIDENT
    assert CONFIDENT == 0.8
    assert fin.render().count("FAIL") == len(s["failures"])


async def test_invalid_output_counted_not_crashing(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    svc, uid = await _service(session_factory, FakeProvider(["not json"]))
    rem = await run_reminder(svc, uid, "fake", cases=REMINDER_CASES[:3])
    s = rem.summary()
    assert s["schema_valid_pct"] == 0.0 and s["exact_pct"] == 0.0
    assert all(f["error"] == "InvalidLLMOutput" for f in s["failures"])


@pytest.mark.parametrize("flag", [["--task", "finance"], []])
async def test_cli_fake_mode_runs(flag: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    from tests.eval.run import main_async, parse_args

    code = await main_async(parse_args(flag))
    assert code == 0
    out = capsys.readouterr().out
    assert "finance_parse" in out and "exact        : 100.0%" in out


async def test_cli_live_skips_without_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.eval.run import main_async, parse_args

    for k in ("LLM_PROVIDER", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(str(tmp_path))  # .env'siz
    code = await main_async(parse_args(["--live"]))
    assert code == 0
    assert "SKIP" in capsys.readouterr().out
