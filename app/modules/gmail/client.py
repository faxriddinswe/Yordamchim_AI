"""Gmail REST klienti (faqat o'qish). Port: `GmailClient` Protocol (testda fake).

Rasmiy endpointlar (developers.google.com/workspace/gmail/api/reference/rest/v1, 2026-11-30):
- GET users/me/profile -> emailAddress, historyId
- GET users/me/messages (q, labelIds, pageToken, maxResults<=500) -> messages[{id}], nextPageToken
- GET users/me/history (startHistoryId, historyTypes=messageAdded, labelId, pageToken)
  -> history[].messagesAdded[].message, nextPageToken, historyId; startHistoryId eskirsa 404
- GET users/me/messages/{id} format=metadata + metadataHeaders=... (kvota 20 birlik, full=60)
Kvota: foydalanuvchi/loyiha uchun 6000 birlik/daqiqa -> `UnitLimiter` (4500/daq).
"""

from __future__ import annotations

import asyncio
import base64
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.header import decode_header, make_header
from typing import Any, Protocol

from app.modules.gmail.errors import (
    GmailApiError,
    GmailTransientError,
    HistoryExpired,
    ReauthRequired,
)
from app.modules.gmail.http import (
    HttpResponse,
    Sleep,
    Transport,
    TransportError,
    is_retryable,
    send_with_retry,
)
from app.modules.gmail.text import domain_of, parse_sender
from app.modules.gmail.types import EmailMeta, HistoryPage, MessagePage, Profile

API = "https://gmail.googleapis.com/gmail/v1/users/me"
META_HEADERS = (
    "From",
    "Subject",
    "Date",
    "List-Unsubscribe",
    "List-Id",
    "Precedence",
    "Authentication-Results",
)
COST_LIST, COST_HISTORY, COST_PROFILE, COST_GET_META, COST_GET_FULL = 5, 2, 1, 20, 60
UNITS_PER_MINUTE = 4500  # Google chegarasi 6000/daq (user/loyiha): zaxira bilan


class GmailClient(Protocol):
    async def get_profile(self) -> Profile: ...

    async def list_messages(
        self,
        *,
        query: str | None = None,
        label_ids: tuple[str, ...] = (),
        page_token: str | None = None,
        max_results: int = 100,
    ) -> MessagePage: ...

    async def list_history(
        self, start_history_id: str, *, page_token: str | None = None
    ) -> HistoryPage:
        """404 -> HistoryExpired."""
        ...

    async def get_metadata(self, message_id: str) -> EmailMeta | None:
        """None: xat o'chirilgan (404)."""
        ...

    async def get_text(self, message_id: str) -> str | None:
        """To'liq matn (text/plain, yo'q bo'lsa tag'siz HTML). SAQLANMAYDI. None: o'chirilgan."""
        ...


class AccessTokenProvider(Protocol):
    async def get(self) -> str: ...

    async def invalidate(self) -> None:
        """401 dan keyin: keyingi `get()` yangi access token olsin."""
        ...


class UnitLimiter:
    """Sirpanuvchi daqiqalik kvota (birlik). Vaqt/uyqu inyeksiya qilinadi (testlar)."""

    def __init__(
        self,
        per_minute: int = UNITS_PER_MINUTE,
        *,
        now: Callable[[], float] = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._cap = per_minute
        self._now = now
        self._sleep = sleep
        self._events: list[tuple[float, int]] = []
        self._lock = asyncio.Lock()

    async def acquire(self, units: int) -> None:
        async with self._lock:
            while True:
                t = self._now()
                self._events = [(ts, u) for ts, u in self._events if t - ts < 60.0]
                used = sum(u for _, u in self._events)
                if used + units <= self._cap or not self._events:
                    self._events.append((t, units))
                    return
                wait = 60.0 - (t - self._events[0][0])
                await self._sleep(max(0.05, wait))


def _decode_header(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, LookupError):
        return value


def _clean(value: str, limit: int) -> str:
    return re.sub(r"[\x00-\x20\x7f]+", " ", value).strip()[:limit]


TRUSTED_AUTHSERV = "mx.google.com"  # VERIFY: Gmail Authentication-Results authserv-id (haqiqiy xat)
_AUTH_TAG = re.compile(r"(?i)\b(dmarc|dkim|spf)=(\w+)([^;]*)")


def _aligned(a: str, b: str) -> bool:
    """Relaxed alignment: domenlar teng yoki biri ikkinchisining sub-domeni."""
    a, b = a.strip().lower().rstrip(">"), b.strip().lower().rstrip(">")
    return bool(a) and bool(b) and (a == b or a.endswith("." + b) or b.endswith("." + a))


def auth_aligned(auth_headers: list[str], sender: str) -> bool:
    """Jo'natuvchi autentifikatsiyasi: FAQAT Gmail'ning o'z (`mx.google.com`) natijasi va
    From domeniga MOS: `dmarc=pass header.from=<From>` yoki `dkim=pass header.d=<From>` yoki
    `spf=pass smtp.mailfrom=<From>`. Hujumchining o'z domenidagi `dkim=pass` From bilan mos
    kelmasa hisobga olinmaydi (P34-L3)."""
    _, addr = parse_sender(sender)
    if not addr:
        return False
    from_dom = domain_of(addr)
    for value in auth_headers:
        authserv = value.split(";", 1)[0].strip().lower().split()[0] if value.strip() else ""
        if authserv != TRUSTED_AUTHSERV:
            continue
        for m in _AUTH_TAG.finditer(value):
            kind, result, rest = m.group(1).lower(), m.group(2).lower(), m.group(3)
            if result != "pass":
                continue
            prop = {"dmarc": "header.from", "dkim": "header.d", "spf": "smtp.mailfrom"}[kind]
            pm = re.search(rf"(?i){re.escape(prop)}=\"?([^\s;\"]+)", rest)
            if pm is None:
                continue
            dom = pm.group(1).rpartition("@")[2]
            if _aligned(dom, from_dom):
                return True
    return False


_MSG_ID_RE = re.compile(r"^[0-9a-f]{1,32}$")


def _safe_id(message_id: str) -> str:
    if not _MSG_ID_RE.match(message_id):
        raise GmailApiError("noto'g'ri message_id")
    return message_id


def parse_metadata(data: dict[str, Any]) -> EmailMeta | None:
    mid = data.get("id")
    if not isinstance(mid, str):
        return None
    headers: dict[str, str] = {}
    auth_headers: list[str] = []
    payload = data.get("payload")
    if isinstance(payload, dict):
        for h in payload.get("headers", []) or []:
            if isinstance(h, dict) and isinstance(h.get("name"), str):
                name = h["name"].lower()
                headers.setdefault(name, str(h.get("value", "")))
                if name == "authentication-results":
                    auth_headers.append(str(h.get("value", "")))
    try:
        ts = int(data.get("internalDate", 0)) / 1000
        received = datetime.fromtimestamp(ts, UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        received = datetime.fromtimestamp(0, UTC)
    sender = _clean(_decode_header(headers.get("from", "")), 200)
    labels = data.get("labelIds")
    return EmailMeta(
        message_id=mid,
        thread_id=data.get("threadId") if isinstance(data.get("threadId"), str) else None,
        sender=sender,
        subject=_clean(_decode_header(headers.get("subject", "")), 300),
        snippet=_clean(str(data.get("snippet", "")), 500),
        received_at=received,
        labels=frozenset(x for x in labels if isinstance(x, str))
        if isinstance(labels, list)
        else frozenset(),
        list_unsubscribe="list-unsubscribe" in headers,
        list_id="list-id" in headers,
        bulk=headers.get("precedence", "").strip().lower() in {"bulk", "list", "junk"},
        auth_pass=auth_aligned(auth_headers, sender),
    )


_TAG_RE = re.compile(r"<[^>]+>")
_STYLE_RE = re.compile(r"(?is)<(script|style).*?</\1>")


def _b64(data: str) -> str:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad).decode("utf-8", errors="replace")


def extract_text(payload: dict[str, Any]) -> str:
    """Rekursiv: text/plain; bo'lmasa text/html (tag'siz). Natija xotirada, saqlanmaydi."""
    plain: list[str] = []
    html: list[str] = []

    def walk(part: dict[str, Any]) -> None:
        mime = str(part.get("mimeType", ""))
        body = part.get("body")
        raw = body.get("data") if isinstance(body, dict) else None
        if isinstance(raw, str) and raw:
            try:
                text = _b64(raw)
            except ValueError:
                text = ""
            if mime == "text/plain":
                plain.append(text)
            elif mime == "text/html":
                html.append(_TAG_RE.sub(" ", _STYLE_RE.sub(" ", text)))
        for sub in part.get("parts", []) or []:
            if isinstance(sub, dict):
                walk(sub)

    walk(payload)
    out = "\n".join(plain) if plain else "\n".join(html)
    return re.sub(r"[ \t]+", " ", out).strip()


class HttpGmailClient:
    def __init__(
        self,
        transport: Transport,
        tokens: AccessTokenProvider,
        *,
        limiter: UnitLimiter | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._t = transport
        self._tokens = tokens
        self._limiter = limiter or UnitLimiter(sleep=sleep)
        self._sleep = sleep

    async def _get(
        self, path: str, params: dict[str, Any], units: int, *, allow_404: bool = False
    ) -> HttpResponse:
        await self._limiter.acquire(units)
        for auth_attempt in range(2):
            token = await self._tokens.get()
            try:
                resp = await send_with_retry(
                    self._t,
                    "GET",
                    f"{API}/{path}",
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                    sleep=self._sleep,
                )
            except TransportError as exc:
                raise GmailTransientError(f"Gmail tarmoq xatosi: {exc}") from None
            if resp.status == 401 and auth_attempt == 0:
                await self._tokens.invalidate()
                continue
            break
        if resp.status == 401:
            raise ReauthRequired("Gmail 401: token yaroqsiz")
        if resp.status == 404 and allow_404:
            return resp
        if is_retryable(resp):
            raise GmailTransientError(f"Gmail HTTP {resp.status} (urinishlar tugadi)")
        if resp.status != 200 or not isinstance(resp.data, dict):
            raise GmailApiError(f"Gmail HTTP {resp.status}")
        return resp

    async def get_profile(self) -> Profile:
        resp = await self._get("profile", {}, COST_PROFILE)
        d = resp.data
        return Profile(email=str(d.get("emailAddress", "")), history_id=str(d.get("historyId", "")))

    async def list_messages(
        self,
        *,
        query: str | None = None,
        label_ids: tuple[str, ...] = (),
        page_token: str | None = None,
        max_results: int = 100,
    ) -> MessagePage:
        params: dict[str, Any] = {"maxResults": min(max_results, 500)}
        if query:
            params["q"] = query
        if label_ids:
            params["labelIds"] = list(label_ids)
        if page_token:
            params["pageToken"] = page_token
        d = (await self._get("messages", params, COST_LIST)).data
        ids = [m["id"] for m in d.get("messages", []) or [] if isinstance(m, dict) and "id" in m]
        npt = d.get("nextPageToken")
        return MessagePage(ids, npt if isinstance(npt, str) else None)

    async def list_history(
        self, start_history_id: str, *, page_token: str | None = None
    ) -> HistoryPage:
        params: dict[str, Any] = {
            "startHistoryId": start_history_id,
            "historyTypes": "messageAdded",
            "labelId": "INBOX",
            "maxResults": 500,
        }
        if page_token:
            params["pageToken"] = page_token
        resp = await self._get("history", params, COST_HISTORY, allow_404=True)
        if resp.status == 404:
            raise HistoryExpired("startHistoryId eskirgan (404)")
        d = resp.data
        ids: list[str] = []
        for rec in d.get("history", []) or []:
            for added in (rec.get("messagesAdded", []) or []) if isinstance(rec, dict) else []:
                msg = added.get("message") if isinstance(added, dict) else None
                if isinstance(msg, dict) and isinstance(msg.get("id"), str):
                    ids.append(msg["id"])
        npt = d.get("nextPageToken")
        hid = d.get("historyId")
        return HistoryPage(ids, npt if isinstance(npt, str) else None, str(hid) if hid else None)

    async def get_metadata(self, message_id: str) -> EmailMeta | None:
        resp = await self._get(
            f"messages/{_safe_id(message_id)}",
            {"format": "metadata", "metadataHeaders": list(META_HEADERS)},
            COST_GET_META,
            allow_404=True,
        )
        if resp.status == 404:
            return None
        return parse_metadata(resp.data)

    async def get_text(self, message_id: str) -> str | None:
        resp = await self._get(
            f"messages/{_safe_id(message_id)}", {"format": "full"}, COST_GET_FULL, allow_404=True
        )
        if resp.status == 404:
            return None
        payload = resp.data.get("payload")
        return extract_text(payload) if isinstance(payload, dict) else ""


ClientFactory = Callable[[AccessTokenProvider], GmailClient]
