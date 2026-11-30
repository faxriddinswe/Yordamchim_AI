"""Faza 3-4 xavfsizlik sharhi tuzatishlari: P34-M1/M2/M3, L1-L8 (soxta qiymatlar)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import timedelta

import pytest
from app.core.clock import FixedClock
from app.core.logging import clear_secrets, redact_text, register_secrets
from app.core.wipe import WipeRegistry
from app.modules.gmail.accounts import AccountRepository
from app.modules.gmail.client import auth_aligned, parse_metadata
from app.modules.gmail.config import DEFAULT_JOB_SENDERS, GmailSettings
from app.modules.gmail.crypto import TokenCipher
from app.modules.gmail.errors import GmailApiError, GmailError
from app.modules.gmail.filters import SensitiveFilter
from app.modules.gmail.sections import ImportantEmailsSection
from app.modules.gmail.text import clean_summary, strip_urls
from app.modules.gmail.texts import short_sender
from app.modules.gmail.wipe import register_repository_wipe
from app.modules.reports.providers import ReportContext
from cryptography.fernet import Fernet
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.gmail_helpers import T0, FakeTransport, meta, ok, settings, token_ok, user_ctx
from tests.test_gmail_pipeline import make_rig


@pytest.fixture(autouse=True)
def _reset_secrets() -> Iterator[None]:
    yield
    clear_secrets()


# ---------------- M1: bo'sh env standartni o'chirmaydi ----------------


def test_empty_sensitive_senders_keeps_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GMAIL_SENSITIVE_SENDERS", "")
    monkeypatch.setenv("GMAIL_JOB_SENDERS", "")
    monkeypatch.setenv("GMAIL_IMPORTANT_KEYWORDS", "")
    s = GmailSettings(_env_file=None)
    assert s.job_senders == DEFAULT_JOB_SENDERS and "interview" in s.important_keywords
    sf = SensitiveFilter(s)
    m = meta("a1", sender="Kapital <noreply@kapitalbank.uz>", subject="Salom", snippet="matn")
    assert sf.check(m).sensitive


def test_extra_sensitive_senders_are_added() -> None:
    sf = SensitiveFilter(settings(sensitive_senders="mybank.example"))
    assert sf.check(meta("a1", sender="a@mybank.example")).sensitive
    assert sf.check(meta("a2", sender="a@kapitalbank.uz")).sensitive


# ---------------- M2: URL/domen/mention tozalash ----------------


@pytest.mark.parametrize(
    "raw",
    [
        "see evil.com/login now",
        "join t.me/evilbot please",
        "ping @evilbot please",
        "go ｈｔｔｐｓ://evil.example/x now",
        "visit xn--80ak6aa92e.com today",
        "HTTPS://EVIL.EXAMPLE/a now",
    ],
)
def test_strip_urls_removes_links_and_mentions(raw: str) -> None:
    out = strip_urls(raw)
    for bad in ("evil", "xn--", "http", "@", "t.me", ".com"):
        assert bad not in out.lower(), (raw, out)


def test_clean_summary_and_plain_text_survive() -> None:
    assert (
        clean_summary("Ertaga soat 10 da uchrashuv, evil.com/x") == "Ertaga soat 10 da uchrashuv,"
    )
    assert strip_urls("Salom dunyo") == "Salom dunyo"


# ---------------- M3: autentifikatsiya, push yo'q, digest belgisi ----------------


def _raw(headers: list[tuple[str, str]], mid: str = "a1") -> dict[str, object]:
    return {
        "id": mid,
        "internalDate": "1764493200000",
        "payload": {"headers": [{"name": n, "value": v} for n, v in headers]},
    }


def test_auth_requires_google_authserv_and_from_alignment() -> None:
    frm = "Bank <noreply@bank.example>"
    good = "mx.google.com; dkim=pass header.i=@bank.example header.d=bank.example"
    assert auth_aligned([good], frm)
    assert auth_aligned(["mx.google.com; dmarc=pass (p=REJECT) header.from=bank.example"], frm)
    assert auth_aligned(["mx.google.com; spf=pass smtp.mailfrom=mail.bank.example"], frm)
    # hujumchining o'z domeni dkim=pass beradi, lekin From bilan mos emas
    evil = "mx.google.com; dkim=pass header.d=evil.example"
    assert not auth_aligned([evil], frm)
    # boshqa authserv-id (soxta sarlavha)
    assert not auth_aligned(["evil.example; dkim=pass header.d=bank.example"], frm)
    assert not auth_aligned(["mx.google.com; dkim=fail header.d=bank.example"], frm)
    assert not auth_aligned([], frm) and not auth_aligned([good], "no address")
    # birinchi sarlavha soxta, ikkinchisi Gmail'niki
    assert auth_aligned(["evil.example; dkim=pass header.d=bank.example", good], frm)


def test_parse_metadata_uses_alignment() -> None:
    hdr = [
        ("From", "A <a@bank.example>"),
        ("Authentication-Results", "mx.google.com; dkim=pass header.d=evil.example"),
    ]
    assert parse_metadata(_raw(hdr)).auth_pass is False  # type: ignore[union-attr]
    hdr[1] = ("Authentication-Results", "mx.google.com; dkim=pass header.d=bank.example")
    assert parse_metadata(_raw(hdr)).auth_pass is True  # type: ignore[union-attr]


async def test_unauthenticated_important_no_push_and_marked_in_digest(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    r = await make_rig(session_factory, clock)
    r.gm.add(meta("0"))
    await r.sync()
    r.service._classifier._enabled = False  # qoidaviy fallback: 'interview' -> important
    r.gm.add(meta("a1", sender="Ali <ali@x.uz>", subject="Interview taklifi", auth_pass=True))
    r.gm.add(
        meta(
            "a2",
            sender="Kapital Xavfsizlik <x@evil.example>",
            subject="Interview shoshilinch",
            auth_pass=False,
        )
    )
    await r.sync()
    pushed = "\n".join(str(x) for x in r.sender.sent)
    assert "Ali (x[.]uz)" in pushed and "evil" not in pushed
    sec = await ImportantEmailsSection(r.service).build(
        ReportContext.build(user_ctx(r.uid), "morning", clock.now_utc())
    )
    assert sec is not None
    lines = "\n".join(sec.lines)
    assert "tasdiqlanmagan jo'natuvchi" in lines and "evil[.]example" in lines
    ali_line = next(x for x in sec.lines if "Ali (x[.]uz)" in x)
    assert "tasdiqlanmagan" not in ali_line


def test_short_sender_shows_defanged_domain() -> None:
    assert short_sender("Kapitalbank <x@evil.example>") == "Kapitalbank (evil[.]example)"
    assert "t.me" not in short_sender("t.me/evil <x@a.example>")


# ---------------- L1/L2: read_body, message_id ----------------


async def test_read_body_truncated_and_checked(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    r = await make_rig(session_factory, clock)
    r.gm.add(meta("a1", sender="hh.uz <n@hh.uz>", subject="Vakansiya"))
    r.gm.bodies["a1"] = "Python " * 2000
    body = await r.service.read_body(user_ctx(r.uid), "a1")
    assert body is not None and len(body) == 5000
    r.gm.bodies["a1"] = "x" * 6000 + " Kod: 123456"  # 5000 dan keyingi qism qaytarilmaydi
    body2 = await r.service.read_body(user_ctx(r.uid), "a1")
    assert body2 is not None and "123456" not in body2
    r.gm.bodies["a1"] = "Vakansiya. Kod: 123456"
    assert await r.service.read_body(user_ctx(r.uid), "a1") is None


async def test_message_id_validated_before_url() -> None:
    from app.modules.gmail.client import HttpGmailClient

    class Tok:
        async def get(self) -> str:
            return "t"

        async def invalidate(self) -> None: ...

    tr = FakeTransport([ok({})])
    c = HttpGmailClient(tr, Tok())
    for bad in ("../settings/filters", "A1", "a/b", "", "zz"):
        with pytest.raises(GmailApiError):
            await c.get_metadata(bad)
        with pytest.raises(GmailApiError):
            await c.get_text(bad)
    assert tr.requests == []


# ---------------- L4: kalit rotatsiyasi ----------------


async def test_key_rotation_and_undecryptable_to_reauth(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    r = await make_rig(session_factory, clock)
    accounts = AccountRepository(session_factory, clock)
    old_key = Fernet.generate_key().decode()
    old = TokenCipher(old_key)
    await accounts.save_connected(
        r.uid,
        email_masked=None,
        token_encrypted=old.encrypt_json({"refresh_token": "r", "access_token": "a"}),
        access_expires_at=clock.now_utc() + timedelta(hours=1),
    )
    # joriy kalit (rig) eski bilan shifrlangan tokenni o'qiy olmaydi -> reauth
    assert await r.service.rotate_token_keys(r.uid) is False
    row = await accounts.get(r.uid)
    assert row is not None and row.status == "reauth_required"
    assert r.alerts.sent  # egasiga 'qayta ulang'
    # eski kalit ro'yxatda bo'lsa: qayta shifrlanadi
    new_key = Fernet.generate_key().decode()
    cipher = TokenCipher(new_key, [old_key])
    r.service._cipher = cipher
    await accounts.save_connected(
        r.uid,
        email_masked=None,
        token_encrypted=old.encrypt_json({"refresh_token": "r", "access_token": "a"}),
        access_expires_at=clock.now_utc() + timedelta(hours=1),
    )
    assert await r.service.rotate_token_keys(r.uid) is True
    row = await accounts.get(r.uid)
    assert row is not None and not TokenCipher(new_key).needs_rotation(row.token_encrypted)
    assert TokenCipher(new_key).decrypt_json(row.token_encrypted)["refresh_token"] == "r"
    assert await r.service.rotate_token_keys(r.uid) is False  # allaqachon joriy kalitda


async def test_sync_with_undecryptable_token_marks_reauth(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    r = await make_rig(session_factory, clock)
    r.service._client_factory = lambda _t: _Boom()  # type: ignore[assignment,return-value]
    res = await r.sync()
    assert res is None
    row = await AccountRepository(session_factory, clock).get(r.uid)
    assert row is not None and row.status == "reauth_required"


class _Boom:
    async def get_profile(self) -> object:
        raise GmailError("x", code="gmail_token_undecryptable")

    async def list_messages(self, **_: object) -> object:
        raise GmailError("x", code="gmail_token_undecryptable")


# ---------------- L5/L6: log redaction ----------------


def test_redaction_oauth_code_and_registered_secret() -> None:
    out = redact_text("GET http://127.0.0.1:8765/?code=4/0Afake_code&state=abcDEF123 ok")
    assert "4/0Afake" not in out and "abcDEF123" not in out
    register_secrets(["old-style-client-secret-value"])
    assert "old-style" not in redact_text("secret old-style-client-secret-value here")


def test_build_gmail_service_registers_client_secret(
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    valid_env: dict[str, str],
) -> None:
    from app.core.config import Settings
    from app.modules.gmail.wiring import build_gmail_service

    core = Settings(_env_file=None)
    gs = settings(client_secret="client-secret-" + "fake-value-123")
    build_gmail_service(core, gs, session_factory, clock, llm=None, notifier=None, alerts=None)
    assert "client-secret-" not in redact_text("x client-secret-fake-value-123 y")


# ---------------- L7: qayta ulashda eski token bekor qilinadi ----------------


async def test_reconnect_revokes_old_refresh_when_enabled(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    tr = FakeTransport([token_ok(), ok({})])
    r = await make_rig(session_factory, clock, transport=tr, revoke_old_on_reconnect=True)
    ctx = user_ctx(r.uid)
    start = await r.service.begin_connect(ctx)
    from urllib.parse import parse_qs, urlparse

    st = parse_qs(urlparse(start.url).query)["state"][0]
    await r.service.finish_connect(ctx, f"http://127.0.0.1:8765/?code=C&state={st}")
    assert tr.requests[-1]["url"].endswith("/revoke")
    assert tr.requests[-1]["form"] == {"token": "r"}  # rig'dagi eski refresh token


async def test_reconnect_does_not_revoke_by_default(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    tr = FakeTransport([token_ok()])
    r = await make_rig(session_factory, clock, transport=tr)
    ctx = user_ctx(r.uid)
    start = await r.service.begin_connect(ctx)
    from urllib.parse import parse_qs, urlparse

    st = parse_qs(urlparse(start.url).query)["state"][0]
    await r.service.finish_connect(ctx, f"http://127.0.0.1:8765/?code=C&state={st}")
    assert len(tr.requests) == 1


# ---------------- L8: wipe ----------------


async def test_wipe_clears_items_and_email_llm_cache_without_service(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    r = await make_rig(session_factory, clock)
    r.gm.add(meta("0"))
    r.gm.add(meta("a1", subject="Dars jadvali", snippet="ertaga"))
    await r.sync()
    async with session_factory() as s:
        assert (
            await s.execute(
                text("select count(*) from llm_cache where task='email_classify_summarize'")
            )
        ).scalar_one() > 0
        await s.execute(
            text(
                "insert into llm_cache(key, task, prompt_version, model, response, hits, "
                "created_at, expires_at) "
                "values ('k2','finance_parse','v1','m','{}',0,:t,:t)"
            ),
            {"t": T0},
        )
        await s.commit()
    reg = WipeRegistry()
    register_repository_wipe(reg, session_factory)  # servis YO'Q (Gmail o'chiq)
    rep = await reg.wipe(r.uid, only=["gmail"])
    assert rep.ok and rep.deleted["gmail"] >= 1
    async with session_factory() as s:
        from app.modules.gmail.models import EmailItem

        assert (await s.execute(select(EmailItem))).first() is None
        left = (await s.execute(text("select task from llm_cache"))).scalars().all()
    assert "email_classify_summarize" not in left and "finance_parse" in left
    # akkaunt (token) qoladi
    assert await AccountRepository(session_factory, clock).get(r.uid) is not None


def test_logging_import_ok() -> None:
    assert logging.getLogger("x")
