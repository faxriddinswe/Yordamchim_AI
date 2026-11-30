"""Tasniflash: qoidaviy (job-board, muhim jo'natuvchi/kalit so'z) va LLM `email_classify_summarize`.

LLM'ga faqat: sender, subject, snippet (<=500, URL'siz). Sezgir xat bu yerga HECH QACHON kelmaydi
(chaqiruvchi filtr + bu yerda ikkinchi marta tekshiruv). LLM yo'q/byudjet tugagan/xato ->
qoidaviy fallback. Chiqish: sxemadan o'tgan JSON, `summary` URL/kodlardan tozalanadi.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app.llm.client import DisabledLLM, LLMClient
from app.llm.errors import LLMError
from app.llm.schemas.tasks import (
    MAX_EMAIL_BATCH,
    EmailBatchInput,
    EmailBatchOutput,
    EmailItemIn,
)
from app.llm.types import TaskName
from app.modules.gmail.config import GmailSettings, split_list
from app.modules.gmail.filters import SensitiveFilter
from app.modules.gmail.text import clean_summary, matches_list, normalize, parse_sender, strip_urls
from app.modules.gmail.types import EmailMeta

log = logging.getLogger(__name__)

TAG_JOB_ALERT = "job_alert"
TAG_JOB_REPLY = "job_reply"
TAG_JOB_RELATED = "job_related"

_JOB_REPLY_RE = re.compile(
    r"\b(interview\w*|suhbat\w*|taklif\w*|offer\w*|invit\w*|собеседован\w*|приглашен\w*"
    r"|оффер\w*|отказ\w*|rad etil\w*|javob\w*|ariza\w*|заявк\w*|отклик\w*|application\w*)\b"
)

# LLM kategoriyasi -> (DB kategoriya, tag). `job_related` faqat javob/taklif kalit so'zi bo'lsa
# 'important' (hh xabarnomalari kabi ommaviy e'lonlar har safar bildirishnoma bermasin).
_CATEGORY_MAP = {
    "important": ("important", None),
    "finance_notice": ("other", None),
    "job_related": ("other", TAG_JOB_RELATED),
    "newsletter": ("ignore", None),
    "social": ("ignore", None),
    "other": ("other", None),
}


@dataclass(frozen=True, slots=True)
class Classification:
    category: str  # important | other | ignore
    summary: str
    llm_used: bool
    tag: str | None = None
    reason: str | None = None  # filter_reason (mazmunsiz kod)


class RuleClassifier:
    """LLM'siz: job-board, muhim jo'natuvchilar va kalit so'zlar."""

    def __init__(self, settings: GmailSettings) -> None:
        self._important = split_list(settings.important_senders)
        self._keywords = tuple(normalize(k) for k in split_list(settings.important_keywords))
        self._jobs = split_list(settings.job_senders)

    def is_job_sender(self, meta: EmailMeta) -> bool:
        return matches_list(parse_sender(meta.sender)[1], self._jobs)

    def _keyword_hit(self, meta: EmailMeta) -> bool:
        text = normalize(f"{meta.subject} {meta.snippet}")
        return any(k in text for k in self._keywords)

    def job_board(self, meta: EmailMeta) -> Classification | None:
        """hh.uz va h.k.: javob/taklif -> important (job_reply); ommaviy -> other (job_alert)."""
        if not self.is_job_sender(meta):
            return None
        text = normalize(f"{meta.subject} {meta.snippet}")
        bulk = meta.list_unsubscribe or meta.list_id or meta.bulk
        if _JOB_REPLY_RE.search(text) and not (bulk and "vakans" in text):
            return Classification(
                "important", strip_urls(meta.subject)[:200], False, TAG_JOB_REPLY, "job_board"
            )
        return Classification(
            "other", strip_urls(meta.subject)[:200], False, TAG_JOB_ALERT, "job_board"
        )

    def important_sender(self, meta: EmailMeta) -> Classification | None:
        if matches_list(parse_sender(meta.sender)[1], self._important):
            return Classification(
                "important", strip_urls(meta.subject)[:200], False, None, "important_sender"
            )
        return None

    def fallback(self, meta: EmailMeta) -> Classification:
        """LLM o'chiq/byudjet tugagan: kalit so'z -> important, aks holda other."""
        if self._keyword_hit(meta):
            tag = TAG_JOB_REPLY if _JOB_REPLY_RE.search(normalize(meta.subject)) else None
            return Classification(
                "important", strip_urls(meta.subject)[:200], False, tag, "fallback_keyword"
            )
        return Classification("other", strip_urls(meta.subject)[:200], False, None, "fallback")


class EmailClassifier:
    def __init__(
        self,
        llm: LLMClient | None,
        rules: RuleClassifier,
        sensitive: SensitiveFilter,
        *,
        enabled: bool = True,
    ) -> None:
        self._llm = llm
        self._rules = rules
        self._sensitive = sensitive
        self._enabled = enabled and llm is not None and not isinstance(llm, DisabledLLM)

    @property
    def llm_available(self) -> bool:
        return self._enabled

    async def classify(self, user_id: int, metas: list[EmailMeta]) -> list[Classification]:
        """Natija `metas` bilan bir xil tartibda. Hech qachon istisno ko'tarmaydi (LLM xatosi ->
        fallback)."""
        out: list[Classification | None] = [None] * len(metas)
        pending: list[int] = []
        for i, m in enumerate(metas):
            if self._sensitive.check(m).sensitive:  # ikkinchi to'siq (chaqiruvchi xatosi uchun)
                out[i] = Classification("ignore", "", False, None, "sensitive_late")
                log.error("gmail_sensitive_reached_classifier", extra={"event": "gmail.guard"})
            else:
                pending.append(i)
        if not self._enabled:
            for i in pending:
                out[i] = self._rules.fallback(metas[i])
            return [c for c in out if c is not None]
        for start in range(0, len(pending), MAX_EMAIL_BATCH):
            chunk = pending[start : start + MAX_EMAIL_BATCH]
            results = await self._llm_batch(user_id, [metas[i] for i in chunk])
            for i, res in zip(chunk, results, strict=True):
                out[i] = res
        return [c for c in out if c is not None]

    async def _llm_batch(self, user_id: int, metas: list[EmailMeta]) -> list[Classification]:
        if self._llm is None:  # mumkin emas (enabled bayrog'i)
            return [self._rules.fallback(m) for m in metas]
        try:
            payload = EmailBatchInput(
                items=[
                    EmailItemIn(
                        id=str(i),
                        sender=m.sender[:200],
                        subject=strip_urls(m.subject)[:300],
                        snippet=strip_urls(m.snippet)[:500],
                        sensitive=False,
                    )
                    for i, m in enumerate(metas)
                ],
                sensitive=False,
            )
            res = await self._llm.run(
                TaskName.EMAIL_CLASSIFY_SUMMARIZE,
                payload,
                output=EmailBatchOutput,
                user_id=user_id,
                batch_size=len(metas),
            )
        except (LLMError, ValueError) as exc:
            log.warning(
                "gmail_llm_fallback",
                extra={"event": "gmail.llm_fallback", "error_type": type(exc).__name__},
            )
            return [self._rules.fallback(m) for m in metas]
        by_id = {it.id: it for it in res.items}
        out: list[Classification] = []
        for i, m in enumerate(metas):
            item = by_id.get(str(i))
            if item is None:  # service id mosligini tekshiradi; himoya uchun
                out.append(self._rules.fallback(m))
                continue
            cat, tag = _CATEGORY_MAP[item.category]
            if tag == TAG_JOB_RELATED and _JOB_REPLY_RE.search(
                normalize(f"{m.subject} {m.snippet}")
            ):
                cat, tag = "important", TAG_JOB_REPLY
            summary = clean_summary(item.summary) or strip_urls(m.subject)[:200]
            out.append(Classification(cat, summary, True, tag, None))
        return out
