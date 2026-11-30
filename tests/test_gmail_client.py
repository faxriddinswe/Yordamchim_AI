"""HttpGmailClient: pagination, history 404, 401 refresh, 429/5xx retry-backoff, parse."""

from __future__ import annotations

import random

import pytest
from app.modules.gmail.client import (
    HttpGmailClient,
    UnitLimiter,
    extract_text,
    parse_metadata,
)
from app.modules.gmail.errors import (
    GmailApiError,
    GmailTransientError,
    HistoryExpired,
    ReauthRequired,
)
from app.modules.gmail.http import HttpResponse, TransportError, retry_delay, send_with_retry
from yarl import URL

from tests.gmail_helpers import FakeTransport, Sleeps, b64, ok


class Tokens:
    def __init__(self) -> None:
        self.invalidated = 0
        self.n = 0

    async def get(self) -> str:
        self.n += 1
        return f"tok{self.n}"

    async def invalidate(self) -> None:
        self.invalidated += 1


def client(
    tr: FakeTransport, tokens: Tokens | None = None
) -> tuple[HttpGmailClient, Sleeps, Tokens]:
    sl = Sleeps()
    tk = tokens or Tokens()
    return HttpGmailClient(tr, tk, sleep=sl), sl, tk


async def test_profile_and_list_pagination() -> None:
    tr = FakeTransport(
        [
            ok({"emailAddress": "o@gmail.com", "historyId": "55"}),
            ok({"messages": [{"id": "a"}, {"id": "b"}], "nextPageToken": "P2"}),
            ok({"messages": [{"id": "c"}]}),
            ok({}),  # bo'sh natija: 'messages' kaliti yo'q
        ]
    )
    c, _, _ = client(tr)
    p = await c.get_profile()
    assert (p.email, p.history_id) == ("o@gmail.com", "55")
    page1 = await c.list_messages(query="newer_than:2d", label_ids=("INBOX",))
    assert page1.ids == ["a", "b"] and page1.next_page_token == "P2"
    page2 = await c.list_messages(page_token="P2")
    assert page2.ids == ["c"] and page2.next_page_token is None
    assert (await c.list_messages()).ids == []
    req = tr.requests[1]
    assert req["params"]["q"] == "newer_than:2d" and req["params"]["labelIds"] == ["INBOX"]
    assert req["headers"]["Authorization"] == "Bearer tok2"
    # yarl ro'yxat qiymatlarini takroriy parametr sifatida kodlaydi (aiohttp ishlatadigan kutubxona)
    assert URL("http://x").with_query(req["params"]).query.getall("labelIds") == ["INBOX"]


async def test_history_pages_and_expired() -> None:
    tr = FakeTransport(
        [
            ok(
                {
                    "history": [
                        {"messagesAdded": [{"message": {"id": "m1"}}]},
                        {"labelsAdded": [{"message": {"id": "zzz"}}]},
                        {"messagesAdded": [{"message": {"id": "m2"}}, {"junk": 1}]},
                    ],
                    "nextPageToken": "N",
                    "historyId": "200",
                }
            ),
            ok({"historyId": "201"}),
            HttpResponse(404, {"error": {"code": 404}}),
        ]
    )
    c, _, _ = client(tr)
    h1 = await c.list_history("100")
    assert h1.message_ids == ["m1", "m2"] and h1.next_page_token == "N" and h1.history_id == "200"
    assert tr.requests[0]["params"]["historyTypes"] == "messageAdded"
    assert tr.requests[0]["params"]["labelId"] == "INBOX"
    h2 = await c.list_history("100", page_token="N")
    assert h2.message_ids == [] and h2.history_id == "201"
    with pytest.raises(HistoryExpired):
        await c.list_history("1")


async def test_401_invalidates_and_retries_once_then_reauth() -> None:
    tr = FakeTransport([HttpResponse(401, {}), ok({"emailAddress": "e", "historyId": "1"})])
    c, _, tk = client(tr)
    assert (await c.get_profile()).history_id == "1"
    assert tk.invalidated == 1
    assert tr.requests[1]["headers"]["Authorization"] == "Bearer tok2"
    tr = FakeTransport([HttpResponse(401, {}), HttpResponse(401, {})])
    c, _, _ = client(tr)
    with pytest.raises(ReauthRequired):
        await c.get_profile()


async def test_retry_backoff_429_5xx_and_retry_after() -> None:
    tr = FakeTransport(
        [
            HttpResponse(429, {}, {"retry-after": "7"}),
            HttpResponse(503, {}),
            TransportError("TimeoutError"),
            ok({"emailAddress": "e", "historyId": "1"}),
        ]
    )
    c, sl, _ = client(tr)
    assert (await c.get_profile()).email == "e"
    assert len(tr.requests) == 4
    assert sl.delays[0] == 7.0  # Retry-After hurmat qilindi
    assert 0.5 * 2 <= sl.delays[1] <= 0.5 * 2 + 0.5  # exponential + jitter
    assert sl.delays[2] >= 2.0


async def test_rate_limit_403_reason_is_retried() -> None:
    body = {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}
    tr = FakeTransport([HttpResponse(403, body), ok({"emailAddress": "e", "historyId": "1"})])
    c, _, _ = client(tr)
    assert (await c.get_profile()).email == "e"


async def test_exhausted_retries_raise_transient() -> None:
    tr = FakeTransport([HttpResponse(500, {})] * 4)
    c, _, _ = client(tr)
    with pytest.raises(GmailTransientError):
        await c.get_profile()
    tr = FakeTransport([TransportError("ClientError")] * 4)
    c, _, _ = client(tr)
    with pytest.raises(GmailTransientError):
        await c.get_profile()


async def test_api_error_not_retried() -> None:
    tr = FakeTransport([HttpResponse(400, {"error": {}})])
    c, _, _ = client(tr)
    with pytest.raises(GmailApiError):
        await c.get_profile()
    assert len(tr.requests) == 1
    tr = FakeTransport([ok(["not", "dict"])])
    c, _, _ = client(tr)
    with pytest.raises(GmailApiError):
        await c.get_profile()


def raw_msg(mid: str = "m1") -> dict[str, object]:
    return {
        "id": mid,
        "threadId": "t1",
        "labelIds": ["INBOX", "CATEGORY_PROMOTIONS"],
        "snippet": "Salom\x00 dunyo",
        "internalDate": "1764493200000",
        "payload": {
            "headers": [
                {"name": "From", "value": "=?UTF-8?B?QWxpINCv?= <Ali@Example.com>"},
                {"name": "Subject", "value": "=?UTF-8?Q?Hello_=D0=9C=D0=B8=D1=80?="},
                {"name": "List-Unsubscribe", "value": "<mailto:x@y>"},
                {"name": "Precedence", "value": "bulk"},
                {
                    "name": "Authentication-Results",
                    "value": "mx.google.com; dkim=pass header.i=@example.com header.d=example.com",
                },
            ]
        },
    }


async def test_get_metadata_parse_and_404() -> None:
    tr = FakeTransport([ok(raw_msg()), HttpResponse(404, {})])
    c, _, _ = client(tr)
    m = await c.get_metadata("a1")
    assert m is not None
    assert m.sender.endswith("<Ali@Example.com>") and "Ali" in m.sender
    assert m.subject == "Hello Мир"
    assert m.snippet == "Salom dunyo"  # boshqaruv belgisi tozalandi
    assert m.list_unsubscribe and m.bulk and m.auth_pass and not m.list_id
    assert "CATEGORY_PROMOTIONS" in m.labels
    assert m.received_at.year == 2025
    req = tr.requests[0]
    assert req["params"]["format"] == "metadata"  # to'liq tana so'ralmaydi
    assert "Authentication-Results" in req["params"]["metadataHeaders"]
    assert await c.get_metadata("dead") is None


def test_parse_metadata_defensive() -> None:
    assert parse_metadata({}) is None
    m = parse_metadata({"id": "x", "internalDate": "garbage", "payload": {"headers": "bad"}})
    assert m is not None and m.sender == "" and m.received_at.year == 1970


async def test_get_text_plain_html_and_404() -> None:
    plain = {
        "payload": {
            "mimeType": "multipart/alternative",
            "parts": [
                {"mimeType": "text/plain", "body": {"data": b64("Salom\ndunyo")}},
                {"mimeType": "text/html", "body": {"data": b64("<b>ignored</b>")}},
            ],
        }
    }
    html_only = {
        "payload": {
            "mimeType": "text/html",
            "body": {"data": b64("<style>x{}</style><p>Vakansiya <b>Python</b></p>")},
        }
    }
    tr = FakeTransport([ok(plain), ok(html_only), HttpResponse(404, {}), ok({"payload": 5})])
    c, _, _ = client(tr)
    assert await c.get_text("a") == "Salom\ndunyo"
    assert await c.get_text("b") == "Vakansiya Python"
    assert await c.get_text("c") is None
    assert await c.get_text("d") == ""
    assert tr.requests[0]["params"]["format"] == "full"
    assert extract_text({"mimeType": "text/plain", "body": {"data": "!!!"}}) is not None


async def test_unit_limiter_waits_when_over_quota() -> None:
    t = [0.0]
    sl = Sleeps()

    async def fake_sleep(d: float) -> None:
        await sl(d)
        t[0] += d

    lim = UnitLimiter(100, now=lambda: t[0], sleep=fake_sleep)
    await lim.acquire(60)
    await lim.acquire(30)
    assert sl.delays == []
    await lim.acquire(30)  # 120 > 100 -> oynaning birinchi yozuvi chiqquncha kutadi
    assert sl.delays and sum(sl.delays) >= 59.9
    await lim.acquire(500)  # bitta so'rov chegaradan katta bo'lsa ham to'xtab qolmaydi


def test_retry_delay_bounds() -> None:
    rng = random.Random(1)  # noqa: S311
    assert retry_delay(0, None, rng) < 1.1
    assert retry_delay(10, None, rng) == 30.0
    assert retry_delay(0, HttpResponse(429, {}, {"retry-after": "999"})) == 30.0
    assert 0 <= retry_delay(0, HttpResponse(429, {}, {"retry-after": "x"})) <= 1.0


async def test_send_with_retry_single_attempt_raises() -> None:
    tr = FakeTransport([TransportError("x")])
    with pytest.raises(TransportError):
        await send_with_retry(tr, "GET", "u", sleep=Sleeps(), attempts=1)
