"""Umumiy LLM tiplari: tier, task nomlari, provayder so'rov/javobi."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal


class Tier(StrEnum):
    CHEAP = "cheap"
    STRONG = "strong"


class TaskName(StrEnum):
    INTENT_CLASSIFY = "intent_classify"
    REMINDER_PARSE = "reminder_parse"
    FINANCE_PARSE = "finance_parse"
    EMAIL_CLASSIFY_SUMMARIZE = "email_classify_summarize"
    VACANCY_SCORE = "vacancy_score"
    APPLICATION_REPLY_CLASSIFY = "application_reply_classify"
    COVER_LETTER = "cover_letter"
    DAY_SUMMARY = "day_summary"


Effort = Literal["low", "medium"]


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Normallashtirilgan hisob (barcha provayderlar uchun bir xil ma'noda).

    input_tokens: keshlanmagan kiruvchi; cached_input_tokens: keshdan o'qilgan kiruvchi;
    output_tokens: chiqish + thinking/reasoning (provayder shuni hisoblaydi);
    cache_write_tokens: prompt-keshga YOZILGAN kiruvchi (Anthropic `cache_creation_input_tokens`,
    qimmatroq narx; boshqa provayderlarda 0).
    """

    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True, slots=True)
class CompletionRequest:
    """Provayderga so'rov. Asbob/amal maydoni ataylab YO'Q (prompt-injection himoyasi)."""

    model: str
    system: str
    user: str
    json_schema: dict[str, Any]
    max_output_tokens: int
    effort: Effort = "low"


@dataclass(frozen=True, slots=True)
class CompletionResult:
    text: str
    usage: TokenUsage
    truncated: bool = False  # max_tokens'ga yetib to'xtagan
