"""Hisobot bo'limlari: modulli `SectionProvider` interfeysi.

Keyingi fazalar (moliya, gmail, jobs, monitoring) o'z provayderini yozib `ReportBuilder.register`
bilan ulaydi; reports modulining o'zi o'zgarmaydi. Provayder mustaqil: xato/timeout bo'lsa
faqat o'sha bo'lim tushadi (hisobot baribir yuboriladi).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import ClassVar, Literal, Protocol

from app.core.context import UserContext
from app.core.tz import to_local
from app.modules.reports.texts import fmt_header

log = logging.getLogger(__name__)

ReportKind = Literal["morning", "evening"]
PROVIDER_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True, slots=True)
class ReportContext:
    user: UserContext
    kind: ReportKind
    now: datetime  # UTC
    local_date: date

    @classmethod
    def build(cls, user: UserContext, kind: ReportKind, now: datetime) -> ReportContext:
        return cls(user, kind, now, to_local(now, user.tz).date())


@dataclass(frozen=True, slots=True)
class Section:
    title: str
    lines: Sequence[str] = field(default_factory=tuple)
    footer: str | None = None  # masalan attribution


class SectionProvider(Protocol):
    key: ClassVar[str]  # barqaror identifikator (log uchun)
    kinds: ClassVar[frozenset[str]]  # qaysi hisobotlarda: {"morning"}, {"evening"} yoki ikkalasi
    order: ClassVar[int]  # kichigi tepada

    async def build(self, ctx: ReportContext) -> Section | None:
        """None yoki bo'sh bo'lim = ko'rsatilmaydi."""
        ...


class ReportBuilder:
    def __init__(self) -> None:
        self._providers: list[SectionProvider] = []

    def register(self, provider: SectionProvider) -> None:
        if any(p.key == provider.key for p in self._providers):
            raise ValueError(f"provayder allaqachon ulangan: {provider.key}")
        self._providers.append(provider)

    @property
    def keys(self) -> list[str]:
        return [p.key for p in self._providers]

    async def _safe(self, p: SectionProvider, ctx: ReportContext) -> Section | None:
        try:
            return await asyncio.wait_for(p.build(ctx), timeout=PROVIDER_TIMEOUT_SECONDS)
        except Exception as exc:
            log.warning(
                "report_section_failed",
                extra={
                    "event": "reports.section_fail",
                    "section": p.key,
                    "error_type": type(exc).__name__,
                },
            )
            return None

    async def build(self, ctx: ReportContext) -> str:
        chosen = sorted((p for p in self._providers if ctx.kind in p.kinds), key=lambda p: p.order)
        results = await asyncio.gather(*(self._safe(p, ctx) for p in chosen))
        blocks: list[str] = [fmt_header(ctx.kind, ctx.local_date)]
        shown = 0
        for sec in results:
            if sec is None or not (sec.lines or sec.footer):
                continue
            shown += 1
            parts = [sec.title, *(f"- {ln}" for ln in sec.lines)]
            if sec.footer:
                parts.append(sec.footer)
            blocks.append("\n".join(parts))
        if shown == 0:
            blocks.append("Hozircha ko'rsatadigan ma'lumot yo'q.")
        return "\n\n".join(blocks)
