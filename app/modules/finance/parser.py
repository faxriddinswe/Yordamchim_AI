"""Moliya matnini parse qilish: avval qoidalar (bepul), ishonch past bo'lsa LLM BIR marta.

- LLM o'chiq / xato / byudjet / noto'g'ri chiqish -> qoidaviy natija (tasdiq bilan).
- LLM chiqishi: summa FAQAT `FinanceOutput.total_minor()` (amount xom raqam + multiplier) orqali;
  `confidence < 0.8` yoki summa 0 -> `needs_confirmation`.
- Qoida va LLM summasi farq qilsa -> ishonch 0.6 ga tushadi (foydalanuvchi tasdiqlaydi).
- LLM'ga faqat karta/OTP maskalangan, kesilgan matn ketadi (LLMService ham qayta maskalaydi).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Literal

from app.llm.client import LLMClient
from app.llm.errors import LLMError
from app.llm.sanitize import mask_text
from app.llm.schemas.tasks import FinanceInput, FinanceOutput
from app.llm.types import TaskName
from app.modules.finance.money import MAX_MINOR
from app.modules.finance.rules import (
    NOTE_MAX,
    RuleResult,
    category_code_for_word,
    parse_rules,
    prepare,
)

log = logging.getLogger(__name__)

CONFIRM_THRESHOLD = 0.8  # ARCHITECTURE S7
MAX_INPUT_CHARS = 500
Source = Literal["rules", "llm"]


@dataclass(frozen=True, slots=True)
class ParsedEntry:
    """Parse natijasi (DBga yozilmagan). `category_code` standart kod, `category_id` servisniki."""

    kind: str
    amount_minor: int  # 0 = topilmadi
    currency: str
    category_code: str | None
    note: str | None
    confidence: float
    source: Source
    day_offset: int = 0
    category_id: int | None = None
    category_name: str | None = None

    @property
    def needs_confirmation(self) -> bool:
        return self.amount_minor <= 0 or self.confidence < CONFIRM_THRESHOLD

    def to_payload(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "amount_minor": self.amount_minor,
            "currency": self.currency,
            "category_code": self.category_code,
            "note": self.note,
            "confidence": self.confidence,
            "source": self.source,
            "day_offset": self.day_offset,
            "category_id": self.category_id,
            "category_name": self.category_name,
        }

    @classmethod
    def from_payload(cls, p: dict[str, Any]) -> ParsedEntry:
        return cls(
            kind=str(p["kind"]),
            amount_minor=int(p["amount_minor"]),
            currency=str(p["currency"]),
            category_code=p.get("category_code"),
            note=p.get("note"),
            confidence=float(p["confidence"]),
            source="llm" if p.get("source") == "llm" else "rules",
            day_offset=int(p.get("day_offset", 0)),
            category_id=p.get("category_id"),
            category_name=p.get("category_name"),
        )


def _from_rules(r: RuleResult) -> ParsedEntry:
    return ParsedEntry(
        r.kind, r.amount_minor, r.currency, r.category_code, r.note, r.confidence, "rules",
        r.day_offset,
    )  # fmt: skip


def _from_llm(out: FinanceOutput, rule: RuleResult) -> ParsedEntry:
    minor = out.total_minor()
    conf = out.confidence
    if minor > MAX_MINOR:
        minor, conf = 0, 0.0
    if rule.amount_minor > 0 and minor > 0 and rule.amount_minor != minor:
        conf = min(conf, 0.6)
    code = category_code_for_word(out.category) if out.category else None
    note = mask_text(out.note)[:NOTE_MAX] if out.note else rule.note
    return ParsedEntry(out.kind, minor, out.currency, code, note, conf, "llm", rule.day_offset)


class FinanceParser:
    def __init__(self, llm: LLMClient | None) -> None:
        self._llm = llm

    async def parse(self, text: str, *, user_id: int) -> ParsedEntry:
        rule = parse_rules(text[:2000])
        rule_parsed = _from_rules(rule)
        if not rule_parsed.needs_confirmation:
            return rule_parsed  # LLM kerak emas
        if self._llm is None or not _worth_llm(text):
            return rule_parsed
        safe, _ = prepare(text)
        try:
            out = await self._llm.run(
                TaskName.FINANCE_PARSE,
                FinanceInput(text=safe[:MAX_INPUT_CHARS]),
                output=FinanceOutput,
                user_id=user_id,
            )
        except LLMError as exc:
            log.info(
                "finance_llm_unavailable",
                extra={"event": "finance.llm_fallback", "error_code": exc.code},
            )
            return rule_parsed
        parsed = _from_llm(out, rule)
        if parsed.amount_minor <= 0 and rule_parsed.amount_minor > 0:
            return rule_parsed
        return parsed


def _worth_llm(text: str) -> bool:
    """Matnda umuman raqam bo'lmasa ("salom") LLM'ga pul sarflamaymiz."""
    return any(ch.isdigit() for ch in text)
