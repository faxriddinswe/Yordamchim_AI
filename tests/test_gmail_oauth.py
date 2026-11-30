"""OAuth: faqat gmail.readonly, PKCE, state, invalid_grant, token shifrlanishi."""

from __future__ import annotations

import base64
import hashlib
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from app.core.clock import FixedClock
from app.core.db import session_scope
from app.core.repositories import UserRepository
from app.modules.gmail.accounts import AccountRepository, TokenManager, initial_blob, mask_email
from app.modules.gmail.crypto import TokenCipher
from app.modules.gmail.errors import (
    GmailError,
    NotConnected,
    OAuthFlowError,
    ReauthRequired,
    ScopeNotAllowed,
)
from app.modules.gmail.http import HttpResponse, TransportError
from app.modules.gmail.oauth import (
    READONLY_SCOPE,
    OAuthClient,
    build_auth_url,
    extract_code,
    make_pkce,
    validate_scopes,
)
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.gmail_helpers import FakeTransport, Sleeps, ok, token_ok

KEY = Fernet.generate_key().decode()


def oauth(transport: FakeTransport, clock: FixedClock) -> OAuthClient:
    return OAuthClient(transport, "cid", "csecret", clock, sleep=Sleeps())


def test_validate_scopes_only_readonly() -> None:
    assert validate_scopes([READONLY_SCOPE]) == {READONLY_SCOPE}
    for bad in (
        [],
        ["https://www.googleapis.com/auth/gmail.modify"],
        ["https://mail.google.com/"],
        [READONLY_SCOPE, "https://www.googleapis.com/auth/gmail.send"],
        [READONLY_SCOPE, "openid"],
    ):
        with pytest.raises(ScopeNotAllowed):
            validate_scopes(bad)


def test_auth_url_readonly_pkce() -> None:
    verifier, challenge = make_pkce()
    assert 43 <= len(verifier) <= 128
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    assert challenge == expected
    url = build_auth_url(
        client_id="cid", redirect_uri="http://127.0.0.1:8765", state="st", code_challenge=challenge
    )
    q = parse_qs(urlparse(url).query)
    assert q["scope"] == [READONLY_SCOPE]
    assert q["code_challenge_method"] == ["S256"]
    assert q["response_type"] == ["code"]
    assert q["redirect_uri"] == ["http://127.0.0.1:8765"]
    with pytest.raises(ScopeNotAllowed):
        build_auth_url(
            client_id="c",
            redirect_uri="r",
            state="s",
            code_challenge="x",
            scope="https://www.googleapis.com/auth/gmail.modify",
        )


def test_extract_code_variants() -> None:
    assert extract_code("http://127.0.0.1:8765/?state=S&code=4%2FABC&scope=x", "S") == "4/ABC"
    assert extract_code("code=XYZ&state=S", "S") == "XYZ"
    for bad in (
        "http://127.0.0.1:8765/?state=OTHER&code=1",  # state mos emas
        "http://127.0.0.1:8765/?state=S",  # kod yo'q
        "http://127.0.0.1:8765/?error=access_denied&state=S",
        "",
        "x" * 3000,
    ):
        with pytest.raises(OAuthFlowError):
            extract_code(bad, "S")


async def test_exchange_ok(clock: FixedClock) -> None:
    tr = FakeTransport([token_ok()])
    ts = await oauth(tr, clock).exchange_code("CODE", "VERIF", "http://127.0.0.1:1")
    assert ts.refresh_token == "1//REFRESH-SECRET"
    assert ts.scopes == {READONLY_SCOPE}
    assert ts.expires_at == clock.now_utc() + timedelta(seconds=3599)
    form = tr.requests[0]["form"]
    assert form["code_verifier"] == "VERIF"
    assert form["grant_type"] == "authorization_code"
    assert "ya29" not in repr(ts) and "REFRESH-SECRET" not in repr(ts)  # repr'da token yo'q


async def test_exchange_rejects_extra_scope_and_revokes(clock: FixedClock) -> None:
    tr = FakeTransport(
        [token_ok(scope=f"{READONLY_SCOPE} https://www.googleapis.com/auth/gmail.send"), ok({})]
    )
    with pytest.raises(ScopeNotAllowed):
        await oauth(tr, clock).exchange_code("C", "V", "r")
    assert tr.requests[1]["url"].endswith("/revoke")  # qabul qilinmagan token bekor qilindi
    assert tr.requests[1]["form"] == {"token": "1//REFRESH-SECRET"}


async def test_exchange_errors(clock: FixedClock) -> None:
    tr = FakeTransport([HttpResponse(400, {"error": "invalid_grant"})])
    with pytest.raises(OAuthFlowError) as ei:
        await oauth(tr, clock).exchange_code("C", "V", "r")
    assert ei.value.code == "gmail_oauth_invalid_grant"
    tr = FakeTransport([token_ok(refresh=False)])
    with pytest.raises(OAuthFlowError):
        await oauth(tr, clock).exchange_code("C", "V", "r")
    tr = FakeTransport([TransportError("x")] * 4)
    with pytest.raises(OAuthFlowError):
        await oauth(tr, clock).exchange_code("C", "V", "r")


async def test_refresh_invalid_grant_is_reauth(clock: FixedClock) -> None:
    tr = FakeTransport(
        [HttpResponse(400, {"error": "invalid_grant", "error_description": "Token expired"})]
    )
    with pytest.raises(ReauthRequired):
        await oauth(tr, clock).refresh("rt")
    tr = FakeTransport([HttpResponse(500, None)] * 4)
    with pytest.raises(OAuthFlowError):
        await oauth(tr, clock).refresh("rt")


async def test_revoke_best_effort(clock: FixedClock) -> None:
    assert await oauth(FakeTransport([ok({})]), clock).revoke("t") is True
    assert await oauth(FakeTransport([HttpResponse(400, {})]), clock).revoke("t") is False
    assert await oauth(FakeTransport([TransportError("x")] * 4), clock).revoke("t") is False


# ---- shifrlash ----


def test_cipher_roundtrip_and_no_plaintext() -> None:
    c = TokenCipher(KEY)
    blob = c.encrypt_json({"refresh_token": "1//SECRET", "access_token": "ya29.X"})
    assert "SECRET" not in blob and "ya29" not in blob
    assert c.decrypt_json(blob)["refresh_token"] == "1//SECRET"


def test_cipher_wrong_key_and_rotation() -> None:
    old = Fernet.generate_key().decode()
    blob_old = TokenCipher(old).encrypt_json({"refresh_token": "r"})
    with pytest.raises(GmailError) as ei:
        TokenCipher(KEY).decrypt_json(blob_old)
    assert ei.value.code == "gmail_token_undecryptable"
    assert blob_old not in str(ei.value)  # xabarda shifrlangan matn ham yo'q
    multi = TokenCipher(KEY, extra_keys=[old])
    assert multi.decrypt_json(blob_old)["refresh_token"] == "r"
    rotated = multi.rotate(blob_old)
    assert TokenCipher(KEY).decrypt_json(rotated)["refresh_token"] == "r"  # yangi kalit yetarli
    with pytest.raises(GmailError):
        multi.decrypt_json("not-a-token")
    with pytest.raises(GmailError):
        multi.rotate("not-a-token")
    with pytest.raises(GmailError):
        TokenCipher(KEY).decrypt_json(Fernet(KEY.encode()).encrypt(b"[1,2]").decode())


async def make_user(factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> int:
    async with session_scope(factory) as s:
        return (await UserRepository(s, clock).ensure(42, tz="Asia/Tashkent", locale="uz")).id


async def test_db_has_no_plaintext_token(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    uid = await make_user(session_factory, clock)
    cipher = TokenCipher(KEY)
    ts = await oauth(FakeTransport([token_ok()]), clock).exchange_code("C", "V", "r")
    repo = AccountRepository(session_factory, clock)
    await repo.save_connected(
        uid,
        email_masked=mask_email("owner@gmail.com"),
        token_encrypted=initial_blob(cipher, ts),
        access_expires_at=ts.expires_at,
    )
    async with session_factory() as s:
        rows = (await s.execute(text("select * from gmail_accounts"))).all()
        dump = " ".join(str(v) for r in rows for v in r)
    assert "REFRESH-SECRET" not in dump and "ya29.ACCESS" not in dump
    assert "owner@gmail.com" not in dump and "ow***@gmail.com" in dump
    row = await repo.get(uid)
    assert row is not None
    assert row.scopes == READONLY_SCOPE and row.status == "connected"
    assert cipher.decrypt_json(row.token_encrypted)["refresh_token"] == "1//REFRESH-SECRET"
    with pytest.raises(ValueError, match="refresh token"):
        initial_blob(
            cipher, await oauth(FakeTransport([token_ok(refresh=False)]), clock).refresh("x")
        )


async def test_token_manager_refresh_and_cache(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    uid = await make_user(session_factory, clock)
    cipher = TokenCipher(KEY)
    repo = AccountRepository(session_factory, clock)
    tr = FakeTransport([token_ok()])
    ts = await oauth(tr, clock).exchange_code("C", "V", "r")
    await repo.save_connected(
        uid,
        email_masked=None,
        token_encrypted=initial_blob(cipher, ts),
        access_expires_at=ts.expires_at,
    )
    tr2 = FakeTransport(
        [ok({"access_token": "ya29.NEW", "expires_in": 3600, "scope": READONLY_SCOPE})]
    )
    mgr = TokenManager(uid, repo, cipher, oauth(tr2, clock), clock)
    assert await mgr.get() == "ya29.ACCESS"  # hali yaroqli: tarmoq yo'q
    assert tr2.requests == []
    clock.advance(timedelta(hours=2))  # access tugadi
    assert await mgr.get() == "ya29.NEW"
    assert tr2.requests[0]["form"]["refresh_token"] == "1//REFRESH-SECRET"
    row = await repo.get(uid)
    assert row is not None
    blob = cipher.decrypt_json(row.token_encrypted)
    assert blob["refresh_token"] == "1//REFRESH-SECRET" and blob["access_token"] == "ya29.NEW"
    assert await mgr.get() == "ya29.NEW"
    await mgr.invalidate()
    tr2.responses.append(
        ok({"access_token": "ya29.N2", "expires_in": 3600, "scope": READONLY_SCOPE})
    )
    assert await mgr.get() == "ya29.N2"
    assert await mgr.refresh_token_value() == "1//REFRESH-SECRET"


async def test_token_manager_invalid_grant_and_not_connected(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    uid = await make_user(session_factory, clock)
    cipher = TokenCipher(KEY)
    repo = AccountRepository(session_factory, clock)
    tr = FakeTransport([HttpResponse(400, {"error": "invalid_grant"})])
    mgr = TokenManager(uid, repo, cipher, oauth(tr, clock), clock)
    with pytest.raises(NotConnected):
        await mgr.get()
    with pytest.raises(NotConnected):
        await mgr.refresh_token_value()
    blob = cipher.encrypt_json({"refresh_token": "rt", "access_token": "old"})
    await repo.save_connected(
        uid, email_masked=None, token_encrypted=blob, access_expires_at=clock.now_utc()
    )
    with pytest.raises(ReauthRequired):
        await mgr.get()
    assert await repo.set_status(uid, "reauth_required", "invalid_grant") is True
    assert await repo.set_status(uid, "reauth_required", "invalid_grant") is False  # o'tish yo'q
    assert await repo.set_status(999, "reauth_required", None) is False
    assert await repo.delete(uid) == 1


def test_mask_email() -> None:
    assert mask_email("abcdef@gmail.com") == "ab***@gmail.com"
    assert mask_email("nonsense") == "***"
