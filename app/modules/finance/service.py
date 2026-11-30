"""Moliya servisi: bot-ux handlerlari va scheduler faqat shu interfeysni chaqiradi.

Mazmun (summa, izoh, kategoriya nomi) LOGGA yozilmaydi: faqat event, id, chegara. Hamma metod
`UserContext` oladi va `user_id` bo'yicha izolyatsiyalangan. Vaqt `Clock` orqali, DBda UTC,
oy/hafta/kun chegarasi `ctx.tz` (Asia/Tashkent) bo'yicha.
"""

from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any, Final, Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.context import UserContext
from app.core.db import session_scope
from app.core.errors import ValidationFailed
from app.core.repositories import AuditRepository, PendingActionRepository
from app.core.tz import local_day_bounds_utc, to_local
from app.llm.client import LLMClient
from app.modules.finance.charts import render_chart
from app.modules.finance.defaults import OTHER_EXPENSE, OTHER_INCOME
from app.modules.finance.errors import BudgetNotFound, CategoryNotFound, EntryNotFound
from app.modules.finance.export import entries_to_csv
from app.modules.finance.models import Budget, FinanceCategory, FinanceEntry
from app.modules.finance.money import CURRENCIES, MAX_MINOR
from app.modules.finance.parser import FinanceParser, ParsedEntry
from app.modules.finance.reporting import build_report
from app.modules.finance.repository import FinanceRepository
from app.modules.finance.rules import scrub_note
from app.modules.finance.schemas import (
    BudgetAlertInfo,
    BudgetStatus,
    CategoryView,
    DaySummary,
    EntryPage,
    EntryView,
    FinanceReport,
    ParseOutcome,
    PeriodKind,
    RecordResult,
)
from app.modules.finance.texts import UNCATEGORIZED, fmt_budget_alert
from app.scheduler.notifier import TextSender

log = logging.getLogger(__name__)

PENDING_KIND: Final = "finance.confirm"
ALERT_THRESHOLDS: Final = (80, 100)  # ARCHITECTURE S6
SOFT_DELETE_RETENTION_DAYS: Final = 30
CATEGORY_NAME_MAX: Final = 40
_PROTECTED_CODES = frozenset({OTHER_EXPENSE, OTHER_INCOME})
_UNSET: Any = object()
Source = Literal["text", "voice", "manual", "import", "auto"]


def _view(e: FinanceEntry, names: dict[int, str]) -> EntryView:
    return EntryView(
        id=e.id,
        kind=e.kind,
        amount_minor=e.amount_minor,
        currency=e.currency,
        category_id=e.category_id,
        category_name=names.get(e.category_id) if e.category_id is not None else None,
        occurred_at=e.occurred_at,
        note=e.note,
        source=e.source,
        confidence=e.confidence,
    )


def _cat_view(c: FinanceCategory) -> CategoryView:
    return CategoryView(c.id, c.name, c.kind, c.code, c.archived)


def _clean_name(name: str) -> str:
    clean = " ".join(name.split())
    if not clean or len(clean) > CATEGORY_NAME_MAX or not clean.isprintable():
        raise ValidationFailed("kategoriya nomi noto'g'ri (1-40 belgi)", code="category_name")
    return clean


def _month_bounds(first: date, ctx: UserContext) -> tuple[datetime, datetime]:
    nxt = (first + timedelta(days=32)).replace(day=1)
    return local_day_bounds_utc(first, ctx.tz)[0], local_day_bounds_utc(nxt, ctx.tz)[0]


class FinanceService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        llm: LLMClient | None,
        sender: TextSender,
    ) -> None:
        self._sf = session_factory
        self._clock = clock
        self._parser = FinanceParser(llm)
        self._sender = sender

    # ------------------------------------------------------------------ parse
    async def parse(self, ctx: UserContext, text: str) -> ParsedEntry:
        """Matn -> ParsedEntry (DBga yozilmaydi). Kategoriya foydalanuvchi ro'yxatiga bog'lanadi."""
        parsed = await self._parser.parse(text, user_id=ctx.user_id)
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            await repo.ensure_defaults(ctx.user_id, self._clock.now_utc())
            return await self._bind_category(repo, ctx, parsed, text)

    async def _bind_category(
        self, repo: FinanceRepository, ctx: UserContext, parsed: ParsedEntry, text: str
    ) -> ParsedEntry:
        cats = await repo.categories(ctx.user_id, kind=parsed.kind)
        chosen: FinanceCategory | None = None
        if parsed.category_code is not None:
            chosen = next((c for c in cats if c.code == parsed.category_code), None)
        else:
            low = text.lower()
            for c in cats:  # foydalanuvchi qo'shgan kategoriya nomi matnda bo'lsa
                if c.code is None and re.search(rf"(?<!\w){re.escape(c.name.lower())}(?!\w)", low):
                    chosen = c
                    break
        if chosen is None:
            fallback = OTHER_EXPENSE if parsed.kind == "expense" else OTHER_INCOME
            chosen = next((c for c in cats if c.code == fallback), None)
        if chosen is None:
            return replace(parsed, category_id=None, category_name=None)
        return replace(parsed, category_id=chosen.id, category_name=chosen.name)

    async def add_from_text(
        self,
        ctx: UserContext,
        text: str,
        *,
        idempotency_key: str | None = None,
        source: Source = "text",
        trusted: bool = False,
    ) -> ParseOutcome:
        """Parse -> ishonch yetarli bo'lsa darhol yozadi. `trusted=True` (foydalanuvchi [Edit]
        orqali o'zi qayta yozgan matn): summa > 0 bo'lsa ishonchdan qat'i nazar yoziladi."""
        parsed = await self.parse(ctx, text)
        if parsed.amount_minor > 0 and (trusted or not parsed.needs_confirmation):
            return ParseOutcome(
                parsed, await self.add_parsed(ctx, parsed, source=source, key=idempotency_key)
            )
        return ParseOutcome(parsed, None)

    async def add_parsed(
        self,
        ctx: UserContext,
        parsed: ParsedEntry,
        *,
        source: Source = "text",
        key: str | None = None,
    ) -> RecordResult:
        occurred = self._clock.now_utc() + timedelta(days=parsed.day_offset)
        return await self.record(
            ctx,
            kind=parsed.kind,
            amount_minor=parsed.amount_minor,
            currency=parsed.currency,
            category_id=parsed.category_id,
            note=parsed.note,
            occurred_at=occurred,
            source=source,
            confidence=parsed.confidence,
            idempotency_key=key,
        )

    # ---------------------------------------------------------- pending (Confirm)
    async def stash(self, ctx: UserContext, parsed: ParsedEntry, *, source: Source = "text") -> str:
        """[Confirm]/[Edit] uchun: pending_actions'ga yozadi (TTL 24 soat), qisqa id qaytaradi."""
        payload = {**parsed.to_payload(), "entry_source": source}
        async with session_scope(self._sf) as s:
            return await PendingActionRepository(s, self._clock).create(
                ctx.user_id, PENDING_KIND, payload
            )

    async def confirm_pending(self, ctx: UserContext, pending_id: str) -> RecordResult | None:
        """Bir martalik claim; None = muddati o'tgan/ishlatilgan. Summa 0 -> ValidationFailed."""
        async with session_scope(self._sf) as s:
            claimed = await PendingActionRepository(s, self._clock).claim(ctx.user_id, pending_id)
        if claimed is None or claimed.kind != PENDING_KIND:
            return None
        payload = dict(claimed.payload)
        src = payload.get("entry_source")
        source: Source = "voice" if src == "voice" else "text"
        parsed = ParsedEntry.from_payload(payload)
        return await self.add_parsed(ctx, parsed, source=source, key=f"pending:{pending_id}")

    # ------------------------------------------------------------------ yozuvlar
    async def record(
        self,
        ctx: UserContext,
        *,
        kind: str,
        amount_minor: int,
        currency: str = "UZS",
        category_id: int | None = None,
        note: str | None = None,
        occurred_at: datetime | None = None,
        source: Source = "manual",
        confidence: float | None = None,
        idempotency_key: str | None = None,
    ) -> RecordResult:
        if kind not in ("income", "expense"):
            raise ValidationFailed("kind noto'g'ri", code="finance_kind")
        if not 0 < amount_minor <= MAX_MINOR:
            raise ValidationFailed("summa noto'g'ri", code="finance_amount")
        if currency not in CURRENCIES:
            raise ValidationFailed("valyuta qo'llab-quvvatlanmaydi", code="finance_currency")
        if idempotency_key is not None and len(idempotency_key) > 64:
            raise ValidationFailed("idempotency_key juda uzun", code="finance_key")
        now = self._clock.now_utc()
        when = occurred_at or now
        if when.tzinfo is None:
            raise ValidationFailed("occurred_at aware bo'lishi kerak", code="finance_time")
        clean_note = scrub_note(note)
        try:
            result = await self._insert(
                ctx, kind, amount_minor, currency, category_id, clean_note, when, source,
                confidence, idempotency_key, now,
            )  # fmt: skip
        except IntegrityError:
            if idempotency_key is None:
                raise
            async with session_scope(self._sf) as s:  # poyga: boshqa so'rov oldin yozgan
                repo = FinanceRepository(s)
                existing = await repo.entry_by_key(ctx.user_id, idempotency_key)
                if existing is None:
                    raise
                return RecordResult(
                    _view(existing, await repo.category_names(ctx.user_id)), duplicate=True
                )
        if result.duplicate:
            return result
        log.info(
            "finance_entry_added",
            extra={"event": "finance.add", "entry_id": result.entry.id, "source": source},
        )
        alerts: list[BudgetAlertInfo] = []
        if kind == "expense":
            alerts = await self._evaluate_budgets(
                ctx, category_id=category_id, currency=currency, occurred_at=when
            )
        return RecordResult(result.entry, False, tuple(alerts))

    async def _insert(
        self,
        ctx: UserContext,
        kind: str,
        amount_minor: int,
        currency: str,
        category_id: int | None,
        note: str | None,
        when: datetime,
        source: str,
        confidence: float | None,
        key: str | None,
        now: datetime,
    ) -> RecordResult:
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            await repo.ensure_defaults(ctx.user_id, now)
            names = await repo.category_names(ctx.user_id)
            if key is not None:
                existing = await repo.entry_by_key(ctx.user_id, key)
                if existing is not None:
                    return RecordResult(_view(existing, names), duplicate=True)
            if category_id is not None:
                cat = await repo.category(ctx.user_id, category_id)
                if cat is None or cat.archived or cat.kind != kind:
                    raise CategoryNotFound("kategoriya topilmadi yoki mos emas")
            entry = FinanceEntry(
                user_id=ctx.user_id, kind=kind, amount_minor=amount_minor, currency=currency,
                category_id=category_id, occurred_at=when, note=note, source=source,
                confidence=confidence, status="confirmed", idempotency_key=key,
                created_at=now, updated_at=now,
            )  # fmt: skip
            repo.add_entry(entry)
            await s.flush()
            return RecordResult(_view(entry, names))

    async def get(self, ctx: UserContext, entry_id: int) -> EntryView:
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            e = await repo.entry(ctx.user_id, entry_id)
            if e is None:
                raise EntryNotFound("yozuv topilmadi")
            return _view(e, await repo.category_names(ctx.user_id))

    async def list_entries(
        self,
        ctx: UserContext,
        *,
        start: date | None = None,
        end: date | None = None,
        kind: str | None = None,
        category_id: int | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> EntryPage:
        """`start`/`end` mahalliy sanalar (inclusive). Eng yangisi birinchi."""
        lo = local_day_bounds_utc(start, ctx.tz)[0] if start else None
        hi = local_day_bounds_utc(end, ctx.tz)[1] if end else None
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            rows, total = await repo.list_entries(
                ctx.user_id,
                start=lo,
                end=hi,
                kind=kind,
                category_id=category_id,
                limit=max(1, min(limit, 100)),
                offset=max(0, offset),
            )
            names = await repo.category_names(ctx.user_id)
            return EntryPage([_view(r, names) for r in rows], total)

    async def update_entry(
        self,
        ctx: UserContext,
        entry_id: int,
        *,
        amount_minor: int = _UNSET,
        category_id: int | None = _UNSET,
        note: str | None = _UNSET,
        day: date = _UNSET,
    ) -> RecordResult:
        """Berilgan maydonlarni o'zgartiradi (`category_id=None` = kategoriyasiz). `day` mahalliy
        sana (soat saqlanadi). Chiqim bo'lsa byudjet alertlari qayta tekshiriladi."""
        now = self._clock.now_utc()
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            e = await repo.entry(ctx.user_id, entry_id)
            if e is None:
                raise EntryNotFound("yozuv topilmadi")
            if amount_minor is not _UNSET:
                if not 0 < amount_minor <= MAX_MINOR:
                    raise ValidationFailed("summa noto'g'ri", code="finance_amount")
                e.amount_minor = amount_minor
            if category_id is not _UNSET:
                if category_id is not None:
                    cat = await repo.category(ctx.user_id, category_id)
                    if cat is None or cat.archived or cat.kind != e.kind:
                        raise CategoryNotFound("kategoriya topilmadi yoki mos emas")
                e.category_id = category_id
            if note is not _UNSET:
                e.note = scrub_note(note)
            if day is not _UNSET:
                loc = to_local(e.occurred_at, ctx.tz)
                e.occurred_at = loc.replace(year=day.year, month=day.month, day=day.day).astimezone(
                    e.occurred_at.tzinfo
                )
            e.updated_at = now
            await s.flush()
            view = _view(e, await repo.category_names(ctx.user_id))
            kind, cat_id, cur, when = e.kind, e.category_id, e.currency, e.occurred_at
        log.info("finance_entry_updated", extra={"event": "finance.update", "entry_id": entry_id})
        alerts: list[BudgetAlertInfo] = []
        if kind == "expense":
            alerts = await self._evaluate_budgets(
                ctx, category_id=cat_id, currency=cur, occurred_at=when
            )
        return RecordResult(view, False, tuple(alerts))

    async def delete_entry(self, ctx: UserContext, entry_id: int) -> bool:
        """Soft delete (30 kundan keyin retention o'chiradi). Audit: faqat id."""
        now = self._clock.now_utc()
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            e = await repo.entry(ctx.user_id, entry_id)
            if e is None:
                return False
            e.deleted_at = now
            e.updated_at = now
            await AuditRepository(s, self._clock).add(
                ctx.user_id, "finance.delete", entity="finance_entry", entity_id=str(entry_id)
            )
        log.info("finance_entry_deleted", extra={"event": "finance.delete", "entry_id": entry_id})
        return True

    async def purge_deleted(self) -> int:
        """Maintenance: soft-delete qilinganlarni 30 kundan keyin butunlay o'chiradi."""
        before = self._clock.now_utc() - timedelta(days=SOFT_DELETE_RETENTION_DAYS)
        async with session_scope(self._sf) as s:
            return await FinanceRepository(s).purge_deleted(before)

    # ------------------------------------------------------------------ kategoriyalar
    async def list_categories(
        self, ctx: UserContext, *, kind: str | None = None, include_archived: bool = False
    ) -> list[CategoryView]:
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            await repo.ensure_defaults(ctx.user_id, self._clock.now_utc())
            cats = await repo.categories(ctx.user_id, kind=kind, include_archived=include_archived)
            return [_cat_view(c) for c in cats]

    async def add_category(
        self, ctx: UserContext, name: str, kind: str = "expense"
    ) -> CategoryView:
        """Yangi kategoriya; shu nomli arxivlangani bo'lsa qayta tiklanadi."""
        if kind not in ("income", "expense"):
            raise ValidationFailed("kind noto'g'ri", code="finance_kind")
        clean = _clean_name(name)
        now = self._clock.now_utc()
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            await repo.ensure_defaults(ctx.user_id, now)
            existing = await repo.category_by_name(ctx.user_id, clean, kind)
            if existing is not None:
                if not existing.archived:
                    raise ValidationFailed("bunday kategoriya bor", code="category_exists")
                existing.archived = False
                return _cat_view(existing)
            cat = repo.add_category(ctx.user_id, clean, kind, now)
            await s.flush()
            return _cat_view(cat)

    async def rename_category(self, ctx: UserContext, category_id: int, name: str) -> CategoryView:
        clean = _clean_name(name)
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            cat = await repo.category(ctx.user_id, category_id)
            if cat is None:
                raise CategoryNotFound("kategoriya topilmadi")
            dup = await repo.category_by_name(ctx.user_id, clean, cat.kind)
            if dup is not None and dup.id != cat.id:
                raise ValidationFailed("bunday kategoriya bor", code="category_exists")
            cat.name = clean
            return _cat_view(cat)

    async def archive_category(self, ctx: UserContext, category_id: int) -> CategoryView:
        """Arxiv: yangi yozuvga berilmaydi, eski yozuvlar saqlanadi, limiti o'chadi.
        'Boshqa'/'Boshqa kirim' arxivlanmaydi (fallback)."""
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            cat = await repo.category(ctx.user_id, category_id)
            if cat is None:
                raise CategoryNotFound("kategoriya topilmadi")
            if cat.code in _PROTECTED_CODES:
                raise ValidationFailed(
                    "bu kategoriyani arxivlab bo'lmaydi", code="category_protected"
                )
            cat.archived = True
            budget = await repo.budget(ctx.user_id, category_id)
            if budget is not None:
                await s.delete(budget)
            return _cat_view(cat)

    async def unarchive_category(self, ctx: UserContext, category_id: int) -> CategoryView:
        async with session_scope(self._sf) as s:
            cat = await FinanceRepository(s).category(ctx.user_id, category_id)
            if cat is None:
                raise CategoryNotFound("kategoriya topilmadi")
            cat.archived = False
            return _cat_view(cat)

    # ------------------------------------------------------------------ byudjet
    async def set_budget(
        self,
        ctx: UserContext,
        *,
        category_id: int | None,
        limit_minor: int,
        currency: str = "UZS",
    ) -> BudgetStatus:
        """Oylik limit (`category_id=None` = umumiy chiqim). Limit o'zgarsa joriy oyning alertlari
        qayta ochiladi va darhol tekshiriladi."""
        if not 0 < limit_minor <= MAX_MINOR:
            raise ValidationFailed("limit noto'g'ri", code="finance_amount")
        if currency not in CURRENCIES:
            raise ValidationFailed("valyuta qo'llab-quvvatlanmaydi", code="finance_currency")
        now = self._clock.now_utc()
        first = to_local(now, ctx.tz).date().replace(day=1)
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            await repo.ensure_defaults(ctx.user_id, now)
            if category_id is not None:
                cat = await repo.category(ctx.user_id, category_id)
                if cat is None or cat.archived or cat.kind != "expense":
                    raise CategoryNotFound("kategoriya topilmadi yoki chiqim emas")
            b = await repo.budget(ctx.user_id, category_id)
            if b is None:
                b = Budget(
                    user_id=ctx.user_id, category_id=category_id, period="month",
                    limit_minor=limit_minor, currency=currency, updated_at=now,
                )  # fmt: skip
                s.add(b)
                await s.flush()
            else:
                if b.limit_minor != limit_minor or b.currency != currency:
                    await repo.clear_alerts(b.id, first)
                b.limit_minor, b.currency, b.updated_at = limit_minor, currency, now
            budget_id = b.id
        log.info(
            "finance_budget_set", extra={"event": "finance.budget_set", "budget_id": budget_id}
        )
        await self._evaluate_budgets(
            ctx, category_id=category_id, currency=currency, budget_id=budget_id
        )
        for st in await self.budget_overview(ctx):
            if st.budget_id == budget_id:
                return st
        raise BudgetNotFound("limit topilmadi")  # pragma: no cover

    async def remove_budget(self, ctx: UserContext, category_id: int | None) -> bool:
        async with session_scope(self._sf) as s:
            b = await FinanceRepository(s).budget(ctx.user_id, category_id)
            if b is None:
                return False
            await s.delete(b)
            return True

    async def budget_overview(self, ctx: UserContext) -> list[BudgetStatus]:
        """Joriy oy (mahalliy) bo'yicha: foiz kamayish tartibida."""
        now = self._clock.now_utc()
        first = to_local(now, ctx.tz).date().replace(day=1)
        lo, hi = _month_bounds(first, ctx)
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            names = await repo.category_names(ctx.user_id)
            out: list[BudgetStatus] = []
            for b in await repo.budgets(ctx.user_id):
                spent = await repo.sum_expenses(ctx.user_id, lo, hi, b.currency, b.category_id)
                out.append(
                    BudgetStatus(
                        b.id,
                        b.category_id,
                        names.get(b.category_id) if b.category_id is not None else None,
                        b.limit_minor,
                        spent,
                        b.currency,
                    )
                )
        return sorted(out, key=lambda x: (-x.percent, x.budget_id))

    async def _evaluate_budgets(
        self,
        ctx: UserContext,
        *,
        category_id: int | None,
        currency: str,
        occurred_at: datetime | None = None,
        budget_id: int | None = None,
    ) -> list[BudgetAlertInfo]:
        """80%/100% chegaralari. Har (budget, oy, chegara) uchun BIR marta: avval UNIQUE qatorni
        'claim' qilamiz (restart-safe), keyin yuboramiz; yuborish xatosida claim qaytariladi
        (keyingi yozuvda qayta uriniladi). Yuqori chegara kesib o'tilsa pastkisi ham claim
        qilinadi, lekin bitta (eng yuqori) xabar yuboriladi."""
        now = self._clock.now_utc()
        today = to_local(now, ctx.tz).date()
        if occurred_at is not None:
            occ = to_local(occurred_at, ctx.tz)
            if (occ.year, occ.month) != (today.year, today.month):
                return []  # o'tgan oy yozuvi joriy oy limitiga ta'sir qilmaydi
        first = today.replace(day=1)
        lo, hi = _month_bounds(first, ctx)
        pending: list[tuple[BudgetAlertInfo, int, list[int]]] = []
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            names = await repo.category_names(ctx.user_id)
            budgets = await repo.budgets_for(
                ctx.user_id, category_id=category_id, currency=currency, budget_id=budget_id
            )
            for b in budgets:
                spent = await repo.sum_expenses(ctx.user_id, lo, hi, b.currency, b.category_id)
                claimed = [
                    p
                    for p in ALERT_THRESHOLDS
                    if spent * 100 >= b.limit_minor * p
                    and await repo.claim_alert(b.id, first, p, now)
                ]
                if not claimed:
                    continue
                name = names.get(b.category_id) if b.category_id is not None else None
                top = max(claimed)
                info = BudgetAlertInfo(
                    b.id, name, top, spent, b.limit_minor, b.currency,
                    fmt_budget_alert(name, top, spent, b.limit_minor, b.currency),
                )  # fmt: skip
                pending.append((info, b.id, claimed))
        sent: list[BudgetAlertInfo] = []
        for info, bid, claimed in pending:
            try:
                await self._sender.send_text(ctx.telegram_user_id, info.message)
            except (
                Exception
            ) as exc:  # yuborilmadi: claim qaytariladi, keyingi safar qayta uriniladi
                log.warning(
                    "finance_alert_send_failed",
                    extra={"event": "finance.alert_fail", "budget_id": bid,
                           "error_type": type(exc).__name__},
                )  # fmt: skip
                async with session_scope(self._sf) as s:
                    await FinanceRepository(s).release_alerts(bid, first, claimed)
                continue
            log.info(
                "finance_budget_alert",
                extra={"event": "finance.alert", "budget_id": bid, "threshold": info.threshold_pct},
            )
            sent.append(info)
        return sent

    # ------------------------------------------------------------------ hisobot
    async def report(
        self, ctx: UserContext, kind: PeriodKind = "week", *, offset: int = 0
    ) -> FinanceReport:
        """offset=0: joriy davr (bugungacha), -1: oldingi to'liq davr."""
        today = to_local(self._clock.now_utc(), ctx.tz).date()
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            await repo.ensure_defaults(ctx.user_id, self._clock.now_utc())
            return await build_report(
                repo, user_id=ctx.user_id, tz=ctx.tz, today=today, kind=kind, offset=offset
            )

    async def report_chart(self, report: FinanceReport) -> bytes | None:
        """PNG baytlar (None = chiqim yo'q). Thread executor'da chiziladi."""
        return await render_chart(report)

    async def day_summary(self, ctx: UserContext, day: date) -> DaySummary | None:
        lo, hi = local_day_bounds_utc(day, ctx.tz)
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            rows, _ = await repo.list_entries(ctx.user_id, start=lo, end=hi, limit=None)
            names = await repo.category_names(ctx.user_id)
        if not rows:
            return None
        cur_totals: dict[str, int] = {}
        for r in rows:
            if r.kind == "expense":
                cur_totals[r.currency] = cur_totals.get(r.currency, 0) + r.amount_minor
        currency = (
            max(cur_totals, key=lambda c: (cur_totals[c], c == "UZS")) if cur_totals else "UZS"
        )
        cats: dict[int | None, int] = {}
        income = 0
        for r in rows:
            if r.currency != currency:
                continue
            if r.kind == "income":
                income += r.amount_minor
            else:
                cats[r.category_id] = cats.get(r.category_id, 0) + r.amount_minor
        top_id = max(cats, key=lambda k: cats[k], default=None)
        top_name = (names.get(top_id) if top_id is not None else UNCATEGORIZED) if cats else None
        return DaySummary(
            day=day,
            currency=currency,
            expense_minor=sum(cats.values()),
            income_minor=income,
            count=len(rows),
            top_category=top_name,
            top_category_minor=cats[top_id] if cats else 0,
        )

    async def export_csv(
        self, ctx: UserContext, *, start: date | None = None, end: date | None = None
    ) -> bytes:
        """Barcha (o'chirilmagan) yozuvlar, eskisidan yangisiga. Formula-injection himoyalangan."""
        lo = local_day_bounds_utc(start, ctx.tz)[0] if start else None
        hi = local_day_bounds_utc(end, ctx.tz)[1] if end else None
        async with session_scope(self._sf) as s:
            repo = FinanceRepository(s)
            rows, _ = await repo.list_entries(ctx.user_id, start=lo, end=hi, limit=None)
            names = await repo.category_names(ctx.user_id)
        views = [_view(r, names) for r in reversed(rows)]
        return entries_to_csv(views, ctx.tz)
