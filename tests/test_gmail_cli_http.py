"""AiohttpTransport (mahalliy aiohttp server bilan) va CLI (auth/status/disconnect)."""

from __future__ import annotations

import asyncio
import webbrowser
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from aiohttp import web
from alembic import command
from app.core.migrate import alembic_config
from app.modules.gmail import cli
from app.modules.gmail.crypto import TokenCipher
from app.modules.gmail.http import AiohttpTransport, TransportError
from app.modules.gmail.oauth import OAuthClient
from app.modules.gmail.service import GmailService, derive_hash_salt
from cryptography.fernet import Fernet

from tests.conftest import VALID_KEY
from tests.gmail_helpers import FakeGmailClient, FakeTransport, settings, token_ok


@pytest.fixture
async def server() -> AsyncIterator[str]:
    app = web.Application()

    async def ok_json(req: web.Request) -> web.Response:
        return web.json_response({"q": dict(req.query), "ua": req.headers.get("User-Agent", "")})

    async def form(req: web.Request) -> web.Response:
        return web.json_response(dict(await req.post()))

    async def text(_req: web.Request) -> web.Response:
        return web.Response(text="not json", headers={"Retry-After": "3"}, status=429)

    async def huge(_req: web.Request) -> web.Response:
        return web.Response(body=b"x" * (5 * 1024 * 1024))

    app.router.add_get("/ok", ok_json)
    app.router.add_post("/form", form)
    app.router.add_get("/text", text)
    app.router.add_get("/huge", huge)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    yield f"http://127.0.0.1:{port}"
    await runner.cleanup()


async def test_aiohttp_transport(server: str) -> None:
    t = AiohttpTransport()
    try:
        r = await t.request("GET", f"{server}/ok", params={"a": "1"})
        assert r.status == 200 and r.data["q"] == {"a": "1"} and "yordamchim" in r.data["ua"]
        r = await t.request("POST", f"{server}/form", form={"k": "v"})
        assert r.data == {"k": "v"}
        r = await t.request("GET", f"{server}/text")
        assert r.status == 429 and r.data is None and r.headers["retry-after"] == "3"
        with pytest.raises(TransportError):
            await t.request("GET", f"{server}/huge")
        with pytest.raises(TransportError) as ei:
            await t.request("GET", "http://127.0.0.1:1/x")  # ulanib bo'lmaydi
        assert "127.0.0.1" not in str(ei.value)  # xabarda URL yo'q
    finally:
        await t.close()
    await t.close()  # takroriy close xavfsiz


@pytest.fixture
def cli_env(
    valid_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, str]:
    command.upgrade(alembic_config(valid_env["DATABASE_URL"]), "head")
    monkeypatch.setenv("GMAIL_ENABLED", "true")
    monkeypatch.setenv("GMAIL_CLIENT_ID", "cid")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "csec")
    return valid_env


def test_cli_status_disconnect_when_not_connected(
    cli_env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["status"]) == 0
    assert "ulanmagan" in capsys.readouterr().out
    assert cli.main(["disconnect"]) == 0
    assert "ulanmagan edi" in capsys.readouterr().out


def test_cli_auth_loopback_end_to_end(
    cli_env: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Brauzer o'rniga fake: auth URL dagi state bilan loopback'ga so'rov yuboradi."""
    tr = FakeTransport([token_ok()])
    gm = FakeGmailClient()

    def fake_build(app_settings, gs, factory, clock, **_kw):  # type: ignore[no-untyped-def]
        return GmailService(
            settings(),
            factory,
            clock,
            TokenCipher(VALID_KEY),
            OAuthClient(tr, "cid", "csec", clock),
            client_factory=lambda _t: gm,
            hash_salt=derive_hash_salt(VALID_KEY),
        )

    monkeypatch.setattr(cli, "build_gmail_service", fake_build)

    def fake_browser(url: str) -> bool:
        from urllib.parse import parse_qs, urlparse

        q = parse_qs(urlparse(url).query)
        redirect = q["redirect_uri"][0]
        port = int(redirect.rsplit(":", 1)[1])

        async def hit() -> None:
            _, w = await asyncio.open_connection("127.0.0.1", port)
            w.write(f"GET /?state={q['state'][0]}&code=4%2FX HTTP/1.1\r\n\r\n".encode())
            await w.drain()
            w.close()

        loop = asyncio.get_event_loop()
        loop.create_task(hit())  # noqa: RUF006
        return True

    monkeypatch.setattr(webbrowser, "open", fake_browser)
    assert cli.main(["auth"]) == 0
    out = capsys.readouterr().out
    assert "gmail.readonly" in out and "ulangan" in out
    assert "REFRESH-SECRET" not in out and "ya29" not in out  # token ekranga chiqmaydi
    assert tr.requests[0]["form"]["code"] == "4/X"


def test_cli_auth_error_exit_code(
    cli_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_build(app_settings, gs, factory, clock, **_kw):  # type: ignore[no-untyped-def]
        return GmailService(
            settings(),
            factory,
            clock,
            TokenCipher(Fernet.generate_key().decode()),
            OAuthClient(FakeTransport([]), "cid", "csec", clock),
            client_factory=lambda _t: FakeGmailClient(),
        )

    monkeypatch.setattr(cli, "build_gmail_service", fake_build)

    def fake_browser(url: str) -> bool:
        from urllib.parse import parse_qs, urlparse

        q = parse_qs(urlparse(url).query)
        port = int(q["redirect_uri"][0].rsplit(":", 1)[1])

        async def hit() -> None:
            _, w = await asyncio.open_connection("127.0.0.1", port)
            w.write(b"GET /?error=access_denied&state=x HTTP/1.1\r\n\r\n")
            await w.drain()
            w.close()

        asyncio.get_event_loop().create_task(hit())
        return True

    monkeypatch.setattr(webbrowser, "open", fake_browser)
    assert cli.main(["auth"]) == 1
    assert "gmail_oauth_denied" in capsys.readouterr().err
