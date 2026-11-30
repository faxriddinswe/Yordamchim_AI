"""/wipe: 2 bosqichli tasdiq.

1) `/wipe <modul|all>` -> ogohlantirish + [Tasdiqlash] tugmasi (pending `wipe.intent`).
2) Tugma -> yangi bir martalik kod (pending `wipe.code`, 5 daqiqa); foydalanuvchi `WIPE <kod>`
   matnini yozadi. Kod noto'g'ri/eskirgan/ikkinchi marta -> hech narsa o'chmaydi.
O'chirish: `WipeRegistry.wipe` (avval ixtiyoriy `backup` hook'i; u xato bersa o'chirilmaydi),
so'ng `audit_log("wipe")` (faqat modul nomlari).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.i18n import t
from app.bot.keyboards.confirm import ConfirmAction, confirm_keyboard
from app.bot.services.confirmations import ConfirmationService
from app.bot.services.pending import PendingStore
from app.bot.services.reply import Reply
from app.core.clock import Clock
from app.core.context import UserContext
from app.core.db import UnitOfWork
from app.core.errors import ValidationFailed
from app.core.repositories import AuditRepository, ClaimedAction
from app.core.tz import to_local
from app.core.wipe import WipeRegistry

INTENT_KIND = "wipe.intent"
CODE_KIND = "wipe.code"
CODE_TTL = timedelta(minutes=5)
CODE_RE = re.compile(r"WIPE\s+([a-z2-7]{12})")

BackupHook = Callable[[], Awaitable[None]]
LastBackup = Callable[[], datetime | None]
DEFAULT_BACKUP_HOURS = 26


class WipeFlow:
    def __init__(
        self,
        registry: WipeRegistry,
        pending: PendingStore,
        confirmations: ConfirmationService,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        *,
        backup: BackupHook | None = None,
        last_backup: LastBackup | None = None,
        backup_max_age_hours: int = DEFAULT_BACKUP_HOURS,
    ) -> None:
        self._registry = registry
        self._pending = pending
        self._factory = session_factory
        self._clock = clock
        self._backup = backup
        self._last_backup = last_backup
        self._backup_hours = backup_max_age_hours
        confirmations.register(INTENT_KIND, self._on_intent)

    async def start(self, ctx: UserContext, arg: str) -> Reply:
        loc = ctx.locale
        names = self._registry.names
        choice = arg.strip().casefold()
        if not choice:
            return Reply(t("wipe.usage", loc, modules=", ".join(names)))
        modules = names if choice == "all" else [choice]
        if any(m not in names for m in modules):
            return Reply(t("wipe.unknown", loc, modules=", ".join(names)))
        pid = await self._pending.create(ctx.user_id, INTENT_KIND, {"modules": modules})
        return Reply(
            t(
                "wipe.warn",
                loc,
                modules=", ".join(modules),
                hours=self._backup_hours,
                last=self._last_backup_text(ctx),
            ),
            confirm_keyboard(pid, ctx.user_id, locale=loc, with_edit=False),
        )

    def _last_backup_text(self, ctx: UserContext) -> str:
        at = self._last_backup() if self._last_backup is not None else None
        if at is None:
            return t("wipe.last_unknown", ctx.locale)
        return f"{to_local(at, ctx.tz):%Y-%m-%d %H:%M}"

    async def _on_intent(
        self, ctx: UserContext, action: ConfirmAction, claimed: ClaimedAction
    ) -> Reply:
        loc = ctx.locale
        if action is not ConfirmAction.CONFIRM:
            return Reply(t("confirm.cancelled", loc))
        code = await self._pending.create(
            ctx.user_id, CODE_KIND, {"modules": list(claimed.payload["modules"])}, ttl=CODE_TTL
        )
        return Reply(t("wipe.code_ask", loc, code=code))

    @staticmethod
    def match_code(text: str) -> str | None:
        m = CODE_RE.fullmatch(text.strip())
        return m[1] if m else None

    async def confirm_code(self, ctx: UserContext, code: str) -> str:
        loc = ctx.locale
        claimed = await self._pending.claim(ctx.user_id, code)
        if claimed is None or claimed.kind != CODE_KIND:
            return t("wipe.code_invalid", loc)
        modules = [str(m) for m in claimed.payload["modules"]]
        if self._backup is not None:
            try:
                await self._backup()
            except Exception:
                async with UnitOfWork(self._factory) as uow:  # rad etilgan urinish izi (P2-L2)
                    await AuditRepository(uow.session, self._clock).add(
                        ctx.user_id, "wipe.backup_failed", entity=",".join(modules)
                    )
                return t("wipe.backup_failed", loc)
        try:
            report = await self._registry.wipe(ctx.user_id, only=modules)
        except ValidationFailed:
            return t("wipe.unknown", loc, modules=", ".join(self._registry.names))
        if not report.audited:  # registry audit sozlanmagan bo'lsa (odatda sozlangan)
            async with UnitOfWork(self._factory) as uow:
                for name in (*report.deleted, *report.failed):
                    await AuditRepository(uow.session, self._clock).add(
                        ctx.user_id,
                        "wipe",
                        entity=name,
                        entity_id="failed" if name in report.failed else "ok",
                    )
        lines = [t("wipe.done", loc)]
        lines += [t("wipe.line_ok", loc, name=n, count=c) for n, c in report.deleted.items()]
        lines += [t("wipe.line_fail", loc, name=n) for n in report.failed]
        return "\n".join(lines)
