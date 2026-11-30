"""Google OAuth 2.0 (installed/desktop app, loopback redirect + PKCE). FAQAT `gmail.readonly`.

Rasmiy hujjat bo'yicha (developers.google.com/identity/protocols/oauth2/native-app, 2026-11-30):
- OOB (copy/paste kod) oqimi QO'LLAB-QUVVATLANMAYDI;
- Loopback IP (`http://127.0.0.1:port`) desktop ilovalar uchun tavsiya etilgan;
- limited-input device flow `gmail.readonly` ni QO'LLAMAYDI (faqat email/openid/profile,
  drive.appdata, drive.file, youtube[.readonly]).
Shuning uchun: (a) Telegram orqali: bot havola beradi, egasi brauzerda ruxsat beradi, brauzer
`http://127.0.0.1:PORT/?code=...` ga yo'naltiradi (sahifa ochilmaydi), egasi MANZIL qatorini botga
yuboradi; (b) `python -m app.modules.gmail.cli auth` — to'liq loopback oqimi. PKCE (S256) + state.

Token/kod/verifier hech qachon logga yozilmaydi.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlparse

from app.core.clock import Clock
from app.modules.gmail.errors import OAuthFlowError, ReauthRequired, ScopeNotAllowed
from app.modules.gmail.http import Sleep, Transport, TransportError, send_with_retry

READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
ALLOWED_SCOPES = frozenset({READONLY_SCOPE})
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - ommaviy endpoint URL
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
ACCESS_SKEW = timedelta(seconds=60)


def validate_scopes(scopes: Iterable[str]) -> frozenset[str]:
    """Faqat `gmail.readonly`. Boshqa (yoki bo'sh) scope -> ScopeNotAllowed (kod darajasida rad)."""
    got = frozenset(s for s in scopes if s)
    if got != ALLOWED_SCOPES:
        raise ScopeNotAllowed("faqat gmail.readonly ruxsat etiladi")
    return got


def make_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)  # 86 belgi (RFC 7636: 43..128)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_auth_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    scope: str = READONLY_SCOPE,
) -> str:
    validate_scopes(scope.split())
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scope,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",  # # VERIFY: installed app'da har doim refresh token; zararsiz
        "prompt": "consent",  # refresh token qayta berilishi uchun
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def extract_code(pasted: str, expected_state: str) -> str:
    """Egasi yuborgan to'liq redirect URL (yoki `code=...&state=...`) dan kodni oladi.
    State mos kelmasa/`error` bo'lsa OAuthFlowError (xabarda qiymat yo'q)."""
    text = pasted.strip()
    if not text or len(text) > 2048:
        raise OAuthFlowError("redirect manzili bo'sh yoki juda uzun")
    query = urlparse(text).query if "://" in text else text.lstrip("?")
    qs = parse_qs(query)
    if "error" in qs:
        raise OAuthFlowError("Google ruxsatni rad etdi", code="gmail_oauth_denied")
    state = qs.get("state", [""])[0]
    if not secrets.compare_digest(state.encode(), expected_state.encode()):
        raise OAuthFlowError("state mos kelmadi (eski yoki begona havola)")
    code = qs.get("code", [""])[0]
    if not code:
        raise OAuthFlowError("redirect manzilida kod yo'q")
    return code


@dataclass(frozen=True, slots=True)
class TokenSet:
    access_token: str = field(repr=False)
    expires_at: datetime
    scopes: frozenset[str]
    refresh_token: str | None = field(default=None, repr=False)


class OAuthClient:
    def __init__(
        self,
        transport: Transport,
        client_id: str,
        client_secret: str,
        clock: Clock,
        *,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._t = transport
        self._id = client_id
        self._secret = client_secret
        self._clock = clock
        self._sleep = sleep

    @property
    def client_id(self) -> str:
        return self._id

    async def _post(self, url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        try:
            resp = await send_with_retry(self._t, "POST", url, form=form, sleep=self._sleep)
        except TransportError:
            raise OAuthFlowError(
                "Google OAuth'ga ulanib bo'lmadi", code="gmail_oauth_network"
            ) from None
        data = resp.data if isinstance(resp.data, dict) else {}
        return resp.status, data

    def _token_set(self, data: dict[str, object], *, require_refresh: bool) -> TokenSet:
        access = data.get("access_token")
        expires_in = data.get("expires_in")
        scope = data.get("scope")
        if not isinstance(access, str) or not isinstance(expires_in, int | float):
            raise OAuthFlowError("Google javobi noto'g'ri")
        scopes = validate_scopes(str(scope).split() if isinstance(scope, str) else [])
        refresh = data.get("refresh_token")
        if require_refresh and not isinstance(refresh, str):
            raise OAuthFlowError("Google refresh token bermadi", code="gmail_oauth_no_refresh")
        return TokenSet(
            access_token=access,
            expires_at=self._clock.now_utc() + timedelta(seconds=int(expires_in)),
            scopes=scopes,
            refresh_token=refresh if isinstance(refresh, str) else None,
        )

    async def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenSet:
        status, data = await self._post(
            TOKEN_URL,
            {
                "client_id": self._id,
                "client_secret": self._secret,
                "code": code,
                "code_verifier": verifier,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )
        if status != 200:
            raise OAuthFlowError("kodni almashtirib bo'lmadi", code=f"gmail_oauth_{_err(data)}")
        try:
            return self._token_set(data, require_refresh=True)
        except ScopeNotAllowed:
            # Ortiqcha scope berilgan: tokenni darhol bekor qilamiz (qabul qilinmaydi)
            for key in ("refresh_token", "access_token"):
                tok = data.get(key)
                if isinstance(tok, str):
                    await self.revoke(tok)
                    break
            raise

    async def refresh(self, refresh_token: str) -> TokenSet:
        status, data = await self._post(
            TOKEN_URL,
            {
                "client_id": self._id,
                "client_secret": self._secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if status == 200:
            return self._token_set(data, require_refresh=False)
        err = _err(data)
        if err == "invalid_grant" or status in (400, 401):
            raise ReauthRequired("refresh token yaroqsiz (invalid_grant)")
        raise OAuthFlowError("token yangilab bo'lmadi", code=f"gmail_oauth_{err}")

    async def revoke(self, token: str) -> bool:
        """Best-effort: xato bo'lsa False (chaqiruvchi baribir lokal tokenni o'chiradi)."""
        try:
            status, _ = await self._post(REVOKE_URL, {"token": token})
        except OAuthFlowError:
            return False
        return status == 200


def _err(data: dict[str, object]) -> str:
    e = data.get("error")
    return e if isinstance(e, str) and e.replace("_", "").isalnum() and len(e) < 40 else "unknown"
