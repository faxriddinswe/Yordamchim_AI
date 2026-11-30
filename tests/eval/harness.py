"""Eval yuguruvchisi: `LLMClient` orqali barcha misollarni ishga tushiradi (fake/haqiqiy)."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from app.llm.client import LLMClient
from app.llm.errors import LLMError, LLMRateLimited
from app.llm.providers.fake import FakeProvider
from app.llm.schemas.common import LLMModel
from app.llm.schemas.tasks import FinanceInput, FinanceOutput, ReminderInput, ReminderOutput
from app.llm.types import CompletionRequest, TaskName

from tests.eval.cases import (
    FINANCE_CASES,
    NOW,
    REMINDER_CASES,
    TZ,
    FinanceCase,
    ReminderCase,
)
from tests.eval.scoring import (
    CaseResult,
    Report,
    invalid_result,
    score_finance,
    score_reminder,
)

_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def reminder_input(case: ReminderCase) -> ReminderInput:
    return ReminderInput.from_local(case.text, NOW, TZ)


def finance_input(case: FinanceCase) -> FinanceInput:
    return FinanceInput(text=case.text)


def oracle_reminder(case: ReminderCase) -> dict[str, Any]:
    """Kutilgan natijadan to'g'ri JSON (FakeProvider "ideal model")."""
    return {
        "text": case.keywords[0] if case.keywords else case.text,
        "due_local": case.due,
        "time_specified": case.time_specified,
        "tz": TZ,
        "recurrence": case.recurrence,
        "recurrence_interval": case.interval,
        "recurrence_weekdays": list(case.weekdays),
        "confidence": 0.95,
    }


def oracle_finance(case: FinanceCase) -> dict[str, Any]:
    """Raqamni xom raqam + ko'paytirgichga ajratadi (model qilishi kerak bo'lgan ish)."""
    for mult, factor in (("billion", 10**9), ("million", 10**6), ("thousand", 10**3)):
        if case.total != 0 and case.total % factor == 0 and case.total >= factor:
            return _fin(case, str(int(case.total // factor)), mult)
    return _fin(case, format(case.total.normalize(), "f") if case.total else "0", "none")


def _fin(case: FinanceCase, amount: str, mult: str) -> dict[str, Any]:
    return {
        "kind": case.kind,
        "amount": amount,
        "multiplier": mult,
        "currency": case.currency,
        "category": None,
        "note": None,
        "confidence": 0.0 if case.total == 0 else 0.95,
    }


def oracle_provider() -> FakeProvider:
    """Kirishdagi `text` bo'yicha kutilgan javobni qaytaradi (so'rov JSON'ini o'qiydi)."""
    rem = {c.text: oracle_reminder(c) for c in REMINDER_CASES}
    fin = {c.text: oracle_finance(c) for c in FINANCE_CASES}

    def responder(req: CompletionRequest) -> str:
        m = _JSON_RE.search(req.user)
        assert m is not None
        text = json.loads(m.group(0))["text"]
        table = rem if text in rem else fin
        return json.dumps(table[text], ensure_ascii=False)

    return FakeProvider(responder=responder)


async def _call[T: LLMModel](
    llm: LLMClient,
    task: TaskName,
    payload: ReminderInput | FinanceInput,
    output: type[T],
    user_id: int,
) -> T:
    """Haqiqiy provayderda 20/daq limitiga tushsa kutib qayta uriniladi (eval'ga xos)."""
    for _ in range(60):
        try:
            return await llm.run(task, payload, output=output, user_id=user_id)
        except LLMRateLimited:
            await asyncio.sleep(3)
    raise LLMRateLimited("eval: rate limit")


Counter = Callable[[str], Awaitable[tuple[int, int, float | None]]]


async def run_reminder(
    llm: LLMClient,
    user_id: int,
    model: str,
    counter: Counter | None = None,
    cases: Sequence[ReminderCase] = REMINDER_CASES,
) -> Report:
    results: list[CaseResult] = []
    for case in cases:
        try:
            out = await _call(
                llm, TaskName.REMINDER_PARSE, reminder_input(case), ReminderOutput, user_id
            )
            results.append(score_reminder(case, out))
        except LLMError as exc:
            results.append(invalid_result(case.id, case.lang, case.text, type(exc).__name__))
    return await _finish("reminder_parse", model, results, counter)


async def run_finance(
    llm: LLMClient,
    user_id: int,
    model: str,
    counter: Counter | None = None,
    cases: Sequence[FinanceCase] = FINANCE_CASES,
) -> Report:
    results: list[CaseResult] = []
    for case in cases:
        try:
            out = await _call(
                llm, TaskName.FINANCE_PARSE, finance_input(case), FinanceOutput, user_id
            )
            results.append(score_finance(case, out))
        except LLMError as exc:
            results.append(invalid_result(case.id, case.lang, case.text, type(exc).__name__))
    return await _finish("finance_parse", model, results, counter)


async def _finish(
    task: str, model: str, results: list[CaseResult], counter: Counter | None
) -> Report:
    report = Report(task, model, results)
    if counter is not None:
        report.input_tokens, report.output_tokens, report.cost_usd = await counter(task)
    return report
