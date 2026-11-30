"""08:00 hisobotining 'Muhim xatlar' bo'limi (`SectionProvider`)."""

from __future__ import annotations

from typing import ClassVar

from app.modules.gmail import texts
from app.modules.gmail.service import DigestItem, GmailService
from app.modules.reports.providers import ReportContext, Section

MAX_LINES = 10


def _line(it: DigestItem) -> str:
    who = texts.short_sender(it.sender)
    body = it.summary if it.summary and it.summary != it.subject else ""
    head = f"{who}: {it.subject[:100]}" if it.subject else who
    line = f"{head} - {body[:150]}" if body else head
    return line if it.auth_pass else f"{line} {texts.UNVERIFIED_MARK}"


class ImportantEmailsSection:
    key: ClassVar[str] = "gmail_important"
    kinds: ClassVar[frozenset[str]] = frozenset({"morning"})
    order: ClassVar[int] = 40

    def __init__(self, gmail: GmailService) -> None:
        self._gmail = gmail

    async def build(self, ctx: ReportContext) -> Section | None:
        view = await self._gmail.digest_preview(ctx.user, now=ctx.now)
        lines: list[str] = []
        if view.reauth_required:
            lines.append(texts.REAUTH_LINE)
        lines.extend(_line(i) for i in view.important[:MAX_LINES])
        if view.other:
            lines.append(f"Boshqa xatlar ({view.counts['other']} ta):")
            lines.extend("  " + _line(i) for i in view.other[:3])
        hidden = view.counts["sensitive"]
        footer = f"({hidden} ta bank/xavfsizlik xati ko'rsatilmadi)" if hidden else None
        if not lines and footer is None:
            return None
        return Section("Muhim xatlar:", lines, footer)
