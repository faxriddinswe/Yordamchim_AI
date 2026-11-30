"""Har task uchun kirish (payload) va chiqish sxemalari.

Kirish matnlarini chaqiruvchi KESADI (email: sender + subject + ~500 belgi snippet).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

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


# --- reminder_parse (v2) ---

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Recurrence = Literal["daily", "weekly", "monthly", "yearly"]


class ReminderInput(BaseModel):
    text: Annotated[str, Field(max_length=1000)]
    now_local: str  # "YYYY-MM-DDTHH:MM" foydalanuvchi mahalliy vaqti
    weekday: str = ""  # now_local ning hafta kuni ("Monday"): LLM hisoblamasin, kod beradi
    tz: str = "Asia/Tashkent"

    @classmethod
    def from_local(cls, text: str, now: datetime, tz: str = "Asia/Tashkent") -> ReminderInput:
        """`now` mahalliy (naive yoki aware) vaqt; hafta kuni kod tomonidan hisoblanadi."""
        return cls(
            text=text,
            now_local=now.strftime("%Y-%m-%dT%H:%M"),
            weekday=now.strftime("%A"),
            tz=tz,
        )


class ReminderOutput(LLMModel):
    """v2. Qayta ishlash (chaqiruvchi, sof kod):

    - `due_local` NAIVE mahalliy vaqt, `tz` IANA nomi: `due_local.replace(tzinfo=ZoneInfo(tz))`
      -> UTC. `due_local is None` -> vaqt yo'q: foydalanuvchidan so'rang.
    - `time_specified=False`: faqat sana aytilgan; `due_local` soati 09:00 qo'yilgan, kod
      xohlasa foydalanuvchidan soatni so'raydi.
    - `recurrence` + `recurrence_interval` (har N-chi) + `recurrence_weekdays` (faqat weekly).
      `due_local` takrorlanishning BIRINCHI hodisasi.
    - `confidence` < 0.8 bo'lsa tasdiq so'rang.
    """

    text: Annotated[str, Field(max_length=300)]
    due_local: datetime | None  # NAIVE mahalliy vaqt
    time_specified: bool
    tz: Annotated[str, Field(max_length=40)]
    recurrence: Recurrence | None
    recurrence_interval: Annotated[int, Field(ge=1, le=365)]
    recurrence_weekdays: Annotated[list[Weekday], Field(max_length=7)]
    confidence: Confidence

    @field_validator("due_local")
    @classmethod
    def _naive(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is not None:
            raise ValueError("due_local naive (mahalliy) bo'lishi kerak")
        return v

    @field_validator("tz")
    @classmethod
    def _known_tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise ValueError("noma'lum IANA timezone") from exc
        return v

    def due_utc(self) -> datetime | None:
        """`due_local` + `tz` -> aware UTC (sof kod; LLM konvertatsiya qilmaydi)."""
        if self.due_local is None:
            return None
        return self.due_local.replace(tzinfo=ZoneInfo(self.tz)).astimezone(UTC)

    @model_validator(mode="after")
    def _consistent(self) -> ReminderOutput:
        if self.recurrence is None and (self.recurrence_interval != 1 or self.recurrence_weekdays):
            raise ValueError("recurrence yo'q: interval=1 va weekdays bo'sh bo'lishi kerak")
        if self.recurrence is not None and self.due_local is None:
            raise ValueError("recurrence uchun due_local kerak")
        if self.recurrence_weekdays and self.recurrence != "weekly":
            raise ValueError("weekdays faqat weekly uchun")
        return self


# --- finance_parse (v2) ---

Multiplier = Literal["none", "thousand", "million", "billion"]
MULTIPLIER_FACTOR: dict[str, int] = {
    "none": 1,
    "thousand": 1_000,
    "million": 1_000_000,
    "billion": 1_000_000_000,
}


class FinanceInput(BaseModel):
    text: Annotated[str, Field(max_length=500)]


class FinanceOutput(LLMModel):
    """v2. LLM faqat XOM raqam va birlikni ajratadi; arifmetika/konvertatsiya KOD'da:

    `value = Decimal(amount) * MULTIPLIER_FACTOR[multiplier]` (qarang `total()`), so'ng valyuta
    minor-birligiga (UZS tiyin = x100 va h.k.). `amount == "0"` -> summa topilmadi (confidence ~0).
    """

    kind: Literal["expense", "income"]
    amount: Annotated[str, Field(pattern=r"^\d{1,12}(\.\d{1,6})?$")]  # xom, ko'paytirgichsiz
    multiplier: Multiplier
    currency: Literal["UZS", "USD", "EUR", "RUB"]
    category: Annotated[str, Field(max_length=40)] | None
    note: Annotated[str, Field(max_length=120)] | None
    confidence: Confidence

    def total(self) -> Decimal:
        """Xom raqam x ko'paytirgich (asosiy birlikda, minor emas)."""
        return Decimal(self.amount) * MULTIPLIER_FACTOR[self.multiplier]

    def total_minor(self) -> int:
        """Minor birlik (tiyin/sent/kopeyka; hozirgi 4 valyuta uchun x100), yarim yuqoriga."""
        return int((self.total() * 100).to_integral_value(rounding=ROUND_HALF_UP))


# --- email_classify_summarize (batch) ---

EmailCategory = Literal[
    "important", "finance_notice", "job_related", "newsletter", "social", "other"
]


class EmailItemIn(BaseModel):
    """`sensitive` MAJBURIY (default yo'q; security N-5): chaqiruvchi lokal filtr natijasini
    aniq beradi. `True` bo'lsa element YARATILMAYDI (ValidationError, fail-closed): sezgir xat
    LLM kirishiga sxema darajasida kira olmaydi. Maydon provayderga/kesh kalitiga ketmaydi
    (`exclude=True`)."""

    id: str
    sender: Annotated[str, Field(max_length=200)]
    subject: Annotated[str, Field(max_length=300)]
    snippet: Annotated[str, Field(max_length=500)]
    sensitive: Annotated[bool, Field(exclude=True)]

    @field_validator("sensitive")
    @classmethod
    def _never_sensitive(cls, v: bool) -> bool:
        if v:
            raise ValueError("sezgir xat LLM'ga yuborilmaydi")
        return v


MAX_EMAIL_BATCH = 10  # router.max_output_tokens yuqori chegarasi (security L-4)


class EmailBatchInput(BaseModel):
    """`sensitive` MAJBURIY batch bayrog'i (`LLMService.run` uni fail-closed tekshiradi);
    elementlardan birortasi sensitive bo'lsa ham `True` bo'lishi shart."""

    items: Annotated[list[EmailItemIn], Field(min_length=1, max_length=MAX_EMAIL_BATCH)]
    sensitive: Annotated[bool, Field(exclude=True)]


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
