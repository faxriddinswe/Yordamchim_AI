"""Isbot-testlar (security review Faza 3-4): sezgir xat belgilari HECH QAYERGA chiqmaydi (LLM
so'rovi, llm_cache, loglar, hodisalar, bildirishnoma, alert, digest, DB baytlari), OAuth tokenlari
DB baytlarida yo'q, state replay rad etiladi, ortiqcha scope bekor qilinadi."""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from app.modules.gmail.errors import OAuthFlowError, ScopeNotAllowed
from app.modules.gmail.sections import ImportantEmailsSection
from app.modules.reports.providers import ReportContext
from sqlalchemy import text

from tests.gmail_helpers import T0, FakeTransport, fake_provider, meta, ok, token_ok, user_ctx
from tests.test_gmail_pipeline import make_rig

SENSITIVE = [
    ("a1", "Humo <bank@humocard.uz>", "MARKA1 Hisobdan yechildi", "MARKB1 qoldiq"),
    ("a2", "X <a@example.com>", "Parolni tiklash MARKA2", "MARKB2"),
    ("a3", "X <a@example.com>", "MARKA3 Salom", "Kod: 731942 MARKB3"),
    ("a4", "X <a@example.com>", "Tasdiqlash MARKA4", "77 88 99 MARKB4"),
    ("a5", "X <a@example.com>", "Your one‑time password MARKA5", "MARKB5"),
    ("a6", "hh <n@hh.uz>", "Код для входа MARKA6", "4829 MARKB6"),
    # P34-H1: avval o'tib ketgan shakllar
    ("a7", "Kapitalbank <n@example.org>", "MARKA7 Pokupka", "50000 UZS *4821 Ostatok MARKB7"),
    ("a8", "X <a@example.com>", "MARKA8 Sign in", "Use 482913 to sign in MARKB8"),
]
MARKERS = ["MARKA", "MARKB", "731942", "humocard", "77 88 99", "482913", "*4821", "50000 UZS"]


def _db_bytes(eng: Any) -> bytes:
    p = Path(eng.url.database)
    out = b""
    for suf in ("", "-wal", "-shm"):
        f = Path(str(p) + suf)
        if f.exists():
            out += f.read_bytes()
    return out


async def test_sensitive_never_leaks_anywhere(session_factory, clock, engine, caplog) -> None:  # type: ignore[no-untyped-def]
    clock.set(T0)
    caplog.set_level(logging.DEBUG)  # BARCHA loggerlar
    prov = fake_provider(default="important")  # model hammasini 'muhim' deydi
    r = await make_rig(session_factory, clock, provider=prov)
    r.gm.add(meta("0"))
    await r.sync()
    for mid, s, subj, snip in SENSITIVE:
        r.gm.add(meta(mid, sender=s, subject=subj, snippet=snip))
    r.gm.add(meta("b1", subject="Dars jadvali", snippet="ertaga"))
    res = await r.sync()
    assert res.sensitive == len(SENSITIVE)
    clock.set(T0 + timedelta(minutes=5))
    sec = await ImportantEmailsSection(r.service).build(
        ReportContext.build(user_ctx(r.uid), "morning", clock.now_utc())
    )
    llm_blob = "\n".join(q.system + q.user for q in prov.requests)
    async with session_factory() as s:
        rows = (await s.execute(text("select * from llm_cache"))).all()
    cache = " ".join(str(v) for row in rows for v in row)
    logs = "\n".join(f"{x.getMessage()} {x.__dict__}" for x in caplog.records)
    sinks = {
        "llm": llm_blob,
        "llm_cache": cache,
        "logs": logs,
        "events": repr(r.events),
        "notify": repr(r.sender.sent),
        "alerts": repr(r.alerts.sent),
        "section": repr(sec),
    }
    leaks = {k: [m for m in MARKERS if m in v] for k, v in sinks.items()}
    assert all(not v for v in leaks.values()), leaks
    assert "Dars jadvali" in llm_blob and r.sender.sent  # sanity: pipeline haqiqatan ishladi
    raw = _db_bytes(engine)
    assert not [m for m in MARKERS if m.encode() in raw], "belgi DB baytlarida"


async def test_tokens_not_in_db_bytes_and_state_replay(session_factory, clock, engine) -> None:  # type: ignore[no-untyped-def]
    clock.set(T0)
    tr = FakeTransport([token_ok()])
    r = await make_rig(session_factory, clock, transport=tr)
    ctx = user_ctx(r.uid)
    start = await r.service.begin_connect(ctx)
    st = parse_qs(urlparse(start.url).query)["state"][0]
    with pytest.raises(OAuthFlowError):  # noto'g'ri state: rad, pending saqlanadi
        await r.service.finish_connect(ctx, "http://127.0.0.1:8765/?code=C&state=WRONG")
    url = f"http://127.0.0.1:8765/?code=4/CODE&state={st}"
    await r.service.finish_connect(ctx, url)
    with pytest.raises(OAuthFlowError):  # replay
        await r.service.finish_connect(ctx, url)
    raw = _db_bytes(engine)
    for secret in (b"REFRESH-SECRET", b"ya29.ACCESS", b"1//"):
        assert secret not in raw, secret
    assert tr.requests[0]["form"]["code_verifier"]


async def test_scope_escalation_revoked(session_factory, clock) -> None:  # type: ignore[no-untyped-def]
    clock.set(T0)
    wide = "https://www.googleapis.com/auth/gmail.readonly https://mail.google.com/"
    tr = FakeTransport([token_ok(scope=wide), ok({})])
    r = await make_rig(session_factory, clock, transport=tr)
    ctx = user_ctx(r.uid)
    start = await r.service.begin_connect(ctx)
    st = parse_qs(urlparse(start.url).query)["state"][0]
    with pytest.raises(ScopeNotAllowed):
        await r.service.finish_connect(ctx, f"http://127.0.0.1:8765/?code=X&state={st}")
    assert tr.requests[1]["url"].endswith("/revoke")
    assert tr.requests[1]["form"] == {"token": "1//REFRESH-SECRET"}
