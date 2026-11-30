"""/gmail oqimi: servis chaqiruvi + formatlash. `gmail` None bo'lsa (GMAIL_ENABLED=false) har
buyruq aniq "sozlanmagan" javobini beradi.

Xavfsizlik: `/gmail code <manzil>` xabari handlerda DARHOL o'chiriladi (bu yerga faqat manzil
keladi); manzil/kod logga yozilmaydi, xato matniga qo'shilmaydi (faqat `e.code`).
"""

from __future__ import annotations

from email.utils import parseaddr

from app.bot.i18n import t
from app.bot.keyboards.confirm import ConfirmAction, confirm_keyboard
from app.bot.services.confirmations import ConfirmationService
from app.bot.services.pending import PendingStore
from app.bot.services.reply import Reply
from app.core.context import UserContext
from app.core.repositories import ClaimedAction
from app.modules.gmail.api import (
    DigestItem,
    GmailError,
    GmailService,
    OAuthFlowError,
    ScopeNotAllowed,
)
from app.modules.gmail.texts import UNVERIFIED_MARK

DISCONNECT_KIND = "gmail.disconnect"
DIGEST_LINES = 10


def _sender_name(raw: str) -> str:
    """Faqat ko'rsatiladigan ism (manzil emas: display-name spoofing xavfini kamaytiradi)."""
    name, addr = parseaddr(raw)
    return (name or addr.split("@")[0] or "?")[:60]


def _item_line(it: DigestItem) -> str:
    head = f"{_sender_name(it.sender)}: {it.subject[:100]}"
    line = (
        f"- {head} ({it.summary[:150]})" if it.summary and it.summary != it.subject else f"- {head}"
    )
    return line if it.auth_pass else f"{line} {UNVERIFIED_MARK}"


class GmailFlow:
    def __init__(
        self,
        gmail: GmailService | None,
        pending: PendingStore,
        confirmations: ConfirmationService,
    ) -> None:
        self._gmail = gmail
        self._pending = pending
        confirmations.register(DISCONNECT_KIND, self._on_disconnect)

    @property
    def configured(self) -> bool:
        return self._gmail is not None

    def _off(self, ctx: UserContext) -> str:
        return t("gmail.not_configured", ctx.locale)

    async def connect(self, ctx: UserContext) -> str:
        if self._gmail is None:
            return self._off(ctx)
        return (await self._gmail.begin_connect(ctx)).instructions

    async def finish(self, ctx: UserContext, pasted: str) -> str:
        if self._gmail is None:
            return self._off(ctx)
        try:
            await self._gmail.finish_connect(ctx, pasted)
        except (OAuthFlowError, ScopeNotAllowed) as exc:
            return t("gmail.oauth_failed", ctx.locale, code=exc.code)
        except GmailError as exc:
            return t("gmail.oauth_failed", ctx.locale, code=exc.code)
        return t("gmail.connected", ctx.locale)

    async def status(self, ctx: UserContext) -> str:
        if self._gmail is None:
            return self._off(ctx)
        return (await self._gmail.status(ctx)).text

    async def digest(self, ctx: UserContext) -> str:
        if self._gmail is None:
            return self._off(ctx)
        loc = ctx.locale
        view = await self._gmail.digest_preview(ctx)
        lines = [t("gmail.digest_title", loc)]
        if view.reauth_required:
            lines.append(t("gmail.digest_reauth", loc))
        if view.important:
            lines.append(t("gmail.digest_important", loc))
            lines += [_item_line(i) for i in view.important[:DIGEST_LINES]]
        if view.other:
            lines.append(t("gmail.digest_other", loc))
            lines += [_item_line(i) for i in view.other[:3]]
        if not view.important and not view.other:
            lines.append(t("gmail.digest_empty", loc))
        hidden = view.counts.get("sensitive", 0)
        if hidden:
            lines.append(t("gmail.digest_hidden", loc, count=hidden))
        return "\n".join(lines)

    async def sync(self, ctx: UserContext) -> str:
        if self._gmail is None:
            return self._off(ctx)
        res = await self._gmail.sync_now(ctx)
        if res is None:
            return t("gmail.sync_none", ctx.locale)
        return t(
            "gmail.sync_done", ctx.locale, new=res.new, important=res.important,
            sensitive=res.sensitive,
        )  # fmt: skip

    async def ask_disconnect(self, ctx: UserContext) -> Reply:
        if self._gmail is None:
            return Reply(self._off(ctx))
        pid = await self._pending.create(ctx.user_id, DISCONNECT_KIND, {})
        return Reply(
            t("gmail.disconnect_ask", ctx.locale),
            confirm_keyboard(pid, ctx.user_id, locale=ctx.locale, with_edit=False),
        )

    async def _on_disconnect(
        self, ctx: UserContext, action: ConfirmAction, claimed: ClaimedAction
    ) -> Reply:
        loc = ctx.locale
        if action is not ConfirmAction.CONFIRM:
            return Reply(t("confirm.cancelled", loc))
        if self._gmail is None:
            return Reply(self._off(ctx))
        ok = await self._gmail.disconnect(ctx)
        return Reply(t("gmail.disconnected" if ok else "gmail.not_connected", loc))
