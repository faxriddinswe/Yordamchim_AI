"""Task registri: task -> tier, max tokenlar, kritiklik, prompt versiyasi, chiqish sxemasi."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from app.llm.schemas import tasks as s
from app.llm.types import TaskName, Tier

PROMPTS_DIR = Path(__file__).parent / "prompts"


@dataclass(frozen=True, slots=True)
class TaskSpec:
    name: TaskName
    tier: Tier
    max_output_tokens: int  # per_item=True bo'lsa: bitta element uchun
    output_model: type[BaseModel]
    critical: bool  # True: oylik byudjet tugagach ham LLM_HARD_CAP_USD gacha ishlaydi
    prompt_version: str = "v1"
    per_item: bool = False  # batch: max tokens = max_output_tokens * batch_size
    cacheable: bool = True
    # batch: kirish payload'idagi element ro'yxati maydoni; chiqishdagi `items[].id` ular bilan
    # AYNAN mos kelishi service darajasida majburiy tekshiriladi.
    input_items_field: str | None = None
    # batch yuqori chegarasi (kirish sxemasi max_length bilan bir xil); router clamp qiladi
    max_batch: int = 1

    @property
    def prompt_path(self) -> Path:
        return PROMPTS_DIR / f"{self.name.value}.{self.prompt_version}.md"

    def load_prompt(self) -> str:
        return self.prompt_path.read_text(encoding="utf-8").strip()


_SPECS = (
    TaskSpec(TaskName.INTENT_CLASSIFY, Tier.CHEAP, 100, s.IntentOutput, critical=True),
    TaskSpec(
        TaskName.REMINDER_PARSE,
        Tier.CHEAP,
        200,
        s.ReminderOutput,
        critical=True,
        prompt_version="v2",
    ),
    TaskSpec(
        TaskName.FINANCE_PARSE,
        Tier.CHEAP,
        200,
        s.FinanceOutput,
        critical=True,
        prompt_version="v2",
    ),
    TaskSpec(
        TaskName.EMAIL_CLASSIFY_SUMMARIZE,
        Tier.CHEAP,
        80,
        s.EmailBatchOutput,
        critical=False,
        per_item=True,
        input_items_field="items",
        max_batch=s.MAX_EMAIL_BATCH,
        prompt_version="v2",
    ),
    TaskSpec(
        TaskName.VACANCY_SCORE,
        Tier.CHEAP,
        50,  # ADR: 250 / 5 ta
        s.VacancyBatchOutput,
        critical=False,
        per_item=True,
        input_items_field="vacancies",
        max_batch=s.MAX_VACANCY_BATCH,
    ),
    # ADR'da kritik/nomuhim ro'yxatida yo'q: qoidaviy fallback bor, shuning uchun nomuhim
    TaskSpec(TaskName.APPLICATION_REPLY_CLASSIFY, Tier.CHEAP, 100, s.ReplyOutput, critical=False),
    TaskSpec(
        TaskName.COVER_LETTER,
        Tier.STRONG,
        600,
        s.CoverLetterOutput,
        critical=False,
        cacheable=False,
    ),
    TaskSpec(
        TaskName.DAY_SUMMARY, Tier.CHEAP, 300, s.DaySummaryOutput, critical=False, cacheable=False
    ),
)

TASKS: dict[TaskName, TaskSpec] = {spec.name: spec for spec in _SPECS}
