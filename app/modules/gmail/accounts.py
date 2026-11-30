"""Gmail akkaunti: shifrlangan token saqlash (`gmail_accounts`) va access-token boshqaruvi."""

from __future__ import annotations

import asyncio
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.db import session_scope
from app.modules.gmail.crypto import TokenCipher
from app.modules.gmail.errors import NotConnected
from app.modules.gmail.models import GmailAccount
from app.modules.gmail.oauth import ACCESS_SKEW, READONLY_SCOPE, OAuthClient, TokenSet


def mask_email(email: str) -> str:
    """`name@gmail.com` -> `na***@gmail.com` (holat uchun; to'liq manzil saqlanmaydi)."""
    local, _, domain = email.partition("@")
    if not domain:
        return "***"
    return f"{local[:2]}***@{domain}"


class AccountRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], clock: Clock) -> None:
        self._factory = session_factory
        self._clock = clock

    async def get(self, user_id: int) -> GmailAccount | None:
        async with session_scope(self._factory) as s:
            res = await s.execute(select(GmailAccount).where(GmailAccount.user_id == user_id))
            row = res.scalar_one_or_none()
            if row is not None:
                s.expunge(row)
            return row

    async def save_connected(
        self,
        user_id: int,
        *,
        email_masked: str | None,
        token_encrypted: str,
        access_expires_at: datetime | None,
    ) -> None:
        now = self._clock.now_utc()
        async with session_scope(self._factory) as s:
            res = await s.execute(select(GmailAccount).where(GmailAccount.user_id == user_id))
            row = res.scalar_one_or_none()
            if row is None:
                s.add(
                    GmailAccount(
                        user_id=user_id,
                        email_masked=email_masked,
                        status="connected",
                        scopes=READONLY_SCOPE,
                        token_encrypted=token_encrypted,
                        access_expires_at=access_expires_at,
                        refresh_obtained_at=now,
                        connected_at=now,
                        updated_at=now,
                    )
                )
            else:
                row.email_masked = email_masked
                row.status = "connected"
                row.scopes = READONLY_SCOPE
                row.token_encrypted = token_encrypted
                row.access_expires_at = access_expires_at
                row.refresh_obtained_at = now
                row.connected_at = now
                row.updated_at = now
                row.last_error_code = None

    async def update_tokens(
        self, user_id: int, token_encrypted: str, access_expires_at: datetime | None
    ) -> None:
        async with session_scope(self._factory) as s:
            await s.execute(
                update(GmailAccount)
                .where(GmailAccount.user_id == user_id)
                .values(
                    token_encrypted=token_encrypted,
                    access_expires_at=access_expires_at,
                    updated_at=self._clock.now_utc(),
                )
            )

    async def set_status(self, user_id: int, status: str, error_code: str | None) -> bool:
        """Status o'zgargan bo'lsa True (alert faqat o'tishda yuboriladi)."""
        async with session_scope(self._factory) as s:
            res = await s.execute(select(GmailAccount).where(GmailAccount.user_id == user_id))
            row = res.scalar_one_or_none()
            if row is None:
                return False
            changed = row.status != status
            row.status = status
            row.last_error_code = error_code
            row.updated_at = self._clock.now_utc()
            return changed

    async def delete(self, user_id: int) -> int:
        async with session_scope(self._factory) as s:
            res = await s.execute(delete(GmailAccount).where(GmailAccount.user_id == user_id))
            return int(res.rowcount or 0)  # type: ignore[attr-defined]


class TokenManager:
    """`AccessTokenProvider`: DBdagi shifrlangan tokendan access token beradi, muddati tugasa
    refresh qiladi va qayta shifrlab yozadi. `ReauthRequired` (invalid_grant) yuqoriga uzatiladi."""

    def __init__(
        self,
        user_id: int,
        repo: AccountRepository,
        cipher: TokenCipher,
        oauth: OAuthClient,
        clock: Clock,
    ) -> None:
        self._user_id = user_id
        self._repo = repo
        self._cipher = cipher
        self._oauth = oauth
        self._clock = clock
        self._lock = asyncio.Lock()
        self._force = False

    async def invalidate(self) -> None:
        self._force = True

    async def refresh_token_value(self) -> str:
        row = await self._repo.get(self._user_id)
        if row is None:
            raise NotConnected("Gmail ulanmagan")
        rt = self._cipher.decrypt_json(row.token_encrypted).get("refresh_token")
        if not isinstance(rt, str):
            raise NotConnected("refresh token yo'q")
        return rt

    async def get(self) -> str:
        async with self._lock:
            row = await self._repo.get(self._user_id)
            if row is None:
                raise NotConnected("Gmail ulanmagan")
            data = self._cipher.decrypt_json(row.token_encrypted)
            access = data.get("access_token")
            expires = row.access_expires_at
            fresh = (
                isinstance(access, str)
                and expires is not None
                and expires - ACCESS_SKEW > self._clock.now_utc()
                and not self._force
            )
            if fresh:
                return str(access)
            refresh_token = data.get("refresh_token")
            if not isinstance(refresh_token, str):
                raise NotConnected("refresh token yo'q")
            ts = await self._oauth.refresh(refresh_token)
            self._force = False
            await self._store(ts, refresh_token)
            return ts.access_token

    async def _store(self, ts: TokenSet, old_refresh: str) -> None:
        blob = self._cipher.encrypt_json(
            {"refresh_token": ts.refresh_token or old_refresh, "access_token": ts.access_token}
        )
        await self._repo.update_tokens(self._user_id, blob, ts.expires_at)


def initial_blob(cipher: TokenCipher, ts: TokenSet) -> str:
    if ts.refresh_token is None:
        raise ValueError("refresh token kerak")
    return cipher.encrypt_json({"refresh_token": ts.refresh_token, "access_token": ts.access_token})


__all__ = ["AccountRepository", "TokenManager", "initial_blob", "mask_email"]
