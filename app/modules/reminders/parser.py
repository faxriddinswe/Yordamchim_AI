"""Eslatma matnini parse qilish: avval qoidalar (bepul), faqat kerak bo'lsa LLM — BIR MARTA.

Keyingi hamma narsa (fire'lar, takrorlash, snooze) sof kod. LLM xatosi (o'chiq, byudjet,
noto'g'ri chiqish, provayder) -> qoidaviy natija (past ishonch bo'lsa ham) yoki ReminderParseFailed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.core.errors import ValidationFailed
from app.llm.client import LLMClient
from app.llm.errors import LLMError
from app.llm.schemas.tasks import ReminderInput, ReminderOutput
from app.llm.types import TaskName
from app.modules.reminders.errors import ReminderParseFailed
from app.modules.reminders.recurrence import Recurrence
from app.modules.reminders.rules import parse_rules

log = logging.getLogger(__name__)

CONFIRM_THRESHOLD = 0.8
MAX_INPUT_CHARS = 1000


@dataclass(frozen=True, slots=True)
class ParsedReminder:
    text: str
    due_local: datetime | None  # naive mahalliy; None = vaqt topilmadi
    recurrence: str | None  # RFC 5545 qismi: 'FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,TH'
    confidence: float
    source: Literal["rules", "llm"]

    @property
    def needs_confirmation(self) -> bool:
        return self.due_local is None or self.confidence < CONFIRM_THRESHOLD


def _from_llm(task: str, out: ReminderOutput) -> ParsedReminder:
    """`out.due_local` foydalanuvchi tz'sida talqin qilinadi (LLM `tz` maydoni e'tiborsiz:
    kirishdagi tz nusxasi). Faqat sana aytilgan bo'lsa (soat 09:00 qo'yilgan) tasdiq so'raladi."""
    rrule: str | None = None
    if out.recurrence is not None:
        try:
            rrule = Recurrence.from_llm(
                out.recurrence, out.recurrence_interval, out.recurrence_weekdays
            ).format()
        except ValidationFailed:
            rrule = None
    confidence = out.confidence if out.time_specified else min(out.confidence, 0.6)
    return ParsedReminder(task[:300], out.due_local, rrule, confidence, "llm")


class ReminderParser:
    def __init__(self, llm: LLMClient | None) -> None:
        self._llm = llm

    async def parse(
        self, text: str, *, user_id: int, now_local: datetime, tz_name: str
    ) -> ParsedReminder:
        clean = text.strip()[:MAX_INPUT_CHARS]
        if not clean:
            raise ReminderParseFailed("empty")
        rule = parse_rules(clean, now_local)
        rule_parsed = (
            ParsedReminder(
                rule.text,
                rule.due_local,
                None if rule.recurrence is None else Recurrence.from_llm(rule.recurrence).format(),
                rule.confidence,
                "rules",
            )
            if rule is not None
            else None
        )
        if rule_parsed is not None and rule_parsed.confidence >= CONFIRM_THRESHOLD:
            return rule_parsed  # LLM kerak emas

        if self._llm is not None:
            try:
                out = await self._llm.run(
                    TaskName.REMINDER_PARSE,
                    ReminderInput.from_local(clean, now_local, tz_name),
                    output=ReminderOutput,
                    user_id=user_id,
                )
            except LLMError as exc:
                log.info(
                    "reminder_llm_unavailable",
                    extra={"event": "reminders.llm_fallback", "error_code": exc.code},
                )
            else:
                if out.due_local is not None or rule_parsed is None:
                    task = out.text.strip()
                    if task:
                        return _from_llm(task, out)
        if rule_parsed is not None:
            return rule_parsed
        raise ReminderParseFailed("unparseable")
