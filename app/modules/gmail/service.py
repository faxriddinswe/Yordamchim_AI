"""GmailService: ulash holati, OAuth oqimi, sinx, bildirishnoma, digest ma'lumoti.

Bot (`/gmail` buyrug'i, bot-ux keyin yozadi) faqat shu servisni chaqiradi:
  status(ctx) / begin_connect(ctx) / finish_connect(ctx, pasted) / disconnect(ctx)
  / digest_preview(ctx) / sync_now(ctx).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.alerts import OwnerNotifier
from app.core.clock import Clock
from app.core.context import UserContext
from app.llm.client import LLMClient
from app.modules.gmail import texts
from app.modules.gmail.accounts import (
    AccountRepository,
    TokenManager,
    initial_blob,
    mask_email,
)
from app.modules.gmail.classify import EmailClassifier, RuleClassifier
from app.modules.gmail.client import ClientFactory, HttpGmailClient
from app.modules.gmail.config import GmailSettings
from app.modules.gmail.crypto import TokenCipher
from app.modules.gmail.errors import (
    GmailError,
    NotConnected,
    OAuthFlowError,
    ReauthRequired,
)
from app.modules.gmail.filters import PreFilter, SensitiveFilter
from app.modules.gmail.http import Transport
from app.modules.gmail.models import EmailItem
from app.modules.gmail.oauth import (
    OAuthClient,
    build_auth_url,
    extract_code,
    make_pkce,
)
from app.modules.gmail.repository import EmailRepository, NewEmailItem
from app.modules.gmail.sync import SyncEngine, SyncResult
from app.modules.gmail.types import EmailEvent
from app.scheduler.notifier import TextSender

log = logging.getLogger(__name__)

REDIRECT_URI = "http://127.0.0.1:8765"  # Telegram oqimi: sahifa ochilmaydi, manzil qatori kerak
CONNECT_TTL = timedelta(minutes=10)
NOTIFY_WINDOW = timedelta(hours=24)
DIGEST_WINDOW = timedelta(hours=24)
READ_BODY_LIMIT = 5000

EmailHook = Callable[[EmailEvent], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class ConnectStart:
    url: str
    expires_at: datetime
    instructions: str


@dataclass(frozen=True, slots=True)
class GmailStatus:
    connected: bool
    state: str  # connected | reauth_required | disconnected
    email_masked: str | None
    last_synced_at: datetime | None
    last_error_code: str | None
    counts_24h: dict[str, int]
    text: str  # tayyor o'zbekcha matn


@dataclass(frozen=True, slots=True)
class DigestItem:
    sender: str
    subject: str
    summary: str
    category: str
    tag: str | None
    received_at: datetime
    auth_pass: bool = False  # False: 'tasdiqlanmagan jo'natuvchi' belgisi


@dataclass(frozen=True, slots=True)
class DigestView:
    important: list[DigestItem]
    other: list[DigestItem]
    counts: dict[str, int]
    reauth_required: bool


@dataclass(slots=True)
class _PendingConnect:
    state: str
    verifier: str
    redirect_uri: str
    expires_at: datetime


def derive_hash_salt(encryption_key: str) -> bytes:
    return hmac.new(
        encryption_key.encode("utf-8"), b"gmail-content-hash-v1", hashlib.sha256
    ).digest()


def _view(row: EmailItem) -> DigestItem:
    return DigestItem(
        row.sender or "",
        row.subject or "",
        row.summary or "",
        row.category,
        row.tag,
        row.received_at,
        row.auth_pass,
    )


class GmailService:
    def __init__(
        self,
        settings: GmailSettings,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        cipher: TokenCipher,
        oauth: OAuthClient,
        *,
        transport: Transport | None = None,
        client_factory: ClientFactory | None = None,
        llm: LLMClient | None = None,
        notifier: TextSender | None = None,
        alerts: OwnerNotifier | None = None,
        hash_salt: bytes = b"",
    ) -> None:
        self._s = settings
        self._clock = clock
        self._cipher = cipher
        self._oauth = oauth
        self._accounts = AccountRepository(session_factory, clock)
        self._emails = EmailRepository(session_factory)
        sensitive = SensitiveFilter(settings)
        rules = RuleClassifier(settings)
        self._classifier = EmailClassifier(llm, rules, sensitive, enabled=settings.llm_enabled)
        self._engine = SyncEngine(
            settings,
            self._emails,
            self._classifier,
            rules,
            sensitive,
            PreFilter(settings),
            clock,
            hash_salt,
        )
        self._sensitive = sensitive
        if client_factory is None:
            if transport is None:
                raise ValueError("transport yoki client_factory kerak")
            tr = transport
            client_factory = lambda tokens: HttpGmailClient(tr, tokens)  # noqa: E731
        self._client_factory = client_factory
        self._transport = transport
        self._notifier = notifier
        self._alerts = alerts
        self._hooks: list[EmailHook] = []
        self._pending: dict[int, _PendingConnect] = {}
        self._locks: dict[int, asyncio.Lock] = {}

    # --- hook (jobs keyingi fazada ulanadi) ---

    def subscribe(self, hook: EmailHook) -> None:
        """Yangi muhim xat / ish e'loni (tag) hodisasi. Hook xatosi sinxni buzmaydi."""
        self._hooks.append(hook)

    # --- ulash ---

    async def begin_connect(
        self, ctx: UserContext, *, redirect_uri: str = REDIRECT_URI
    ) -> ConnectStart:
        verifier, challenge = make_pkce()
        state = secrets.token_urlsafe(24)
        expires = self._clock.now_utc() + CONNECT_TTL
        self._pending[ctx.user_id] = _PendingConnect(state, verifier, redirect_uri, expires)
        url = build_auth_url(
            client_id=self._oauth.client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=challenge,
        )
        return ConnectStart(url, expires, texts.connect_instructions(url, 10))

    async def finish_connect(self, ctx: UserContext, pasted: str) -> GmailStatus:
        """Egasi yuborgan redirect manzili (yoki `code=..&state=..`) bilan ulashni tugatadi.
        Xatolar: OAuthFlowError, ScopeNotAllowed (xabarlarda sir yo'q)."""
        pending = self._pending.get(ctx.user_id)
        if pending is None or pending.expires_at <= self._clock.now_utc():
            self._pending.pop(ctx.user_id, None)
            raise OAuthFlowError("ulash so'rovi yo'q yoki muddati tugagan: /gmail connect")
        code = extract_code(pasted, pending.state)
        self._pending.pop(ctx.user_id, None)  # kod bir martalik
        return await self.complete_with_code(ctx, code, pending.verifier, pending.redirect_uri)

    async def complete_with_code(
        self, ctx: UserContext, code: str, verifier: str, redirect_uri: str
    ) -> GmailStatus:
        ts = await self._oauth.exchange_code(code, verifier, redirect_uri)  # scope tekshiriladi
        client = self._client_factory(_StaticToken(ts.access_token))
        email = ""
        try:
            email = (await client.get_profile()).email
        except Exception as exc:  # profil majburiy emas: ulanish baribir saqlanadi
            log.warning(
                "gmail_profile_failed",
                extra={"event": "gmail.profile_fail", "error_type": type(exc).__name__},
            )
        await self._revoke_previous(ctx.user_id, ts.refresh_token)
        await self._accounts.save_connected(
            ctx.user_id,
            email_masked=mask_email(email) if email else None,
            token_encrypted=initial_blob(self._cipher, ts),
            access_expires_at=ts.expires_at,
        )
        log.info("gmail_connected", extra={"event": "gmail.connected"})
        return await self.status(ctx)

    async def _revoke_previous(self, user_id: int, new_refresh: str | None) -> None:
        """Qayta ulashda eski refresh tokenni Google'da bekor qiladi (best-effort, P34-L7)."""
        if not self._s.revoke_old_on_reconnect:
            return
        try:
            if await self._accounts.get(user_id) is None:
                return
            old = await self._token_manager(user_id).refresh_token_value()
            if old != new_refresh:
                await self._oauth.revoke(old)
        except Exception as exc:  # eski token yo'q/ochilmaydi: ulanish baribir davom etadi
            log.warning(
                "gmail_old_revoke_failed",
                extra={"event": "gmail.old_revoke_fail", "error_type": type(exc).__name__},
            )

    async def rotate_token_keys(self, user_id: int) -> bool:
        """Eski kalit bilan shifrlangan tokenni joriy kalitga qayta shifrlaydi (ishga tushganda).
        Shifrni umuman ochib bo'lmasa -> `reauth_required` (alert + qayta ulash). True: yozildi.
        """
        row = await self._accounts.get(user_id)
        if row is None:
            return False
        try:
            if not self._cipher.needs_rotation(row.token_encrypted):
                return False
            new = self._cipher.rotate(row.token_encrypted)
        except GmailError:
            await self._on_reauth(user_id, "undecryptable")
            return False
        await self._accounts.update_tokens(user_id, new, row.access_expires_at)
        log.info("gmail_tokens_rotated", extra={"event": "gmail.rotated"})
        return True

    async def disconnect(self, ctx: UserContext) -> bool:
        """Akkauntni uzish = tokenni o'chirish (Google'da bekor qilishga urinadi). Alohida tasdiq
        bot qatlamida (`/wipe` dan ham, `all` dan ham tashqarida)."""
        row = await self._accounts.get(ctx.user_id)
        if row is None:
            return False
        try:
            rt = await self._token_manager(ctx.user_id).refresh_token_value()
            await self._oauth.revoke(rt)
        except Exception as exc:  # lokal o'chirish baribir bajariladi
            log.warning(
                "gmail_revoke_failed",
                extra={"event": "gmail.revoke_fail", "error_type": type(exc).__name__},
            )
        await self._accounts.delete(ctx.user_id)
        return True

    async def status(self, ctx: UserContext) -> GmailStatus:
        row = await self._accounts.get(ctx.user_id)
        now = self._clock.now_utc()
        state = await self._emails.get_state(ctx.user_id)
        counts = await self._emails.counts_since(ctx.user_id, now - DIGEST_WINDOW)
        if row is None:
            return GmailStatus(
                False, "disconnected", None, None, None, counts,
                texts.status_text(
                    connected=False, state="disconnected", email_masked=None, last_synced=None,
                    tz=ctx.tz, counts=counts, last_error=None,
                ),
            )  # fmt: skip
        last_synced = state.last_synced_at if state else None
        err = row.last_error_code or (state.last_error_code if state else None)
        return GmailStatus(
            True,
            row.status,
            row.email_masked,
            last_synced,
            err,
            counts,
            texts.status_text(
                connected=True,
                state=row.status,
                email_masked=row.email_masked,
                last_synced=last_synced,
                tz=ctx.tz,
                counts=counts,
                last_error=err,
            ),
        )

    # --- sinx ---

    def _token_manager(self, user_id: int) -> TokenManager:
        return TokenManager(user_id, self._accounts, self._cipher, self._oauth, self._clock)

    async def sync_now(self, ctx: UserContext) -> SyncResult | None:
        """None: ulanmagan yoki qayta ulash kerak (sinx qilinmadi)."""
        return await self.sync_user(ctx.user_id, ctx.telegram_user_id)

    async def sync_user(self, user_id: int, telegram_user_id: int) -> SyncResult | None:
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            row = await self._accounts.get(user_id)
            if row is None or row.status != "connected":
                return None
            client = self._client_factory(self._token_manager(user_id))
            try:
                result = await self._engine.run(user_id, client)
            except (ReauthRequired, NotConnected) as exc:
                await self._on_reauth(user_id, type(exc).__name__)
                return None
            except GmailError as exc:
                if exc.code == "gmail_token_undecryptable":  # kalit almashgan: qayta ulash (P34-L4)
                    await self._on_reauth(user_id, "undecryptable")
                    return None
                await self._emails.set_error(user_id, exc.code)
                raise
            except Exception as exc:
                await self._emails.set_error(user_id, getattr(exc, "code", type(exc).__name__))
                raise
            await self._publish(user_id, result)
            await self._notify(user_id, telegram_user_id, result)
            log.info(
                "gmail_synced",
                extra={
                    "event": "gmail.synced",
                    "fetched": result.fetched,
                    "new": result.new,
                    "sensitive": result.sensitive,
                    "llm_items": result.llm_items,
                    "full": result.full_sync,
                    "reset": result.history_reset,
                },
            )
            return result

    async def _on_reauth(self, user_id: int, code: str) -> None:
        changed = await self._accounts.set_status(user_id, "reauth_required", "invalid_grant")
        await self._emails.set_error(user_id, "invalid_grant")
        log.warning("gmail_reauth_required", extra={"event": "gmail.reauth", "code": code})
        if changed and self._alerts is not None:
            await self._alerts.notify_owner("gmail.reauth", texts.REAUTH_ALERT, force=True)

    async def _publish(self, user_id: int, result: SyncResult) -> None:
        for it in result.items:
            if it.sensitive or not (
                it.category == "important" or it.tag in ("job_alert", "job_reply")
            ):
                continue
            ev = EmailEvent(
                user_id=user_id,
                message_id=it.message_id,
                sender=it.sender or "",
                subject=it.subject or "",
                summary=it.summary or "",
                category=it.category,
                tag=it.tag,
                received_at=it.received_at,
                auth_pass=it.auth_pass,
                labels=it.labels,
            )
            for hook in self._hooks:
                try:
                    await hook(ev)
                except Exception as exc:
                    log.warning(
                        "gmail_hook_failed",
                        extra={"event": "gmail.hook_fail", "error_type": type(exc).__name__},
                    )

    async def _notify(self, user_id: int, telegram_user_id: int, result: SyncResult) -> None:
        """Muhim xatlar uchun darhol xabar (DB'dagi `notified_at IS NULL` asosida: yuborish
        xatosi keyingi sinxda qayta uriniladi). Birinchi sinx va eski xatlar: jimgina digestga."""
        now = self._clock.now_utc()
        if result.initial or self._notifier is None:
            await self._emails.mark_all_unnotified_as_notified(
                user_id, now + timedelta(days=1), now
            )
            return
        await self._emails.mark_all_unnotified_as_notified(user_id, now - NOTIFY_WINDOW, now)
        rows = await self._emails.unnotified_important(
            user_id, now - NOTIFY_WINDOW, self._s.notify_limit_per_sync + 50
        )
        rows.reverse()  # eskidan yangiga
        send = rows[: self._s.notify_limit_per_sync]
        rest = rows[self._s.notify_limit_per_sync :]
        sent_ids: list[int] = []
        for r in send:
            try:
                await self._notifier.send_text(
                    telegram_user_id,
                    texts.important_notification(
                        r.sender or "", r.subject or "", r.summary or "", r.tag
                    ),
                )
                sent_ids.append(r.id)
            except Exception as exc:
                log.warning(
                    "gmail_notify_failed",
                    extra={"event": "gmail.notify_fail", "error_type": type(exc).__name__},
                )
                break
        if rest and len(sent_ids) == len(send):
            try:
                await self._notifier.send_text(telegram_user_id, texts.more_important(len(rest)))
                sent_ids.extend(r.id for r in rest)
            except Exception:  # keyingi sinxda qayta uriniladi
                log.warning("gmail_notify_failed", extra={"event": "gmail.notify_fail"})
        await self._emails.mark_notified(user_id, sent_ids, now)

    # --- o'qish interfeyslari ---

    async def digest_preview(self, ctx: UserContext, *, now: datetime | None = None) -> DigestView:
        """Oxirgi 24 soat digesti (08:00 hisobot bo'limi va `/gmail` uchun)."""
        t = now or self._clock.now_utc()
        since = t - DIGEST_WINDOW
        important = await self._emails.since(
            ctx.user_id, since, categories=("important",), limit=10
        )
        other = await self._emails.since(ctx.user_id, since, categories=("other",), limit=5)
        counts = await self._emails.counts_since(ctx.user_id, since)
        row = await self._accounts.get(ctx.user_id)
        return DigestView(
            [_view(r) for r in important],
            [_view(r) for r in other],
            counts,
            reauth_required=row is not None and row.status == "reauth_required",
        )

    async def important_since(self, ctx: UserContext, since: datetime) -> list[DigestItem]:
        """Public API (ARCHITECTURE 5): `reports`/`jobs` uchun."""
        rows = await self._emails.since(ctx.user_id, since, categories=("important",), limit=50)
        return [_view(r) for r in rows]

    async def recent_tagged(
        self, ctx: UserContext, tag: str, since: datetime, limit: int = 50
    ) -> list[DigestItem]:
        """Hodisani o'tkazib yuborgan jobs uchun: tag (`job_alert`/`job_reply`) bo'yicha."""
        rows = await self._emails.since(
            ctx.user_id, since, categories=("important", "other"), limit=limit, tag=tag
        )
        return [_view(r) for r in rows]

    async def read_body(self, ctx: UserContext, message_id: str) -> str | None:
        """Xat tanasini ON DEMAND o'qiydi (jobs hh xabarnomasini parse qilishi uchun). SAQLANMAYDI.
        Sezgir deb topilsa (`metadata` qayta tekshiriladi) -> None."""
        row = await self._accounts.get(ctx.user_id)
        if row is None or row.status != "connected":
            raise NotConnected("Gmail ulanmagan yoki qayta ulash kerak")
        client = self._client_factory(self._token_manager(ctx.user_id))
        meta = await client.get_metadata(message_id)
        if meta is None or self._sensitive.check(meta).sensitive:
            return None
        text = await client.get_text(message_id)
        if text is None:
            return None
        text = text[:READ_BODY_LIMIT]  # tekshirilgan qism = qaytariladigan qism (P34-L1)
        if self._sensitive.check_text(text).sensitive:
            return None
        return text

    async def close(self) -> None:
        if self._transport is not None:
            await self._transport.close()

    # --- retention / wipe ---

    async def purge_expired(self) -> int:
        cutoff = self._clock.now_utc() - timedelta(days=self._s.retention_days)
        return await self._emails.purge_older_than(cutoff)

    async def wipe_items(self, user_id: int) -> int:
        """`/wipe gmail`: email_items + sinx metama'lumoti (kursor qoladi). Token QOLADI."""
        return await self._emails.wipe(user_id)


class _StaticToken:
    """Ulash paytida: yangi access token (hali DBda yo'q)."""

    def __init__(self, token: str) -> None:
        self._t = token

    async def get(self) -> str:
        return self._t

    async def invalidate(self) -> None:
        return None


__all__ = [
    "ConnectStart",
    "DigestItem",
    "DigestView",
    "GmailService",
    "GmailStatus",
    "NewEmailItem",
]
