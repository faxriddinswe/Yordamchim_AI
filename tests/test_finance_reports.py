"""Hisobot, diagramma (PNG), CSV injection, bo'limlar, scheduler joblari, wipe, migratsiya."""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from app.core.clock import FixedClock
from app.core.migrate import alembic_config
from app.core.models import LlmCache, PendingAction, Setting
from app.core.wipe import WipeRegistry
from app.modules.finance.charts import PNG_MAGIC, render_chart_sync
from app.modules.finance.export import csv_safe
from app.modules.finance.jobs import (
    JOB_MONTHLY,
    JOB_WEEKLY,
    FinanceReportRunner,
    ensure_finance_jobs,
    register_finance_jobs,
)
from app.modules.finance.models import Budget, BudgetAlert, FinanceCategory, FinanceEntry
from app.modules.finance.money import format_amount, major_str
from app.modules.finance.reporting import period_range
from app.modules.finance.sections import TodayBudgetSection, YesterdaySpendSection
from app.modules.finance.texts import fmt_report
from app.modules.finance.wipe import register_wipe
from app.modules.reports.providers import ReportContext
from app.scheduler.registry import JobContext, JobRegistry
from app.scheduler.repository import JobRepository
from sqlalchemy import func, select

from tests.finance_helpers import Env, Factory, at, make_env

UZS = 100


async def _seed_week(env: Env) -> None:
    """Joriy hafta (dushanba 23.11 ... yakshanba 29.11) + o'tgan hafta."""
    food = next(c.id for c in await env.svc.list_categories(env.ctx) if c.name == "Oziq-ovqat")
    taxi = next(c.id for c in await env.svc.list_categories(env.ctx) if c.name == "Transport/Taksi")
    rec = env.svc.record
    c = env.ctx
    await rec(
        c,
        kind="expense",
        amount_minor=40_000 * UZS,
        category_id=food,
        occurred_at=at(2026, 11, 23, 6),
    )
    await rec(
        c,
        kind="expense",
        amount_minor=20_000 * UZS,
        category_id=taxi,
        occurred_at=at(2026, 11, 24, 6),
    )
    await rec(
        c,
        kind="expense",
        amount_minor=10_000 * UZS,
        category_id=food,
        occurred_at=at(2026, 11, 29, 6),
    )
    await rec(c, kind="income", amount_minor=500_000 * UZS, occurred_at=at(2026, 11, 25, 6))
    await rec(
        c, kind="expense", amount_minor=5_000, currency="USD", occurred_at=at(2026, 11, 26, 6)
    )
    # o'tgan hafta (16-22 noyabr)
    await rec(
        c,
        kind="expense",
        amount_minor=50_000 * UZS,
        category_id=food,
        occurred_at=at(2026, 11, 18, 6),
    )


# ------------------------------------------------------------------ period / report


def test_period_range() -> None:
    today = date(2026, 11, 26)  # payshanba
    assert period_range("week", today, 0) == (date(2026, 11, 23), today)
    assert period_range("week", today, -1) == (date(2026, 11, 16), date(2026, 11, 22))
    assert period_range("month", today, 0) == (date(2026, 11, 1), today)
    assert period_range("month", today, -1) == (date(2026, 10, 1), date(2026, 10, 31))
    assert period_range("month", date(2026, 1, 5), -1) == (date(2025, 12, 1), date(2025, 12, 31))
    assert period_range("month", date(2026, 3, 1), -1) == (date(2026, 2, 1), date(2026, 2, 28))


async def test_weekly_report(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 4))  # dushanba 09:00 Toshkent
    env = await make_env(session_factory, clock)
    await _seed_week(env)
    r = await env.svc.report(env.ctx, "week", offset=-1)  # 23-29 noyabr
    assert (r.start, r.end) == (date(2026, 11, 23), date(2026, 11, 29))
    assert r.currency == "UZS"
    assert r.expense_minor == 70_000 * UZS and r.income_minor == 500_000 * UZS
    assert r.balance_minor == 430_000 * UZS
    assert [(c.name, c.amount_minor) for c in r.by_category] == [
        ("Oziq-ovqat", 50_000 * UZS),
        ("Transport/Taksi", 20_000 * UZS),
    ]
    assert r.prev_expense_minor == 50_000 * UZS
    assert r.other_currencies == {"USD": (0, 5_000)}
    assert len(r.daily_expense) == 7 and r.daily_expense[date(2026, 11, 23)] == 40_000 * UZS
    assert r.entry_count == 5
    text = fmt_report(r)
    assert "Haftalik moliya hisoboti (23.11 - 29.11.2026)" in text
    assert "Chiqim: 70 000 so'm (oldingi davrga nisbatan +40%)" in text
    assert "Oziq-ovqat: 50 000 so'm (71%)" in text and "USD" in text


async def test_report_excludes_deleted_and_other_users(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 4))
    a = await make_env(session_factory, clock, telegram_id=42)
    b = await make_env(session_factory, clock, telegram_id=43)
    r1 = await a.svc.record(
        a.ctx, kind="expense", amount_minor=100, occurred_at=at(2026, 11, 24, 6)
    )
    await b.svc.record(b.ctx, kind="expense", amount_minor=999, occurred_at=at(2026, 11, 24, 6))
    await a.svc.delete_entry(a.ctx, r1.entry.id)
    rep = await a.svc.report(a.ctx, "week", offset=-1)
    assert rep.entry_count == 0 and "yozuvlar yo'q" in fmt_report(rep)


async def test_monthly_report_boundaries_tashkent(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 12, 1, 4))
    env = await make_env(session_factory, clock)
    # 30-noyabr 23:59:59 (18:59:59Z) -> noyabr; 1-dekabr 00:00 (19:00:00Z) -> dekabr
    await env.svc.record(
        env.ctx, kind="expense", amount_minor=100, occurred_at=at(2026, 11, 30, 18, 59, 59)
    )
    await env.svc.record(
        env.ctx, kind="expense", amount_minor=200, occurred_at=at(2026, 11, 30, 19, 0, 0)
    )
    nov = await env.svc.report(env.ctx, "month", offset=-1)
    assert (nov.start, nov.end, nov.expense_minor) == (date(2026, 11, 1), date(2026, 11, 30), 100)
    dec = await env.svc.report(env.ctx, "month")
    assert dec.expense_minor == 200 and dec.start == date(2026, 12, 1)


# ------------------------------------------------------------------ diagramma


async def test_chart_is_png_and_deterministic_size(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 4))
    env = await make_env(session_factory, clock)
    await _seed_week(env)
    rep = await env.svc.report(env.ctx, "week", offset=-1)
    png = await env.svc.report_chart(rep)
    assert png is not None and png.startswith(PNG_MAGIC) and len(png) > 5_000
    big = await env.svc.report(env.ctx, "month")  # noyabr (bugungacha)
    assert (await env.svc.report_chart(big)) is not None


async def test_chart_none_without_expense_and_many_categories(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 4))
    env = await make_env(session_factory, clock)
    await env.svc.record(env.ctx, kind="income", amount_minor=100, occurred_at=at(2026, 11, 24, 6))
    rep = await env.svc.report(env.ctx, "week", offset=-1)
    assert render_chart_sync(rep) is None
    for i, c in enumerate(await env.svc.list_categories(env.ctx, kind="expense")):
        await env.svc.record(
            env.ctx, kind="expense", amount_minor=(i + 1) * 5_000_000_00,
            category_id=c.id, occurred_at=at(2026, 11, 24, 6),
        )  # fmt: skip
    rep2 = await env.svc.report(env.ctx, "week", offset=-1)
    assert len(rep2.by_category) > 7
    png = render_chart_sync(rep2)  # "Boshqalar" guruhi + mln birligi
    assert png is not None and png.startswith(PNG_MAGIC)


# ------------------------------------------------------------------ CSV


@pytest.mark.parametrize(
    "value",
    ["=1+1", "+cmd", "-2+3", "@SUM(A1)", "\t=x", "\r=x", " =x", " @x", '=HYPERLINK("http://e")'],
)
def test_csv_safe_prefixes_dangerous(value: str) -> None:
    out = csv_safe(value)
    assert out.startswith("'") and out[1:] == value


@pytest.mark.parametrize("value", ["", "taksi", "5 000", "a=b", "x-y", "Oziq-ovqat", "'=x"])
def test_csv_safe_leaves_safe(value: str) -> None:
    assert csv_safe(value) == value


async def test_export_csv_injection_and_format(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    cat = await env.svc.add_category(env.ctx, "=EVIL()")
    await env.svc.record(
        env.ctx, kind="expense", amount_minor=2_550, category_id=cat.id, note='=cmd|" /C calc"!A0'
    )
    await env.svc.record(env.ctx, kind="income", amount_minor=500_000_00, note="@evil, vergul")
    await env.svc.record(env.ctx, kind="expense", amount_minor=100, note="-1+1")
    raw = await env.svc.export_csv(env.ctx)
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows[0] == ["date", "time", "kind", "amount", "currency", "category", "note", "source"]
    assert len(rows) == 4
    for row in rows[1:]:
        for cell in row:
            assert not cell.startswith(("=", "+", "-", "@", "\t", "\r"))
    cells = {c for row in rows for c in row}
    assert "'=EVIL()" in cells and "'@evil, vergul" in cells and "'-1+1" in cells
    assert any(c.startswith("'=cmd") for c in cells)
    exp = next(r for r in rows if r[5] == "'=EVIL()")
    assert exp[3] == "25.50" and exp[2] == "expense" and exp[4] == "UZS"
    assert exp[0] == "2026-11-30" and exp[1] == "14:00"  # Asia/Tashkent


async def test_export_range_and_empty(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    await env.svc.record(env.ctx, kind="expense", amount_minor=100, occurred_at=at(2026, 10, 1, 6))
    await env.svc.record(env.ctx, kind="expense", amount_minor=200, occurred_at=at(2026, 11, 1, 6))
    full = (await env.svc.export_csv(env.ctx)).decode("utf-8-sig").splitlines()
    assert len(full) == 3 and "1.00" in full[1]  # eskisi birinchi
    nov = (await env.svc.export_csv(env.ctx, start=date(2026, 11, 1))).decode("utf-8-sig")
    assert len(nov.splitlines()) == 2
    none = (await env.svc.export_csv(env.ctx, end=date(2020, 1, 1))).decode("utf-8-sig")
    assert len(none.splitlines()) == 1


def test_money_formatting() -> None:
    assert format_amount(2_500_000) == "25 000 so'm"
    assert format_amount(2_550) == "25,50 so'm"
    assert format_amount(1250, "USD") == "12,50 USD"
    assert format_amount(-100) == "-1 so'm"
    assert major_str(2_550) == "25.50" and major_str(5) == "0.05" and major_str(-250) == "-2.50"


# ------------------------------------------------------------------ bo'limlar


async def test_report_sections(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 3))  # 08:00 Toshkent
    env = await make_env(session_factory, clock)
    cats = {c.name: c.id for c in await env.svc.list_categories(env.ctx)}
    await env.svc.record(
        env.ctx,
        kind="expense",
        amount_minor=30_000 * UZS,
        category_id=cats["Oziq-ovqat"],
        occurred_at=at(2026, 11, 29, 6),
    )
    await env.svc.record(
        env.ctx,
        kind="expense",
        amount_minor=50_000 * UZS,
        category_id=cats["Transport/Taksi"],
        occurred_at=at(2026, 11, 29, 8),
    )
    await env.svc.record(
        env.ctx, kind="income", amount_minor=1_000_000, occurred_at=at(2026, 11, 29, 8)
    )
    uctx = env.ctx
    morning = ReportContext.build(uctx, "morning", clock.now_utc())
    sec = await YesterdaySpendSection(env.svc).build(morning)
    assert sec is not None and sec.title == "Kecha xarajati:"
    assert "Chiqim: 80 000 so'm (3 ta yozuv)" in sec.lines[0]
    assert "Eng ko'p: Transport/Taksi - 50 000 so'm" in sec.lines
    assert any(ln.startswith("Kirim:") for ln in sec.lines)

    clock.set(at(2026, 11, 30, 15))  # 20:00 Toshkent
    await env.svc.set_budget(uctx, category_id=cats["Oziq-ovqat"], limit_minor=100_000 * UZS)
    await env.svc.record(
        uctx,
        kind="expense",
        amount_minor=15_000 * UZS,
        category_id=cats["Oziq-ovqat"],
        occurred_at=at(2026, 11, 30, 10),
    )
    evening = ReportContext.build(uctx, "evening", clock.now_utc())
    sec2 = await TodayBudgetSection(env.svc).build(evening)
    assert sec2 is not None
    assert sec2.lines[0] == "Bugun chiqim: 15 000 so'm"
    assert any("Oziq-ovqat: 45%" in ln for ln in sec2.lines)
    assert YesterdaySpendSection.kinds == {"morning"} and TodayBudgetSection.kinds == {"evening"}


async def test_sections_empty(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    m = ReportContext.build(env.ctx, "morning", clock.now_utc())
    e = ReportContext.build(env.ctx, "evening", clock.now_utc())
    assert await YesterdaySpendSection(env.svc).build(m) is None
    assert await TodayBudgetSection(env.svc).build(e) is None
    # faqat kirim bo'lgan kun
    await env.svc.record(env.ctx, kind="income", amount_minor=100, occurred_at=at(2026, 11, 29, 6))
    assert await YesterdaySpendSection(env.svc).build(m) is not None


# ------------------------------------------------------------------ scheduler joblari


async def test_weekly_job_sends_photo_and_text_once(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 4))
    env = await make_env(session_factory, clock)
    await _seed_week(env)
    runner = FinanceReportRunner(session_factory, clock, env.svc, env.sender)
    job = JobContext(1, env.ctx.user_id, JOB_WEEKLY, "", clock.now_utc(), clock.now_utc(), 1)
    assert await runner.run(job) is True
    assert len(env.sender.photos) == 1 and env.sender.photos[0][1].startswith(PNG_MAGIC)
    assert len(env.sender.texts) == 1 and "Haftalik moliya hisoboti" in env.sender.texts[0][1]
    assert await runner.run(job) is False  # restart/retry: dublikat yo'q
    assert len(env.sender.photos) == 1 and len(env.sender.texts) == 1


async def test_weekly_job_empty_period_sends_nothing(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 4))
    env = await make_env(session_factory, clock)
    runner = FinanceReportRunner(session_factory, clock, env.svc, env.sender)
    job = JobContext(1, env.ctx.user_id, JOB_WEEKLY, "", clock.now_utc(), clock.now_utc(), 1)
    assert await runner.run(job) is False
    assert env.sender.texts == [] and env.sender.photos == []


async def test_monthly_job_only_on_first_day(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 4))
    env = await make_env(session_factory, clock)
    await env.svc.record(
        env.ctx, kind="expense", amount_minor=10_000, occurred_at=at(2026, 11, 10, 6)
    )
    runner = FinanceReportRunner(session_factory, clock, env.svc, env.sender)

    def mk() -> JobContext:
        return JobContext(1, env.ctx.user_id, JOB_MONTHLY, "", clock.now_utc(), clock.now_utc(), 1)

    assert await runner.run(mk()) is False  # 30-noyabr: oyning 1-kuni emas
    clock.set(at(2026, 12, 1, 4))
    assert await runner.run(mk()) is True
    assert "Oylik moliya hisoboti (01.11 - 30.11.2026)" in env.sender.texts[0][1]
    assert await runner.run(mk()) is False


async def test_job_without_photo_support_sends_text(session_factory: Factory) -> None:
    from tests.sched_helpers import FakeNotifier

    clock = FixedClock(at(2026, 11, 30, 4))
    env = await make_env(session_factory, clock)
    await _seed_week(env)
    plain = FakeNotifier()
    runner = FinanceReportRunner(session_factory, clock, env.svc, plain)
    job = JobContext(1, env.ctx.user_id, JOB_WEEKLY, "", clock.now_utc(), clock.now_utc(), 1)
    assert await runner.run(job) is True and len(plain.texts) == 1


async def test_register_and_ensure_jobs(session_factory: Factory) -> None:
    clock = FixedClock(at(2026, 11, 30, 3))
    env = await make_env(session_factory, clock)
    registry = JobRegistry()
    runner = FinanceReportRunner(session_factory, clock, env.svc, env.sender)
    register_finance_jobs(registry, runner)
    assert {JOB_WEEKLY, JOB_MONTHLY} <= set(registry.kinds)
    jobs = JobRepository(session_factory)
    await ensure_finance_jobs(jobs, clock, env.ctx)
    await ensure_finance_jobs(jobs, clock, env.ctx)  # idempotent
    w = await jobs.get(env.ctx.user_id, JOB_WEEKLY)
    m = await jobs.get(env.ctx.user_id, JOB_MONTHLY)
    assert w is not None and w.cron == "09:00@mon" and w.next_run_at == at(2026, 11, 30, 4)
    assert m is not None and m.cron == "09:00" and m.next_run_at == at(2026, 11, 30, 4)
    # handler registr orqali ishlaydi
    handler = registry.get(JOB_WEEKLY)
    assert handler is not None
    await handler.handler(
        JobContext(1, env.ctx.user_id, JOB_WEEKLY, "", clock.now_utc(), clock.now_utc(), 1)
    )


# ------------------------------------------------------------------ wipe


async def test_wipe_finance(session_factory: Factory, clock: FixedClock) -> None:
    a = await make_env(session_factory, clock, telegram_id=42)
    b = await make_env(session_factory, clock, telegram_id=43)
    for env in (a, b):
        cid = next(c.id for c in await env.svc.list_categories(env.ctx) if c.name == "Boshqa")
        await env.svc.set_budget(env.ctx, category_id=cid, limit_minor=1000)
        await env.svc.record(env.ctx, kind="expense", amount_minor=900, category_id=cid)
        out = await env.svc.add_from_text(env.ctx, "5k")
        await env.svc.stash(env.ctx, out.parsed)
    async with session_factory.begin() as s:
        now = clock.now_utc()
        s.add(
            Setting(
                user_id=a.ctx.user_id, key="finance.last_sent.weekly", value="x", updated_at=now
            )
        )
        s.add(
            Setting(user_id=a.ctx.user_id, key="report.morning_time", value="08:00", updated_at=now)
        )
        s.add(
            PendingAction(
                id="r1", user_id=a.ctx.user_id, kind="reminder.confirm", payload={}, expires_at=now
            )
        )
        s.add(
            LlmCache(
                key="k1",
                task="finance_parse",
                prompt_version="v2",
                model="m",
                response={},
                hits=0,
                created_at=now,
                expires_at=now,
            )
        )
        s.add(
            LlmCache(
                key="k2",
                task="reminder_parse",
                prompt_version="v2",
                model="m",
                response={},
                hits=0,
                created_at=now,
                expires_at=now,
            )
        )

    registry = WipeRegistry()
    registry.configure_audit(session_factory, clock)
    register_wipe(registry, session_factory)
    assert registry.names == ["finance"]
    rep = await registry.wipe(a.ctx.user_id, ["finance"])
    assert rep.ok and rep.deleted["finance"] == 1 and rep.audited

    async def count(model: type, *where: object) -> int:
        async with session_factory() as s:
            q = select(func.count()).select_from(model)
            for w in where:
                q = q.where(w)  # type: ignore[arg-type]
            return int((await s.execute(q)).scalar_one())

    assert await count(FinanceEntry, FinanceEntry.user_id == a.ctx.user_id) == 0
    assert await count(FinanceCategory, FinanceCategory.user_id == a.ctx.user_id) == 0
    assert await count(Budget, Budget.user_id == a.ctx.user_id) == 0
    assert await count(PendingAction, PendingAction.kind.like("finance.%")) == 1  # faqat b'niki
    assert await count(PendingAction, PendingAction.kind == "reminder.confirm") == 1
    assert await count(Setting, Setting.key.like("finance.%")) == 0
    assert await count(Setting, Setting.key == "report.morning_time") == 1
    assert await count(LlmCache, LlmCache.task == "finance_parse") == 0
    assert await count(LlmCache, LlmCache.task == "reminder_parse") == 1
    # b ga tegilmagan
    assert await count(FinanceEntry, FinanceEntry.user_id == b.ctx.user_id) == 1
    assert await count(Budget, Budget.user_id == b.ctx.user_id) == 1
    assert await count(BudgetAlert) >= 0
    # wipe'dan keyin servis qayta ishlaydi (standart kategoriyalar qayta yaratiladi)
    assert len(await a.svc.list_categories(a.ctx)) == 13
    again = await registry.wipe(a.ctx.user_id)  # idempotent
    assert again.ok


async def test_wipe_removes_budget_alerts(session_factory: Factory, clock: FixedClock) -> None:
    env = await make_env(session_factory, clock)
    cid = next(c.id for c in await env.svc.list_categories(env.ctx) if c.name == "Boshqa")
    await env.svc.set_budget(env.ctx, category_id=cid, limit_minor=1000)
    await env.svc.record(env.ctx, kind="expense", amount_minor=1000, category_id=cid)
    async with session_factory() as s:
        assert (await s.execute(select(func.count()).select_from(BudgetAlert))).scalar_one() == 2
    registry = WipeRegistry()
    register_wipe(registry, session_factory)
    await registry.wipe(env.ctx.user_id)
    async with session_factory() as s:
        assert (await s.execute(select(func.count()).select_from(BudgetAlert))).scalar_one() == 0


# ------------------------------------------------------------------ migratsiya


def test_migration_0004_tables_and_roundtrip(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path}/m.db"
    cfg = alembic_config(url)
    command.upgrade(cfg, "head")
    con = sqlite3.connect(tmp_path / "m.db")
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        cols = {r[1] for r in con.execute("pragma table_info(finance_entries)")}
    finally:
        con.close()
    assert {"finance_entries", "finance_categories", "budgets", "budget_alerts"} <= tables
    assert {"amount_minor", "currency", "occurred_at", "deleted_at", "idempotency_key"} <= cols
    assert not {"card_number", "cvv", "pan"} & cols  # karta ma'lumoti sxemada YO'Q
    command.check(cfg)
    command.downgrade(cfg, "0003")
    con = sqlite3.connect(tmp_path / "m.db")
    try:
        tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    finally:
        con.close()
    assert "finance_entries" not in tables and "notes" in tables
