"""Qoidaviy parser (uz/ru/en), chegara qiymatlari, karta maskasi, LLM fallback."""

from __future__ import annotations

import pytest
from app.llm.errors import LLMDisabled
from app.llm.schemas.tasks import FinanceOutput
from app.llm.types import TaskName
from app.modules.finance.parser import FinanceParser
from app.modules.finance.rules import parse_rules, scrub_note
from app.modules.finance.service import FinanceService

from tests.sched_helpers import FakeLLM


@pytest.mark.parametrize(
    ("text", "kind", "minor", "code"),
    [
        ("taksi 25000", "expense", 2_500_000, "transport"),
        ("maosh 5 mln", "income", 500_000_000, "salary"),
        ("obed 45 ming", "expense", 4_500_000, "food"),
        ("taksi 25 000 so'm", "expense", 2_500_000, "transport"),
        ("taksi 25.000", "expense", 2_500_000, "transport"),
        ("kurs 1 200 000", "expense", 120_000_000, "edu"),
        ("кофе 15к", "expense", 1_500_000, "food"),
        ("зарплата 3.5 млн", "income", 350_000_000, "salary"),
        ("такси 12 тыс", "expense", 1_200_000, "transport"),
        ("salary 4 mln", "income", 400_000_000, "salary"),
        ("lunch 2,5k", "expense", 250_000, "food"),
        ("uber 1.5k", "expense", 150_000, "transport"),
        ("3 ta non 12000", "expense", 1_200_000, "food"),
        ("oylik 7500000", "income", 750_000_000, "salary"),
        ("stipendiya 1 mln", "income", 100_000_000, "salary"),
    ],
)
def test_rules_confident(text: str, kind: str, minor: int, code: str) -> None:
    r = parse_rules(text)
    assert (r.kind, r.amount_minor, r.category_code) == (kind, minor, code)
    assert r.currency == "UZS"
    assert r.confidence >= 0.8


def test_bare_amount_is_low_confidence() -> None:
    r = parse_rules("5k")
    assert r.amount_minor == 500_000
    assert r.confidence < 0.8  # kategoriya yo'q: tasdiq/LLM


@pytest.mark.parametrize(
    ("text", "cur", "minor"),
    [
        ("paid $12.50 for lunch", "USD", 1250),
        ("kofe 5 usd", "USD", 500),
        ("такси 10 евро", "EUR", 1000),
    ],
)
def test_currency(text: str, cur: str, minor: int) -> None:
    r = parse_rules(text)
    assert (r.currency, r.amount_minor) == (cur, minor)


def test_no_amount_and_boundaries() -> None:
    assert parse_rules("salom").amount_minor == 0
    assert parse_rules("").amount_minor == 0
    assert parse_rules("taksi 0").amount_minor == 0
    # eng katta ruxsat etilgan / undan katta
    assert parse_rules("taksi 100000000000").amount_minor == 100_000_000_000 * 100
    assert parse_rules("taksi 100000000001").amount_minor == 0
    assert parse_rules("maosh 1 mlrd").amount_minor == 1_000_000_000 * 100
    assert parse_rules("maosh 100 mlrd").amount_minor == 100_000_000_000 * 100
    assert parse_rules("maosh 101 mlrd").amount_minor == 0


def test_multiple_amounts_need_confirmation() -> None:
    r = parse_rules("taksi 25000 obed 30000")
    assert r.confidence < 0.8


def test_ambiguous_decimal_with_multiplier() -> None:
    r = parse_rules("1.500 mln")
    assert r.amount_minor == 150_000_000
    assert r.confidence < 0.8


def test_dates_and_times_ignored() -> None:
    r = parse_rules("bugun 14:30 da kino 50000")
    assert r.amount_minor == 5_000_000 and r.category_code == "fun"
    assert parse_rules("12.11.2026 taksi 30000").amount_minor == 3_000_000


def test_yesterday_offset() -> None:
    assert parse_rules("kecha taksi 30k").day_offset == -1
    assert parse_rules("вчера кофе 10к").day_offset == -1
    assert parse_rules("yesterday lunch 5k").day_offset == -1
    assert parse_rules("taksi 30k").day_offset == 0


def test_card_number_never_becomes_amount_or_note() -> None:
    r = parse_rules("4111 1111 1111 1111 taksi 25000")
    assert r.amount_minor == 2_500_000
    assert "4111" not in (r.note or "")
    only = parse_rules("karta 4111111111111111")
    assert only.amount_minor == 0
    assert "4111" not in (only.note or "")
    assert scrub_note("karta 4111 1111 1111 1111 uchun") == "karta [karta] uchun"
    assert scrub_note("cvv 123") != "cvv 123"
    assert scrub_note("   ") is None and scrub_note(None) is None


def test_income_words_ru_en() -> None:
    assert parse_rules("получил аванс 2 млн").kind == "income"
    assert parse_rules("refund 50k").kind == "income"
    assert parse_rules("tushum 100000").kind == "income"


# ---------------------------------------------------------------- LLM qatlami


def _out(**kw: object) -> FinanceOutput:
    base: dict[str, object] = {
        "kind": "expense", "amount": "5", "multiplier": "thousand", "currency": "UZS",
        "category": "transport", "note": "yo'l", "confidence": 0.9,
    }  # fmt: skip
    base.update(kw)
    return FinanceOutput.model_validate(base)


async def test_confident_rules_skip_llm() -> None:
    llm = FakeLLM(_out())
    p = await FinanceParser(llm).parse("taksi 25000", user_id=1)
    assert p.source == "rules" and not p.needs_confirmation
    assert llm.calls == []


async def test_low_confidence_calls_llm_once_and_uses_total_minor() -> None:
    llm = FakeLLM(_out(amount="5", multiplier="thousand"))
    p = await FinanceParser(llm).parse("5k", user_id=1)
    assert len(llm.calls) == 1 and llm.calls[0][0] is TaskName.FINANCE_PARSE
    assert p.source == "llm"
    assert p.amount_minor == 500_000  # 5 * 1000 * 100 (xom amount minor deb olinmaydi)
    assert p.category_code == "transport"
    assert not p.needs_confirmation


async def test_llm_low_confidence_or_zero_needs_confirmation() -> None:
    p = await FinanceParser(FakeLLM(_out(confidence=0.5))).parse("5k", user_id=1)
    assert p.needs_confirmation
    p0 = await FinanceParser(FakeLLM(_out(amount="0", confidence=0.0))).parse("5k", user_id=1)
    assert p0.needs_confirmation
    assert p0.amount_minor == 500_000  # LLM summa topmadi: qoidaviy summa saqlanadi (tasdiq bilan)


async def test_llm_disagreeing_amount_is_capped() -> None:
    p = await FinanceParser(FakeLLM(_out(amount="9", multiplier="thousand"))).parse("5k", user_id=1)
    assert p.amount_minor == 900_000
    assert p.confidence <= 0.6 and p.needs_confirmation


async def test_llm_unavailable_falls_back_to_rules() -> None:
    p = await FinanceParser(FakeLLM(error=LLMDisabled("off"))).parse("5k", user_id=1)
    assert p.source == "rules" and p.needs_confirmation and p.amount_minor == 500_000
    p2 = await FinanceParser(None).parse("5k", user_id=1)
    assert p2.source == "rules" and p2.needs_confirmation


async def test_no_digits_never_calls_llm() -> None:
    llm = FakeLLM(_out())
    p = await FinanceParser(llm).parse("salom", user_id=1)
    assert llm.calls == [] and p.needs_confirmation


async def test_llm_huge_amount_rejected() -> None:
    p = await FinanceParser(FakeLLM(_out(amount="999999999999", multiplier="billion"))).parse(
        "5k", user_id=1
    )
    assert p.needs_confirmation and p.amount_minor == 500_000


async def test_llm_sends_masked_text_only() -> None:
    llm = FakeLLM(_out())
    await FinanceParser(llm).parse("4111 1111 1111 1111 5k", user_id=1)
    sent = llm.calls[0][1].text
    assert "4111" not in sent


def test_service_class_importable() -> None:
    assert FinanceService is not None
