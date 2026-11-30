"""Har task uchun kirish (payload) va chiqish sxemalari.

Kirish matnlarini chaqiruvchi KESADI (email: sender + subject + ~500 belgi snippet).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from app.llm.schemas.common import Confidence, LLMModel

# --- intent_classify ---

Intent = Literal[
    "reminder",
    "note_save",
    "note_search",
    "finance_expense",
    "finance_income",
    "finance_report",
    "email",
    "jobs",
    "monitoring",
    "report",
    "chitchat",
    "unknown",
]


class IntentInput(BaseModel):
    text: Annotated[str, Field(max_length=1000)]


class IntentOutput(LLMModel):
    intent: Intent
    confidence: Confidence


# --- reminder_parse ---


class ReminderInput(BaseModel):
    text: Annotated[str, Field(max_length=1000)]
    now_local: str  # "YYYY-MM-DDTHH:MM" foydalanuvchi mahalliy vaqti
    tz: str = "Asia/Tashkent"


class ReminderOutput(LLMModel):
    text: Annotated[str, Field(max_length=300)]
    due_local: datetime | None  # NAIVE mahalliy vaqt; tz qo'llash chaqiruvchida
    recurrence: Literal["daily", "weekly", "monthly", "yearly"] | None
    confidence: Confidence

    @field_validator("due_local")
    @classmethod
    def _naive(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is not None:
            raise ValueError("due_local naive (mahalliy) bo'lishi kerak")
        return v


# --- finance_parse ---


class FinanceInput(BaseModel):
    text: Annotated[str, Field(max_length=500)]


class FinanceOutput(LLMModel):
    kind: Literal["expense", "income"]
    # Butun yoki 2 xonali kasr, probelsiz ("25000", "12.50"); minor unit'ga o'tkazish finance'da
    amount: Annotated[str, Field(pattern=r"^\d{1,15}(\.\d{1,2})?$")]
    currency: Literal["UZS", "USD", "EUR", "RUB"]
    category: Annotated[str, Field(max_length=40)] | None
    note: Annotated[str, Field(max_length=120)] | None
    confidence: Confidence


# --- email_classify_summarize (batch) ---

EmailCategory = Literal[
    "important", "finance_notice", "job_related", "newsletter", "social", "other"
]


class EmailItemIn(BaseModel):
    id: str
    sender: Annotated[str, Field(max_length=200)]
    subject: Annotated[str, Field(max_length=300)]
    snippet: Annotated[str, Field(max_length=500)]


MAX_EMAIL_BATCH = 10  # router.max_output_tokens yuqori chegarasi (security L-4)


class EmailBatchInput(BaseModel):
    items: Annotated[list[EmailItemIn], Field(min_length=1, max_length=MAX_EMAIL_BATCH)]


class EmailItemOut(LLMModel):
    id: str
    category: EmailCategory
    summary: Annotated[str, Field(max_length=200)]


class EmailBatchOutput(LLMModel):
    items: list[EmailItemOut]


# --- vacancy_score (batch) ---


class VacancyIn(BaseModel):
    id: str
    title: Annotated[str, Field(max_length=200)]
    company: Annotated[str, Field(max_length=200)]
    description: Annotated[str, Field(max_length=1500)]


MAX_VACANCY_BATCH = 5


class VacancyBatchInput(BaseModel):
    resume_summary: Annotated[str, Field(max_length=2000)]
    vacancies: Annotated[list[VacancyIn], Field(min_length=1, max_length=MAX_VACANCY_BATCH)]


class VacancyScoreOut(LLMModel):
    id: str
    score: Annotated[int, Field(ge=0, le=100)]
    reason: Annotated[str, Field(max_length=200)]


class VacancyBatchOutput(LLMModel):
    items: list[VacancyScoreOut]


# --- application_reply_classify ---


class ReplyInput(BaseModel):
    sender: Annotated[str, Field(max_length=200)]
    subject: Annotated[str, Field(max_length=300)]
    snippet: Annotated[str, Field(max_length=500)]


class ReplyOutput(LLMModel):
    event: Literal["invitation", "rejection", "request_info", "offer", "auto_reply", "other"]
    confidence: Confidence


# --- cover_letter ---


class CoverLetterInput(BaseModel):
    resume_summary: Annotated[str, Field(max_length=2000)]
    vacancy_title: Annotated[str, Field(max_length=200)]
    company: Annotated[str, Field(max_length=200)]
    vacancy_description: Annotated[str, Field(max_length=2500)]
    language: Literal["uz", "ru", "en"] = "ru"


class CoverLetterOutput(LLMModel):
    letter: Annotated[str, Field(min_length=50, max_length=2500)]


# --- day_summary ---


class DaySummaryInput(BaseModel):
    facts: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=30)]
    language: Literal["uz", "ru", "en"] = "uz"


class DaySummaryOutput(LLMModel):
    summary: Annotated[str, Field(max_length=600)]
