from __future__ import annotations

from datetime import datetime

import pytest
from app.llm.errors import BudgetExceeded, InvalidLLMOutput, LLMDisabled, LLMProviderError
from app.llm.schemas.tasks import ReminderOutput
from app.modules.reminders.errors import ReminderParseFailed
from app.modules.reminders.parser import ReminderParser
from app.modules.reminders.rules import parse_rules

from tests.sched_helpers import FakeLLM

NOW = datetime(2026, 11, 30, 14, 0)  # dushanba 14:00 (naive mahalliy)


def p(text: str):  # type: ignore[no-untyped-def]
    return parse_rules(text, NOW)


@pytest.mark.parametrize(
    ("text", "due", "task", "conf"),
    [
        ("ertaga 10da dori ichish", datetime(2026, 12, 1, 10, 0), "dori ichish", 0.9),
        ("Ertaga soat 10:30 da uchrashuv", datetime(2026, 12, 1, 10, 30), "uchrashuv", 0.9),
        ("bugun 18:30 sport", datetime(2026, 11, 30, 18, 30), "sport", 0.9),
        ("завтра в 9 позвонить маме", datetime(2026, 12, 1, 9, 0), "позвонить маме", 0.9),
        ("tomorrow at 15:00 call mom", datetime(2026, 12, 1, 15, 0), "call mom", 0.9),
        ("indinga 12:00 bank", datetime(2026, 12, 2, 12, 0), "bank", 0.9),
        ("dushanba 9da dars", datetime(2026, 12, 7, 9, 0), "dars", 0.9),  # bugun dushanba, o'tgan
        ("juma 17:00 futbol", datetime(2026, 12, 4, 17, 0), "futbol", 0.9),
        ("15-dekabr 10:00 tug'ilgan kun", datetime(2026, 12, 15, 10, 0), "tug'ilgan kun", 0.9),
        ("10.01 14:00 imtihon", datetime(2027, 1, 10, 14, 0), "imtihon", 0.9),
        ("20:00 xabar yozish", datetime(2026, 11, 30, 20, 0), "xabar yozish", 0.85),
        ("10:00 yig'ilish", datetime(2026, 12, 1, 10, 0), "yig'ilish", 0.85),  # bugun 10:00 o'tgan
        ("30 minutdan keyin choy", datetime(2026, 11, 30, 14, 30), "choy", 0.9),
        ("2 soatdan keyin dori", datetime(2026, 11, 30, 16, 0), "dori", 0.9),
        ("через 15 минут выключить плиту", datetime(2026, 11, 30, 14, 15), "выключить плиту", 0.9),
        ("in 3 days pay rent", datetime(2026, 12, 3, 14, 0), "pay rent", 0.9),
        ("ertaga kechqurun 7da kino", datetime(2026, 12, 1, 19, 0), "kino", 0.9),
        ("ertaga ertalab 8da yugurish", datetime(2026, 12, 1, 8, 0), "yugurish", 0.9),
    ],
)
def test_rules_parse(text: str, due: datetime, task: str, conf: float) -> None:
    r = p(text)
    assert r is not None
    assert (r.due_local, r.text, r.confidence) == (due, task, conf)
    assert r.recurrence is None


def test_rules_recurrence() -> None:
    r = p("har kuni 9:00 vitamin")
    assert r is not None and r.recurrence == "daily" and r.text == "vitamin"
    assert r.due_local == datetime(2026, 12, 1, 9, 0)
    r = p("har dushanba 10da hisobot")
    assert (
        r is not None and r.recurrence == "weekly" and r.due_local == datetime(2026, 12, 7, 10, 0)
    )
    r = p("каждый день в 8:00 зарядка")
    assert r is not None and r.recurrence == "daily"
    r = p("every month 1.12 pay")  # sana+takror; vaqt yo'q -> past ishonch
    assert r is not None and r.recurrence == "monthly" and r.confidence < 0.8


def test_rules_low_confidence_cases() -> None:
    r = p("ertaga dori ichish")  # sana bor, soat yo'q
    assert r is not None and r.confidence == 0.6 and r.due_local == datetime(2026, 12, 1, 9, 0)
    r = p("ertaga 5da uchrashuv")  # 05:00 yoki 17:00? noaniq
    assert r is not None and r.confidence == 0.6 and r.due_local.hour == 5


@pytest.mark.parametrize(
    "text",
    ["", "salom", "dori ichish", "ertaga 25:00 x", "ertaga 10da", "0 minutdan keyin x", "32.13 x"],
)
def test_rules_none(text: str) -> None:
    assert p(text) is None


def out(**kw: object) -> ReminderOutput:
    base: dict[str, object] = {
        "text": "dars",
        "due_local": datetime(2026, 12, 2, 10, 0),
        "time_specified": True,
        "tz": "Asia/Tashkent",
        "recurrence": None,
        "recurrence_interval": 1,
        "recurrence_weekdays": [],
        "confidence": 0.9,
    }
    base.update(kw)
    return ReminderOutput.model_validate(base)


async def parse(llm: FakeLLM | None, text: str):  # type: ignore[no-untyped-def]
    return await ReminderParser(llm).parse(text, user_id=1, now_local=NOW, tz_name="Asia/Tashkent")


async def test_rules_high_confidence_does_not_call_llm() -> None:
    llm = FakeLLM(out())
    r = await parse(llm, "ertaga 10da dori")
    assert r.source == "rules" and llm.calls == []


async def test_llm_called_exactly_once_when_rules_fail() -> None:
    llm = FakeLLM(out(text="  dars  "))
    r = await parse(llm, "chorshanbadan keyin biror payt dars")
    assert r.source == "llm" and r.text == "dars" and r.confidence == 0.9
    assert len(llm.calls) == 1
    payload = llm.calls[0][1]
    assert payload.now_local == "2026-11-30T14:00" and payload.weekday == "Monday"


async def test_llm_recurrence_weekdays_to_rrule() -> None:
    llm = FakeLLM(
        out(recurrence="weekly", recurrence_weekdays=["thu", "tue"], recurrence_interval=2)
    )
    r = await parse(llm, "Boshqa formatdagi murakkab matn")
    assert r.recurrence == "FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,TH"


async def test_llm_time_not_specified_lowers_confidence() -> None:
    r = await parse(FakeLLM(out(time_specified=False, confidence=0.95)), "murakkab matn x")
    assert r.confidence == 0.6 and r.needs_confirmation


async def test_llm_null_due_means_needs_time() -> None:
    r = await parse(FakeLLM(out(due_local=None, confidence=0.4)), "call mom")
    assert r.due_local is None and r.needs_confirmation


@pytest.mark.parametrize(
    "err",
    [
        LLMDisabled("x"),
        BudgetExceeded("x", hard_cap=False),
        InvalidLLMOutput("x"),
        LLMProviderError("x"),
    ],
)
async def test_llm_failure_falls_back_to_rules_or_fails(err: Exception) -> None:
    llm = FakeLLM(error=err)  # type: ignore[arg-type]
    # past ishonchli qoida natijasi bor: LLM xatosida o'sha qaytadi
    r = await parse(llm, "ertaga dori ichish")
    assert r.source == "rules" and r.confidence == 0.6 and len(llm.calls) == 1
    # qoida ham topmadi: ReminderParseFailed
    with pytest.raises(ReminderParseFailed) as ei:
        await parse(llm, "biror narsa qilish kerak")
    assert ei.value.reason == "unparseable"


async def test_no_llm_configured_uses_rules_only() -> None:
    assert (await parse(None, "ertaga 10da x")).source == "rules"
    with pytest.raises(ReminderParseFailed):
        await parse(None, "tushunarsiz gap")
    with pytest.raises(ReminderParseFailed) as ei:
        await parse(None, "   ")
    assert ei.value.reason == "empty"


async def test_llm_with_null_due_prefers_rule_result() -> None:
    llm = FakeLLM(out(due_local=None, confidence=0.3))
    r = await parse(llm, "ertaga dori ichish")  # qoida 0.6 -> LLM -> due yo'q -> qoida qaytadi
    assert r.source == "rules" and r.due_local == datetime(2026, 12, 1, 9, 0)
