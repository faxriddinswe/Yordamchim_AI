"""Parser eval ishga tushirgichi.

    python -m tests.eval.run                # FakeProvider (oracle): tuzilma/sxema tekshiruvi, bepul
    python -m tests.eval.run --live         # haqiqiy provayder (LLM_PROVIDER + kalit .env/env'da)
    python -m tests.eval.run --live --task finance --limit 10 --json out.json --max-usd 0.10

`--live` kalit/provayder sozlanmagan bo'lsa HECH NARSA chaqirmasdan o'tkazib yuboradi (exit 0).
Eval alohida vaqtinchalik SQLite bazada ishlaydi (haqiqiy bazaga tegmaydi, kesh har safar toza);
har chaqiruv shu bazadagi `llm_usage` ga yoziladi (mazmunsiz) va oxirida jami narx chop etiladi.
Misollar sintetik; ularning matni LLM provayderiga ketadi (shaxsiy ma'lumot yo'q).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import dataclasses
import json
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

from app.core.clock import FixedClock, SystemClock
from app.core.db import Base, create_engine, create_session_factory, session_scope
from app.core.models import LlmUsage
from app.core.repositories import UserRepository
from app.llm.client import LLMClient
from app.llm.pricing import cost_micros
from app.llm.router import Router
from app.llm.tasks import TASKS
from app.llm.types import TaskName, TokenUsage
from app.models import core_models
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.eval.cases import FINANCE_CASES, REMINDER_CASES
from tests.eval.harness import oracle_provider, run_finance, run_reminder
from tests.eval.scoring import Report

assert core_models  # modellar metadata'ga ro'yxatdan o'tgan

# Taxmin: kirish ~ 1 token / 3 belgi, chiqish ~ 120 token (JSON + thinking'siz); haqiqiy narx
# oxirida llm_usage'dan olinadi.
_EST_OUT_TOKENS = 120


def estimate_usd(model: str, system_chars: int, texts: list[str]) -> float:
    """Taxminiy umumiy narx (USD): har misol uchun (system + kirish JSON) / 3 kirish tokeni."""
    total = 0
    for t in texts:
        usage = TokenUsage(
            input_tokens=(system_chars + len(t) + 150) // 3, output_tokens=_EST_OUT_TOKENS
        )
        total += cost_micros(model, usage)
    return total / 1_000_000


async def _usage_counter(
    sf: async_sessionmaker[AsyncSession], task: str
) -> tuple[int, int, float | None]:
    async with session_scope(sf) as s:
        row = (
            await s.execute(
                select(
                    func.coalesce(
                        func.sum(LlmUsage.input_tokens + LlmUsage.cached_input_tokens), 0
                    ),
                    func.coalesce(func.sum(LlmUsage.output_tokens), 0),
                    func.coalesce(func.sum(LlmUsage.cost_usd_micros), 0),
                ).where(LlmUsage.task == task, LlmUsage.cache_hit.is_(False))
            )
        ).one()
    return int(row[0]), int(row[1]), int(row[2]) / 1_000_000


def _dummy_env() -> None:
    """Settings majburiy maydonlari (eval'da ishlatilmaydi). Haqiqiy sir emas."""
    os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123456789:" + "A" * 35)
    os.environ.setdefault("OWNER_TELEGRAM_ID", "1")
    os.environ.setdefault("APP_ENCRYPTION_KEY", base64.urlsafe_b64encode(bytes(range(32))).decode())


async def main_async(args: argparse.Namespace) -> int:
    tasks = {"reminder", "finance"} if args.task == "all" else {args.task}
    with tempfile.TemporaryDirectory(prefix="llm-eval-") as tmp:
        db_url = f"sqlite+aiosqlite:///{Path(tmp) / 'eval.db'}"
        engine = create_engine(db_url)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = create_session_factory(engine)
        try:
            if args.live:
                return await _live(args, tasks, sf, db_url)
            return await _fake(args, tasks, sf)
        finally:
            await engine.dispose()


@dataclasses.dataclass
class _FakeEnv:
    service: LLMClient
    user_id: int


async def _fake(
    args: argparse.Namespace, tasks: set[str], sf: async_sessionmaker[AsyncSession]
) -> int:
    from datetime import UTC, datetime, timedelta

    from app.llm.budget import BudgetGuard
    from app.llm.cache import LLMCacheStore
    from app.llm.service import LLMService
    from app.llm.usage import UsageRecorder

    clock = FixedClock(datetime(2026, 12, 1, 9, 0, tzinfo=UTC))
    async with session_scope(sf) as s:
        user_id = (await UserRepository(s, clock).ensure(1, tz="Asia/Tashkent", locale="uz")).id
    usage = UsageRecorder(sf, clock)
    guard = BudgetGuard(
        sf, clock, usage, monthly_budget_usd=Decimal(3), hard_cap_usd=Decimal(5), notify=None
    )
    service = LLMService(
        provider=oracle_provider(),
        router=Router("anthropic"),
        cache=LLMCacheStore(sf, clock, timedelta(days=1)),
        usage=usage,
        budget=guard,
        clock=clock,
        rate_limit_per_minute=100_000,
    )
    env = _FakeEnv(service, user_id)
    reports: list[Report] = []
    if "reminder" in tasks:
        reports.append(await run_reminder(env.service, env.user_id, "fake-oracle"))
    if "finance" in tasks:
        reports.append(await run_finance(env.service, env.user_id, "fake-oracle"))
    return _emit(reports, args)


async def _live(
    args: argparse.Namespace,
    tasks: set[str],
    sf: async_sessionmaker[AsyncSession],
    db_url: str,
) -> int:
    from app.core.config import Settings
    from app.llm import build_llm
    from app.llm.client import DisabledLLM

    _dummy_env()
    os.environ["DATABASE_URL"] = db_url  # vaqtinchalik baza (haqiqiyga tegmaydi)
    try:
        settings = Settings()
    except Exception as exc:
        print(f"SKIP: sozlama xato ({type(exc).__name__}); --live o'tkazib yuborildi")
        return 0
    if settings.llm_provider is None:
        print("SKIP: LLM_PROVIDER/kalit yo'q; --live o'tkazib yuborildi (hech narsa chaqirilmadi)")
        return 0
    clock = SystemClock()
    llm, _usage, _guard = build_llm(settings, sf, clock)
    if isinstance(llm, DisabledLLM):
        print("SKIP: LLM o'chiq")
        return 0
    async with session_scope(sf) as s:
        user = await UserRepository(s, clock).ensure(1, tz="Asia/Tashkent", locale="uz")
        user_id = user.id
    router = Router(settings.llm_provider, settings.llm_model_cheap, settings.llm_model_strong)
    model = router.model_for(TASKS[TaskName.REMINDER_PARSE]).model

    rem_cases = REMINDER_CASES[: args.limit] if args.limit else REMINDER_CASES
    fin_cases = FINANCE_CASES[: args.limit] if args.limit else FINANCE_CASES
    est = 0.0
    for name, cases in (("reminder", rem_cases), ("finance", fin_cases)):
        if name in tasks:
            task = TASKS[TaskName.REMINDER_PARSE if name == "reminder" else TaskName.FINANCE_PARSE]
            est += estimate_usd(model, len(task.load_prompt()), [c.text for c in cases])
    print(f"provayder={settings.llm_provider} model={model} taxminiy narx ~ ${est:.4f}")
    if est > args.max_usd:
        print(f"TO'XTADI: taxmin ${est:.4f} > --max-usd ${args.max_usd}")
        return 2

    async def counter(task: str) -> tuple[int, int, float | None]:
        return await _usage_counter(sf, task)

    reports: list[Report] = []
    if "reminder" in tasks:
        reports.append(await run_reminder(llm, user_id, model, counter, rem_cases))
    if "finance" in tasks:
        reports.append(await run_finance(llm, user_id, model, counter, fin_cases))
    total = sum(r.cost_usd or 0.0 for r in reports)
    print(f"jami haqiqiy narx (llm_usage): ${total:.5f} (taxmin: ${est:.4f})")
    return _emit(reports, args)


def _emit(reports: list[Report], args: argparse.Namespace) -> int:
    for r in reports:
        print(r.render())
        print()
    if args.json:
        Path(args.json).write_text(
            json.dumps([r.summary() for r in reports], ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m tests.eval.run", description=__doc__)
    p.add_argument("--live", action="store_true", help="haqiqiy provayder (qo'lda)")
    p.add_argument("--task", choices=["all", "reminder", "finance"], default="all")
    p.add_argument("--limit", type=int, default=0, help="faqat birinchi N misol (live)")
    p.add_argument("--max-usd", type=float, default=0.25, help="taxmin shundan oshsa to'xtaydi")
    p.add_argument("--json", help="JSON hisobot fayli")
    return p.parse_args(argv)


def main() -> None:
    sys.exit(asyncio.run(main_async(parse_args())))


if __name__ == "__main__":
    main()
