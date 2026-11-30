"""FinanceService: yozish, tasdiq, izolyatsiya, tahrir, kategoriyalar, byudjet alertlari."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from app.core.clock import FixedClock
from app.core.errors import ValidationFailed
from app.core.models import AuditLog
from app.modules.finance.errors import CategoryNotFound, EntryNotFound
from app.modules.finance.models import BudgetAlert, FinanceEntry
from app.modules.finance.service import ALERT_THRESHOLDS
from sqlalchemy import func, select

from tests.finance_helpers import Env, Factory, at, make_env

UZS = 100  # 1 so'm = 100 minor


async def _cat_id(env: Env, name: str, kind: str = "expense") -> int:
    cats = await env.svc.list_categories(env.ctx, kind=kind)
    return next(c.id for c in cats if c.name == name)


async def _alert_rows(f: Factory) -> int:
    async with f() as s:
        return int((await s.execute(select(func.count()).select_from(BudgetAlert))).scalar_one())


# ------------------------------------------------------------------ yozish


async def test_add_from_text_confident(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    out = await env.svc.add_from_text(env.ctx, "taksi 25000")
    assert out.result is not None
    e = out.result.entry
    assert (e.kind, e.amount_minor, e.currency) == ("expense", 25000 * UZS, "UZS")
    assert e.category_name == "Transport/Taksi"
    assert e.occurred_at == clock.now_utc() and e.note == "taksi"
    assert (await env.svc.get(env.ctx, e.id)).amount_minor == 2_500_000


async def test_income_gets_income_category(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    out = await env.svc.add_from_text(env.ctx, "maosh 5 mln")
    assert out.result is not None
    assert out.result.entry.kind == "income" and out.result.entry.category_name == "Maosh"


async def test_unknown_word_falls_back_to_boshqa_with_confirmation(
    session_factory: Factory, clock: FixedClock
) -> None:
    env = await make_env(session_factory, clock)
    out = await env.svc.add_from_text(env.ctx, "narsa 5000")
    assert out.result is None and out.parsed.needs_confirmation
    assert out.parsed.category_name == "Boshqa"
    # trusted (Edit orqali o'zi yozgan): yoziladi
    trusted = await env.svc.add_from_text(env.ctx, "narsa 5000", trusted=True)
    assert trusted.result is not None


async def test_confirm_flow_one_shot(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    out = await env.svc.add_from_text(env.ctx, "5k")
    assert out.result is None
    pid = await env.svc.stash(env.ctx, out.parsed)
    first = await env.svc.confirm_pending(env.ctx, pid)
    assert first is not None and first.entry.amount_minor == 5000 * UZS
    assert await env.svc.confirm_pending(env.ctx, pid) is None  # double-tap
    assert await env.svc.confirm_pending(env.ctx, "nope") is None
    page = await env.svc.list_entries(env.ctx)
    assert page.total == 1


async def test_confirm_zero_amount_rejected(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    out = await env.svc.add_from_text(env.ctx, "salom")
    assert out.result is None and out.parsed.amount_minor == 0
    pid = await env.svc.stash(env.ctx, out.parsed)
    with pytest.raises(ValidationFailed):
        await env.svc.confirm_pending(env.ctx, pid)


async def test_idempotency_key(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    a = await env.svc.add_from_text(env.ctx, "taksi 25000", idempotency_key="tg:1")
    b = await env.svc.add_from_text(env.ctx, "taksi 25000", idempotency_key="tg:1")
    assert a.result and b.result and b.result.duplicate
    assert a.result.entry.id == b.result.entry.id
    assert (await env.svc.list_entries(env.ctx)).total == 1


async def test_yesterday_entry_date(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    out = await env.svc.add_from_text(env.ctx, "kecha taksi 30k")
    assert out.result is not None
    assert out.result.entry.occurred_at == clock.now_utc() - timedelta(days=1)


async def test_record_validation(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    for kw in (
        {"kind": "x", "amount_minor": 1},
        {"kind": "expense", "amount_minor": 0},
        {"kind": "expense", "amount_minor": -5},
        {"kind": "expense", "amount_minor": 10**17},
        {"kind": "expense", "amount_minor": 5, "currency": "GBP"},
        {"kind": "expense", "amount_minor": 5, "idempotency_key": "k" * 65},
    ):
        with pytest.raises(ValidationFailed):
            await env.svc.record(env.ctx, **kw)  # type: ignore[arg-type]
    with pytest.raises(ValidationFailed):
        import datetime as dt

        await env.svc.record(
            env.ctx,
            kind="expense",
            amount_minor=5,
            occurred_at=dt.datetime(2026, 1, 1),
        )
    income_cat = await _cat_id(env, "Maosh", "income")
    with pytest.raises(CategoryNotFound):  # kind mos emas
        await env.svc.record(env.ctx, kind="expense", amount_minor=5, category_id=income_cat)


async def test_note_card_masked_in_db(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    res = await env.svc.record(
        env.ctx, kind="expense", amount_minor=5000, note="karta 4111 1111 1111 1111"
    )
    assert res.entry.note is not None and "4111" not in res.entry.note
    async with session_factory() as s:
        rows = (await s.execute(select(FinanceEntry.note))).scalars().all()
    assert all("4111" not in (r or "") for r in rows)


# ------------------------------------------------------------------ izolyatsiya


async def test_user_isolation(session_factory: Factory, clock: FixedClock) -> None:
    a = await make_env(session_factory, clock, telegram_id=42)
    b = await make_env(session_factory, clock, telegram_id=43)
    r = await a.svc.record(a.ctx, kind="expense", amount_minor=1000)
    with pytest.raises(EntryNotFound):
        await b.svc.get(b.ctx, r.entry.id)
    with pytest.raises(EntryNotFound):
        await b.svc.update_entry(b.ctx, r.entry.id, amount_minor=1)
    assert await b.svc.delete_entry(b.ctx, r.entry.id) is False
    assert (await b.svc.list_entries(b.ctx)).total == 0
    assert (await a.svc.list_entries(a.ctx)).total == 1
    # boshqa user'ning kategoriyasini ishlata olmaydi
    a_cat = await _cat_id(a, "Boshqa")
    with pytest.raises(CategoryNotFound):
        await b.svc.record(b.ctx, kind="expense", amount_minor=5, category_id=a_cat)
    # bir xil idempotency_key turli userlarda to'qnashmaydi
    await a.svc.record(a.ctx, kind="expense", amount_minor=5, idempotency_key="k")
    ok = await b.svc.record(b.ctx, kind="expense", amount_minor=5, idempotency_key="k")
    assert not ok.duplicate
    assert b.ctx.user_id != a.ctx.user_id


# ------------------------------------------------------------------ tahrir / o'chirish


async def test_update_and_delete(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    r = await env.svc.record(env.ctx, kind="expense", amount_minor=1000, note="eski")
    food = await _cat_id(env, "Oziq-ovqat")
    upd = await env.svc.update_entry(
        env.ctx, r.entry.id, amount_minor=2000, category_id=food, note="yangi",
        day=date(2026, 11, 20),
    )  # fmt: skip
    e = upd.entry
    assert (e.amount_minor, e.category_name, e.note) == (2000, "Oziq-ovqat", "yangi")
    assert e.occurred_at.astimezone(env.ctx.tz).date() == date(2026, 11, 20)
    assert e.occurred_at.astimezone(env.ctx.tz).hour == 14  # soat saqlandi
    cleared = await env.svc.update_entry(env.ctx, r.entry.id, category_id=None, note=None)
    assert cleared.entry.category_id is None and cleared.entry.note is None
    with pytest.raises(ValidationFailed):
        await env.svc.update_entry(env.ctx, r.entry.id, amount_minor=0)
    with pytest.raises(CategoryNotFound):
        await env.svc.update_entry(env.ctx, r.entry.id, category_id=99999)

    assert await env.svc.delete_entry(env.ctx, r.entry.id) is True
    assert await env.svc.delete_entry(env.ctx, r.entry.id) is False
    assert (await env.svc.list_entries(env.ctx)).total == 0
    with pytest.raises(EntryNotFound):
        await env.svc.get(env.ctx, r.entry.id)
    async with session_factory() as s:
        audits = (
            (await s.execute(select(AuditLog).where(AuditLog.action == "finance.delete")))
            .scalars()
            .all()
        )
    assert len(audits) == 1 and audits[0].entity_id == str(r.entry.id)

    assert await env.svc.purge_deleted() == 0  # hali 30 kun o'tmagan
    clock.advance(timedelta(days=31))
    assert await env.svc.purge_deleted() == 1


async def test_list_filters_and_paging(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    for i in range(5):
        await env.svc.record(
            env.ctx, kind="expense", amount_minor=100 + i, occurred_at=at(2026, 11, 20 + i, 6)
        )
    await env.svc.record(env.ctx, kind="income", amount_minor=999, occurred_at=at(2026, 11, 21, 6))
    page = await env.svc.list_entries(env.ctx, limit=2)
    assert page.total == 6 and len(page.items) == 2
    assert page.items[0].occurred_at >= page.items[1].occurred_at
    inc = await env.svc.list_entries(env.ctx, kind="income")
    assert inc.total == 1
    rng = await env.svc.list_entries(env.ctx, start=date(2026, 11, 21), end=date(2026, 11, 22))
    assert rng.total == 3
    p2 = await env.svc.list_entries(env.ctx, limit=2, offset=4)
    assert len(p2.items) == 2


# ------------------------------------------------------------------ kategoriyalar


async def test_default_categories(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    cats = await env.svc.list_categories(env.ctx)
    names = {(c.name, c.kind) for c in cats}
    assert len(cats) == 13
    assert ("Transport/Taksi", "expense") in names and ("Boshqa kirim", "income") in names
    assert len([c for c in cats if c.kind == "income"]) == 3
    # idempotent
    assert len(await env.svc.list_categories(env.ctx)) == 13


async def test_category_edit(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    c = await env.svc.add_category(env.ctx, "  Sigaret  ")
    assert c.name == "Sigaret" and c.code is None
    with pytest.raises(ValidationFailed):
        await env.svc.add_category(env.ctx, "sigaret")  # dublikat (katta-kichik harf farqsiz)
    for bad in ("", "x" * 41, "a\x00b"):
        with pytest.raises(ValidationFailed):
            await env.svc.add_category(env.ctx, bad)
    with pytest.raises(ValidationFailed):
        await env.svc.add_category(env.ctx, "x", kind="zzz")

    # matndagi nom bo'yicha moslashadi
    out = await env.svc.add_from_text(env.ctx, "sigaret 20000")
    assert out.parsed.category_name == "Sigaret"

    ren = await env.svc.rename_category(env.ctx, c.id, "Tamaki")
    assert ren.name == "Tamaki"
    with pytest.raises(ValidationFailed):
        await env.svc.rename_category(env.ctx, c.id, "Kiyim")
    with pytest.raises(CategoryNotFound):
        await env.svc.rename_category(env.ctx, 99999, "X")

    # standart kategoriya nomi o'zgarsa ham kalit so'z xaritasi ishlaydi (code)
    transport = await _cat_id(env, "Transport/Taksi")
    await env.svc.rename_category(env.ctx, transport, "Yo'l")
    out2 = await env.svc.add_from_text(env.ctx, "taksi 25000")
    assert out2.result and out2.result.entry.category_name == "Yo'l"

    arch = await env.svc.archive_category(env.ctx, c.id)
    assert arch.archived
    assert c.id not in [x.id for x in await env.svc.list_categories(env.ctx)]
    assert c.id in [x.id for x in await env.svc.list_categories(env.ctx, include_archived=True)]
    with pytest.raises(CategoryNotFound):  # arxivlangan kategoriyaga yangi yozuv berilmaydi
        await env.svc.record(env.ctx, kind="expense", amount_minor=5, category_id=c.id)
    # arxivlanganini nomi bilan qo'shsa qayta tiklanadi
    back = await env.svc.add_category(env.ctx, "Tamaki")
    assert back.id == c.id and not back.archived
    await env.svc.archive_category(env.ctx, c.id)
    assert (await env.svc.unarchive_category(env.ctx, c.id)).archived is False

    other = await _cat_id(env, "Boshqa")
    with pytest.raises(ValidationFailed):
        await env.svc.archive_category(env.ctx, other)
    with pytest.raises(CategoryNotFound):
        await env.svc.archive_category(env.ctx, 99999)
    with pytest.raises(CategoryNotFound):
        await env.svc.unarchive_category(env.ctx, 99999)


async def test_archived_standard_category_falls_back_to_boshqa(
    session_factory: Factory, clock: FixedClock
) -> None:
    env = await make_env(session_factory, clock)
    await env.svc.archive_category(env.ctx, await _cat_id(env, "Transport/Taksi"))
    out = await env.svc.add_from_text(env.ctx, "taksi 25000")
    assert out.result and out.result.entry.category_name == "Boshqa"


# ------------------------------------------------------------------ byudjet alertlari


async def _setup_budget(env: Env, limit_uzs: int = 100_000) -> int:
    cid = await _cat_id(env, "Transport/Taksi")
    st = await env.svc.set_budget(env.ctx, category_id=cid, limit_minor=limit_uzs * UZS)
    assert st.spent_minor == 0 and st.percent == 0
    return cid


async def test_alert_80_and_100_once(session_factory: Factory, clock: FixedClock) -> None:
    assert ALERT_THRESHOLDS == (80, 100)
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    r1 = await env.svc.record(env.ctx, kind="expense", amount_minor=79_000 * UZS, category_id=cid)
    assert r1.alerts == () and env.sender.texts == []
    r2 = await env.svc.record(env.ctx, kind="expense", amount_minor=1_000 * UZS, category_id=cid)
    assert [a.threshold_pct for a in r2.alerts] == [80]
    assert len(env.sender.texts) == 1 and "80%" in env.sender.texts[0][1]
    assert env.sender.texts[0][0] == env.ctx.telegram_user_id
    r3 = await env.svc.record(env.ctx, kind="expense", amount_minor=10_000 * UZS, category_id=cid)
    assert r3.alerts == ()  # 90%: yangi chegara yo'q
    r4 = await env.svc.record(env.ctx, kind="expense", amount_minor=10_000 * UZS, category_id=cid)
    assert [a.threshold_pct for a in r4.alerts] == [100]
    r5 = await env.svc.record(env.ctx, kind="expense", amount_minor=50_000 * UZS, category_id=cid)
    assert r5.alerts == ()  # 150%: qayta yuborilmaydi
    assert len(env.sender.texts) == 2
    assert await _alert_rows(session_factory) == 2


async def test_jump_over_both_thresholds_sends_one_message(
    session_factory: Factory, clock: FixedClock
) -> None:
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    r = await env.svc.record(env.ctx, kind="expense", amount_minor=120_000 * UZS, category_id=cid)
    assert [a.threshold_pct for a in r.alerts] == [100]
    assert len(env.sender.texts) == 1
    assert await _alert_rows(session_factory) == 2  # 80 ham claim qilingan
    r2 = await env.svc.record(env.ctx, kind="expense", amount_minor=1000, category_id=cid)
    assert r2.alerts == ()


async def test_alert_restart_safe(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    await env.svc.record(env.ctx, kind="expense", amount_minor=85_000 * UZS, category_id=cid)
    assert len(env.sender.texts) == 1
    # "restart": yangi servis nusxasi, xotira yo'q
    env2 = await make_env(session_factory, clock)
    r = await env2.svc.record(env2.ctx, kind="expense", amount_minor=1000, category_id=cid)
    assert r.alerts == () and env2.sender.texts == []


async def test_alert_send_failure_releases_claim_and_retries(
    session_factory: Factory, clock: FixedClock
) -> None:
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    env.sender.fail_next = 1
    r = await env.svc.record(env.ctx, kind="expense", amount_minor=85_000 * UZS, category_id=cid)
    assert r.entry.id and r.alerts == ()  # yozuv saqlandi, alert yo'q
    assert await _alert_rows(session_factory) == 0
    r2 = await env.svc.record(env.ctx, kind="expense", amount_minor=1000, category_id=cid)
    assert [a.threshold_pct for a in r2.alerts] == [80]


async def test_total_budget_counts_all_categories(
    session_factory: Factory, clock: FixedClock
) -> None:
    env = await make_env(session_factory, clock)
    await env.svc.set_budget(env.ctx, category_id=None, limit_minor=100_000 * UZS)
    food = await _cat_id(env, "Oziq-ovqat")
    taxi = await _cat_id(env, "Transport/Taksi")
    await env.svc.record(env.ctx, kind="expense", amount_minor=50_000 * UZS, category_id=food)
    r = await env.svc.record(env.ctx, kind="expense", amount_minor=35_000 * UZS, category_id=taxi)
    assert [a.threshold_pct for a in r.alerts] == [80] and r.alerts[0].category_name is None
    # kirim byudjetga ta'sir qilmaydi
    inc = await env.svc.record(env.ctx, kind="income", amount_minor=900_000 * UZS)
    assert inc.alerts == ()
    # kategoriyasiz chiqim ham umumiy limitga kiradi
    r2 = await env.svc.record(env.ctx, kind="expense", amount_minor=20_000 * UZS)
    assert [a.threshold_pct for a in r2.alerts] == [100]


async def test_budget_currency_isolated(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    r = await env.svc.record(
        env.ctx, kind="expense", amount_minor=999_999_00, currency="USD", category_id=cid
    )
    assert r.alerts == ()  # USD UZS limitiga qo'shilmaydi


async def test_month_boundary_asia_tashkent(session_factory: Factory) -> None:
    # 30-noyabr 23:59:59 Toshkent = 18:59:59Z; 1-dekabr 00:00 = 19:00:00Z
    clock = FixedClock(at(2026, 11, 30, 19, 0, 0))
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    await env.svc.record(
        env.ctx, kind="expense", amount_minor=90_000 * UZS, category_id=cid,
        occurred_at=at(2026, 11, 30, 18, 59, 59),
    )  # fmt: skip
    await env.svc.record(
        env.ctx, kind="expense", amount_minor=10_000 * UZS, category_id=cid,
        occurred_at=at(2026, 11, 30, 19, 0, 0),
    )  # fmt: skip
    (status,) = await env.svc.budget_overview(env.ctx)  # hozir 1-dekabr 00:00 (Toshkent)
    assert status.spent_minor == 10_000 * UZS  # noyabr yozuvi sanalmaydi
    assert env.sender.texts == []  # noyabr yozuvi: joriy oy emas, alert yo'q; dekabr 10%

    clock.set(at(2026, 11, 30, 18, 59, 59))  # hali noyabr
    (nov,) = await env.svc.budget_overview(env.ctx)
    assert nov.spent_minor == 90_000 * UZS and nov.percent == 90


async def test_new_month_alerts_fire_again(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 15, 6))
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    await env.svc.record(env.ctx, kind="expense", amount_minor=85_000 * UZS, category_id=cid)
    assert len(env.sender.texts) == 1
    clock.set(at(2026, 12, 2, 6))
    r = await env.svc.record(env.ctx, kind="expense", amount_minor=85_000 * UZS, category_id=cid)
    assert [a.threshold_pct for a in r.alerts] == [80]
    assert len(env.sender.texts) == 2


async def test_backdated_previous_month_entry_no_alert(
    session_factory: Factory, clock: FixedClock
) -> None:
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    r = await env.svc.record(
        env.ctx, kind="expense", amount_minor=500_000 * UZS, category_id=cid,
        occurred_at=at(2026, 10, 10, 6),
    )  # fmt: skip
    assert r.alerts == () and env.sender.texts == []


async def test_set_budget_below_spent_alerts_immediately_and_limit_change_resets(
    session_factory: Factory, clock: FixedClock
) -> None:
    env = await make_env(session_factory, clock)
    cid = await _cat_id(env, "Transport/Taksi")
    await env.svc.record(env.ctx, kind="expense", amount_minor=90_000 * UZS, category_id=cid)
    st = await env.svc.set_budget(env.ctx, category_id=cid, limit_minor=100_000 * UZS)
    assert st.percent == 90 and len(env.sender.texts) == 1  # 80% darhol
    # o'sha limit: qayta alert yo'q
    await env.svc.set_budget(env.ctx, category_id=cid, limit_minor=100_000 * UZS)
    assert len(env.sender.texts) == 1
    # limit o'zgardi: joriy oy alertlari qayta ochiladi
    await env.svc.set_budget(env.ctx, category_id=cid, limit_minor=95_000 * UZS)
    assert len(env.sender.texts) == 2


async def test_budget_validation_and_removal(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    income = await _cat_id(env, "Maosh", "income")
    for kw in (
        {"category_id": None, "limit_minor": 0},
        {"category_id": None, "limit_minor": 10**17},
        {"category_id": None, "limit_minor": 5, "currency": "GBP"},
    ):
        with pytest.raises(ValidationFailed):
            await env.svc.set_budget(env.ctx, **kw)
    with pytest.raises(CategoryNotFound):
        await env.svc.set_budget(env.ctx, category_id=income, limit_minor=5)
    with pytest.raises(CategoryNotFound):
        await env.svc.set_budget(env.ctx, category_id=99999, limit_minor=5)
    cid = await _setup_budget(env)
    assert await env.svc.remove_budget(env.ctx, cid) is True
    assert await env.svc.remove_budget(env.ctx, cid) is False
    assert await env.svc.budget_overview(env.ctx) == []
    # arxivlanganda limit o'chadi
    cid2 = await _setup_budget(env)
    await env.svc.archive_category(env.ctx, cid2)
    assert await env.svc.budget_overview(env.ctx) == []


async def test_update_entry_triggers_alert(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    r = await env.svc.record(env.ctx, kind="expense", amount_minor=10_000 * UZS, category_id=cid)
    upd = await env.svc.update_entry(env.ctx, r.entry.id, amount_minor=85_000 * UZS)
    assert [a.threshold_pct for a in upd.alerts] == [80]


async def test_logs_have_no_amounts_or_notes(
    session_factory: Factory, clock: FixedClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    env = await make_env(session_factory, clock)
    cid = await _setup_budget(env)
    await env.svc.add_from_text(env.ctx, "taksi 85000")
    await env.svc.record(
        env.ctx, kind="expense", amount_minor=85_000 * UZS, category_id=cid, note="maxfiy-izoh"
    )
    blob = " ".join(
        r.getMessage() + " " + " ".join(f"{k}={v}" for k, v in r.__dict__.items())
        for r in caplog.records
        if r.name.startswith("app.modules.finance")
    )
    assert "maxfiy-izoh" not in blob and "8500000" not in blob and "Transport" not in blob


async def test_idempotency_race_returns_existing(
    session_factory: Factory, clock: FixedClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy.exc import IntegrityError

    env = await make_env(session_factory, clock)
    first = await env.svc.record(env.ctx, kind="expense", amount_minor=500, idempotency_key="r")

    async def boom(*_a: object, **_k: object) -> None:
        raise IntegrityError("x", {}, Exception("dup"))

    monkeypatch.setattr(env.svc, "_insert", boom)
    again = await env.svc.record(env.ctx, kind="expense", amount_minor=500, idempotency_key="r")
    assert again.duplicate and again.entry.id == first.entry.id
    with pytest.raises(IntegrityError):  # kalitsiz: xato yutilmaydi
        await env.svc.record(env.ctx, kind="expense", amount_minor=500)
    with pytest.raises(IntegrityError):  # kalit bor, lekin mavjud yozuv yo'q
        await env.svc.record(env.ctx, kind="expense", amount_minor=500, idempotency_key="zzz")


async def test_entry_line_format_and_public_api(
    session_factory: Factory, clock: FixedClock
) -> None:
    from app.modules.finance import api

    env = await make_env(session_factory, clock)
    r = await env.svc.add_from_text(env.ctx, "taksi 25000")
    assert r.result is not None
    line = api.fmt_entry_line(r.result.entry, env.ctx.tz)
    assert line == f"#{r.result.entry.id} 30.11 14:00 -25 000 so'm - Transport/Taksi (taksi)"
    inc = await env.svc.record(env.ctx, kind="income", amount_minor=100)
    assert "+1 so'm - Kategoriyasiz" in api.fmt_entry_line(inc.entry, env.ctx.tz)
    assert api.PENDING_KIND == "finance.confirm" and api.CONFIRM_THRESHOLD == 0.8
    st = await env.svc.set_budget(env.ctx, category_id=None, limit_minor=1000)
    assert api.fmt_budget_line(st) == "Umumiy chiqim: 250000% (25 000 so'm / 10 so'm)"
