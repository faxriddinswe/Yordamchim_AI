"""Gmail testlari uchun fake'lar: FakeGmailClient, FakeTransport, LLM responder, builderlar."""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.clock import FixedClock
from app.core.context import UserContext
from app.llm.providers.fake import FakeProvider
from app.llm.types import CompletionRequest
from app.modules.gmail.config import GmailSettings
from app.modules.gmail.errors import HistoryExpired, ReauthRequired
from app.modules.gmail.http import HttpResponse, TransportError
from app.modules.gmail.types import EmailMeta, HistoryPage, MessagePage, Profile

T0 = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def meta(
    mid: str,
    *,
    sender: str = "Ali Valiyev <ali@example.com>",
    subject: str = "Salom",
    snippet: str = "Oddiy matn",
    age_hours: float = 1.0,
    labels: Sequence[str] = ("INBOX",),
    list_unsubscribe: bool = False,
    bulk: bool = False,
    auth_pass: bool = True,
    now: datetime = T0,
) -> EmailMeta:
    return EmailMeta(
        message_id=mid,
        thread_id=f"t{mid}",
        sender=sender,
        subject=subject,
        snippet=snippet,
        received_at=now - timedelta(hours=age_hours),
        labels=frozenset(labels),
        list_unsubscribe=list_unsubscribe,
        bulk=bulk,
        auth_pass=auth_pass,
    )


class FakeGmailClient:
    """Pagination (`page_size`), history, eskirgan history, invalid_grant, chaqiruv hisobi."""

    def __init__(self, page_size: int = 2) -> None:
        self.messages: dict[str, EmailMeta] = {}
        self.order: list[str] = []  # messages.list tartibi: yangidan eskiga
        self.history: list[tuple[int, list[str]]] = []  # (historyId, qo'shilgan ID'lar)
        self.current_history = 100
        self.history_floor = 0
        self.page_size = page_size
        self.fail_with: Exception | None = None
        self.metadata_calls: list[str] = []
        self.list_queries: list[str | None] = []
        self.history_calls: list[str] = []
        self.bodies: dict[str, str] = {}

    def add(self, m: EmailMeta, *, to_history: bool = True) -> None:
        self.messages[m.message_id] = m
        self.order.insert(0, m.message_id)
        self.current_history += 1
        if to_history:
            self.history.append((self.current_history, [m.message_id]))

    def _check(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with

    async def get_profile(self) -> Profile:
        self._check()
        return Profile("owner@gmail.com", str(self.current_history))

    async def list_messages(
        self,
        *,
        query: str | None = None,
        label_ids: tuple[str, ...] = (),
        page_token: str | None = None,
        max_results: int = 100,
    ) -> MessagePage:
        self._check()
        self.list_queries.append(query)
        start = int(page_token or 0)
        chunk = self.order[start : start + self.page_size]
        nxt = start + self.page_size
        return MessagePage(chunk, str(nxt) if nxt < len(self.order) else None)

    async def list_history(
        self, start_history_id: str, *, page_token: str | None = None
    ) -> HistoryPage:
        self._check()
        self.history_calls.append(start_history_id)
        if int(start_history_id) < self.history_floor:
            raise HistoryExpired("404")
        recs = [(h, ids) for h, ids in self.history if h > int(start_history_id)]
        flat = [i for _, ids in recs for i in ids]
        start = int(page_token or 0)
        chunk = flat[start : start + self.page_size]
        nxt = start + self.page_size
        return HistoryPage(chunk, str(nxt) if nxt < len(flat) else None, str(self.current_history))

    async def get_metadata(self, message_id: str) -> EmailMeta | None:
        self._check()
        self.metadata_calls.append(message_id)
        return self.messages.get(message_id)

    async def get_text(self, message_id: str) -> str | None:
        self._check()
        return self.bodies.get(message_id)


class FakeTransport:
    """Navbatdagi javoblar (yoki istisno) ro'yxati; so'rovlar yoziladi."""

    def __init__(
        self, responses: Sequence[HttpResponse | Exception | Callable[..., Any]] = ()
    ) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        form: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        self.requests.append(
            {"method": method, "url": url, "params": params, "form": form, "headers": headers}
        )
        if not self.responses:
            raise TransportError("no_more_responses")
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        if callable(r):
            return r(method, url, params, form)  # type: ignore[no-any-return]
        return r

    async def close(self) -> None:
        return None


def ok(data: Any, headers: Mapping[str, str] | None = None) -> HttpResponse:
    return HttpResponse(200, data, headers or {})


def token_ok(
    *, scope: str = "https://www.googleapis.com/auth/gmail.readonly", refresh: bool = True
) -> HttpResponse:
    data: dict[str, Any] = {"access_token": "ya29.ACCESS", "expires_in": 3599, "scope": scope}
    if refresh:
        data["refresh_token"] = "1//REFRESH-SECRET"
    return ok(data)


@dataclass
class Sleeps:
    delays: list[float] = field(default_factory=list)

    async def __call__(self, d: float) -> None:
        self.delays.append(d)


def settings(**kw: Any) -> GmailSettings:
    base: dict[str, Any] = {"enabled": True, "client_id": "cid", "client_secret": "csec"}
    base.update(kw)
    return GmailSettings(_env_file=None, **base)


def classify_responder(
    categories: Mapping[str, str] | None = None, *, default: str = "other"
) -> Callable[[CompletionRequest], str]:
    """LLM javobi: kirishdagi har id uchun kategoriya (subject ichida kalit so'z bo'yicha)."""
    cats = dict(categories or {})

    def respond(req: CompletionRequest) -> str:
        ids = re.findall(r'"id":\s*"(\d+)"', req.user)
        items = []
        for i in ids:
            cat = default
            for key, c in cats.items():
                if key.lower() in req.user.lower() and _item_has(req.user, i, key):
                    cat = c
            items.append({"id": i, "category": cat, "summary": f"xulosa {i}"})
        return json.dumps({"items": items})

    return respond


def _item_has(user: str, item_id: str, key: str) -> bool:
    m = re.search(r'\{[^{}]*"id":\s*"' + item_id + r'"[^{}]*\}', user)
    return bool(m and key.lower() in m.group(0).lower())


def fake_provider(
    categories: Mapping[str, str] | None = None, default: str = "other"
) -> FakeProvider:
    return FakeProvider(responder=classify_responder(categories, default=default))


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def user_ctx(user_id: int = 1, tg: int = 42) -> UserContext:
    from zoneinfo import ZoneInfo

    return UserContext(user_id, tg, ZoneInfo("Asia/Tashkent"), "uz")


__all__ = [
    "T0",
    "FakeGmailClient",
    "FakeTransport",
    "FixedClock",
    "ReauthRequired",
    "Sleeps",
    "b64",
    "classify_responder",
    "fake_provider",
    "meta",
    "ok",
    "settings",
    "token_ok",
    "user_ctx",
]
