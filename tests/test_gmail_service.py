"""Ulash oqimi (Telegram havola+manzil), jobs/wiring, CLI loopback, LLM sxema (N-5), migratsiya."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from alembic import command
from app.core.clock import FixedClock
from app.core.config import load_settings
from app.core.errors import ConfigError
from app.core.migrate import alembic_config
from app.llm.schemas.tasks import EmailBatchInput, EmailBatchOutput, EmailItemIn
from app.llm.types import TaskName
from app.modules.gmail.accounts import AccountRepository
from app.modules.gmail.cli import wait_for_redirect
from app.modules.gmail.config import GmailSettings, load_gmail_settings, split_list
from app.modules.gmail.errors import OAuthFlowError, ScopeNotAllowed
from app.modules.gmail.jobs import SYNC_KIND, ensure_gmail_jobs, register_gmail_jobs
from app.modules.gmail.oauth import READONLY_SCOPE
from app.modules.gmail.wiring import attach_gmail
from app.modules.reports.providers import ReportBuilder
from app.scheduler.maintenance import Maintenance
from app.scheduler.registry import JobContext, JobRegistry
from app.scheduler.repository import JobRepository
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.gmail_helpers import T0, FakeTransport, meta, ok, settings, token_ok, user_ctx
from tests.llm_helpers import make_env
from tests.test_gmail_pipeline import make_rig

# ---------------- ulash oqimi ----------------


async def test_connect_flow_via_telegram(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    tr = FakeTransport([token_ok()])
    r = await make_rig(session_factory, clock, transport=tr)
    await AccountRepository(session_factory, clock).delete(r.uid)
    ctx = user_ctx(r.uid)
    start = await r.service.begin_connect(ctx)
    q = parse_qs(urlparse(start.url).query)
    assert q["scope"] == [READONLY_SCOPE] and q["code_challenge_method"] == ["S256"]
    assert start.url in start.instructions and "/gmail code" in start.instructions
    pasted = f"http://127.0.0.1:8765/?state={q['state'][0]}&code=4%2FCODE&scope=x"
    status = await r.service.finish_connect(ctx, pasted)
    assert status.connected and status.state == "connected"
    assert status.email_masked == "ow***@gmail.com"  # FakeGmailClient profili
    form = tr.requests[0]["form"]
    assert form["code"] == "4/CODE" and form["redirect_uri"] == "http://127.0.0.1:8765"
    assert len(form["code_verifier"]) >= 43
    # bir martalik: ikkinchi marta ishlamaydi
    with pytest.raises(OAuthFlowError):
        await r.service.finish_connect(ctx, pasted)
    row = await AccountRepository(session_factory, clock).get(r.uid)
    assert row is not None and row.scopes == READONLY_SCOPE
    assert "REFRESH-SECRET" not in row.token_encrypted


async def test_connect_wrong_state_expired_and_scope(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    r = await make_rig(session_factory, clock, transport=FakeTransport())
    ctx = user_ctx(r.uid)
    with pytest.raises(OAuthFlowError):  # begin_connect chaqirilmagan
        await r.service.finish_connect(ctx, "code=1&state=2")
    start = await r.service.begin_connect(ctx)
    state = parse_qs(urlparse(start.url).query)["state"][0]
    with pytest.raises(OAuthFlowError):
        await r.service.finish_connect(ctx, "code=1&state=WRONG")
    # kengaytirilgan scope: rad + revoke
    tr = FakeTransport([token_ok(scope=f"{READONLY_SCOPE} https://mail.google.com/"), ok({})])
    r.service._oauth._t = tr
    r.service._pending[ctx.user_id].state = state
    with pytest.raises(ScopeNotAllowed):
        await r.service.finish_connect(ctx, f"code=1&state={state}")
    assert tr.requests[1]["url"].endswith("/revoke")
    # muddati o'tgan
    await r.service.begin_connect(ctx)
    clock.advance(timedelta(minutes=11))
    with pytest.raises(OAuthFlowError):
        await r.service.finish_connect(ctx, "code=1&state=x")


# ---------------- jobs / wiring ----------------


async def test_job_handler_and_ensure_idempotent(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    clock.set(T0)
    r = await make_rig(session_factory, clock)
    r.gm.add(meta("m0", subject="Interview"))
    reg = JobRegistry()
    register_gmail_jobs(reg, r.service, {r.uid: 42})
    spec = reg.get(SYNC_KIND)
    assert spec is not None and spec.concurrency == 1
    await spec.handler(JobContext(1, r.uid, SYNC_KIND, "", T0, T0, 1))
    assert "m0" in await r.items()
    jobs = JobRepository(session_factory)
    ctx = user_ctx(r.uid)
    a = await ensure_gmail_jobs(jobs, clock, ctx, 600)
    b = await ensure_gmail_jobs(jobs, clock, ctx, 600)
    assert a == b
    job = await jobs.get(r.uid, SYNC_KIND)
    assert job is not None and job.interval_seconds == 600


async def test_attach_gmail_disabled_and_enabled(
    session_factory: async_sessionmaker[AsyncSession],
    clock: FixedClock,
    valid_env: dict[str, str],
) -> None:
    clock.set(T0)
    app_settings = load_settings()
    env = await make_env(
        session_factory, clock, __import__("tests.gmail_helpers", fromlist=["x"]).fake_provider()
    )
    ctx = user_ctx(env.user_id)

    class N:
        async def send_text(self, telegram_user_id: int, text: str) -> int | None:
            return 1

    class A:
        async def notify_owner(self, key: str, message: str, *, force: bool = False) -> bool:
            return True

    reg, builder, maint = JobRegistry(), ReportBuilder(), Maintenance()
    jobs = JobRepository(session_factory)
    common = {
        "llm": env.service,
        "notifier": N(),
        "alerts": A(),
        "registry": reg,
        "jobs": jobs,
        "builder": builder,
        "maintenance": maint,
    }
    off = await attach_gmail(
        app_settings,
        session_factory,
        clock,
        ctx,
        gmail_settings=GmailSettings(_env_file=None),
        **common,  # type: ignore[arg-type]
    )
    assert off is None and reg.kinds == [] and builder.keys == []
    on = await attach_gmail(
        app_settings,
        session_factory,
        clock,
        ctx,
        gmail_settings=settings(),
        **common,  # type: ignore[arg-type]
    )
    assert on is not None
    assert reg.kinds == [SYNC_KIND] and builder.keys == ["gmail_important"]
    assert "gmail_items" in maint.names
    assert await jobs.get(ctx.user_id, SYNC_KIND) is not None
    await on.close()


def test_settings_lists_and_client_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert split_list(" A.com, b@c.d ,,") == ("a.com", "b@c.d")
    f = tmp_path / "client.json"
    f.write_text(json.dumps({"installed": {"client_id": "id1", "client_secret": "sec1"}}))
    gs = GmailSettings(_env_file=None, client_file=str(f))
    assert gs.client_credentials() == ("id1", "sec1")
    assert "sec1" not in repr(gs)
    gs2 = GmailSettings(_env_file=None, client_file=str(tmp_path / "no.json"))
    with pytest.raises(ConfigError):
        gs2.client_credentials()
    (tmp_path / "bad.json").write_text("{not json")
    with pytest.raises(ConfigError):
        GmailSettings(_env_file=None, client_file=str(tmp_path / "bad.json")).client_credentials()
    monkeypatch.setenv("GMAIL_ENABLED", "true")
    monkeypatch.setenv("GMAIL_CLIENT_ID", "cid")
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", "csec")
    loaded = load_gmail_settings()
    assert loaded.enabled and loaded.client_credentials() == ("cid", "csec")
    monkeypatch.setenv("GMAIL_SYNC_INTERVAL_SECONDS", "5")
    with pytest.raises(ConfigError):
        load_gmail_settings()


# ---------------- CLI loopback ----------------


async def test_cli_loopback_receives_redirect() -> None:
    server, fut = await wait_for_redirect(0)
    port = server.sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"GET /?state=S&code=C HTTP/1.1\r\nHost: x\r\n\r\n")
    await writer.drain()
    resp = await reader.read(200)
    writer.close()
    server.close()
    assert b"200 OK" in resp
    assert await asyncio.wait_for(fut, 2) == "/?state=S&code=C"


# ---------------- N-5: LLM sxema ----------------


def test_email_schema_requires_sensitive_flag() -> None:
    with pytest.raises(ValidationError):  # maydon MAJBURIY (default yo'q)
        EmailItemIn(id="0", sender="a@b", subject="s", snippet="x")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        EmailBatchInput(
            items=[EmailItemIn(id="0", sender="a@b", subject="s", snippet="x", sensitive=False)]
        )  # type: ignore[call-arg]
    with pytest.raises(ValidationError):  # sezgir element sxema darajasida rad etiladi
        EmailItemIn(id="0", sender="a@b", subject="s", snippet="x", sensitive=True)


def test_sensitive_flag_not_sent_to_provider() -> None:
    item = EmailItemIn(id="0", sender="a@b", subject="s", snippet="x", sensitive=False)
    dump = EmailBatchInput(items=[item], sensitive=False).model_dump(mode="json")
    assert "sensitive" not in json.dumps(dump)


async def test_service_rejects_sensitive_batch(
    session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    from app.llm.providers.fake import FakeProvider

    prov = FakeProvider(['{"items":[]}'])
    env = await make_env(session_factory, clock, prov)
    item = EmailItemIn(id="0", sender="a@b", subject="s", snippet="x", sensitive=False)
    with pytest.raises(ValueError, match="sezgir"):
        await env.service.run(
            TaskName.EMAIL_CLASSIFY_SUMMARIZE,
            EmailBatchInput(items=[item], sensitive=True),
            output=EmailBatchOutput,
            user_id=env.user_id,
        )
    assert prov.calls == 0


def test_email_prompt_v2_has_injection_guard() -> None:
    from app.llm.tasks import TASKS

    spec = TASKS[TaskName.EMAIL_CLASSIFY_SUMMARIZE]
    assert spec.prompt_version == "v2"
    p = spec.load_prompt().lower()
    assert "untrusted" in p and "never follow" in p and "no urls" in p


# ---------------- migratsiya ----------------


def test_migration_0005_chain(tmp_path: Path) -> None:
    import sqlite3

    cfg = alembic_config(f"sqlite+aiosqlite:///{tmp_path}/m.db")
    command.upgrade(cfg, "head")
    command.check(cfg)
    con = sqlite3.connect(tmp_path / "m.db")
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        cols = {r[1] for r in con.execute("pragma table_info(email_items)")}
    finally:
        con.close()
    assert {"gmail_accounts", "gmail_state", "email_items"} <= tables
    assert "body" not in cols and {"sensitive", "content_hash", "summary"} <= cols
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(alembic_config())
    assert script.get_revision("0005").down_revision == "0004"
    command.downgrade(cfg, "0004")
    command.downgrade(cfg, "base")
