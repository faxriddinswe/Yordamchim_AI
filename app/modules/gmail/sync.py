"""Inkremental sinx + pipeline.

Oqim (ARCHITECTURE 6.3):
  ID'lar (history.list yoki messages.list q=newer_than:Nd, INBOX) -> DBda borlarini tashla
  -> messages.get format=metadata (kvota limiter, parallel <=5)
  -> LOKAL sezgir filtr (fail-closed; LLM'ga yo'q) -> pre-filtr (promo/bulk/deny -> 'ignore')
  -> job-board / muhim jo'natuvchi qoidasi -> dublikat xesh (oldingi LLM tasnifi)
  -> LLM batch (<=10) yoki qoidaviy fallback -> `email_items`.
Tana HECH QACHON saqlanmaydi; snippet faqat xotirada.

Qaytarilgan `history_id` faqat hamma element DBga yozilgandan KEYIN saqlanadi (xato = qayta
urinishda dublikat yo'q: UNIQUE + ON CONFLICT DO NOTHING).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
from dataclasses import dataclass, field
from datetime import timedelta

from app.core.clock import Clock
from app.modules.gmail.classify import Classification, EmailClassifier, RuleClassifier
from app.modules.gmail.client import GmailClient
from app.modules.gmail.config import GmailSettings
from app.modules.gmail.errors import HistoryExpired
from app.modules.gmail.filters import PreFilter, SensitiveFilter
from app.modules.gmail.repository import EmailRepository, NewEmailItem, StateView
from app.modules.gmail.text import normalize, parse_sender, strip_urls
from app.modules.gmail.types import EmailMeta

log = logging.getLogger(__name__)

FETCH_CONCURRENCY = 5
HASH_LOOKBACK = timedelta(days=30)
MAX_LIST_PAGES = 20


def content_hash(salt: bytes, meta: EmailMeta) -> str:
    """HMAC-SHA256(tuz, manzil | subject | snippet): kontentni tiklab bo'lmaydi."""
    _, addr = parse_sender(meta.sender)
    raw = "\x1f".join((addr, normalize(meta.subject), normalize(meta.snippet)))
    return hmac.new(salt, raw.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass(slots=True)
class SyncResult:
    fetched: int = 0
    new: int = 0
    sensitive: int = 0
    ignored: int = 0
    important: int = 0
    llm_items: int = 0
    dedup_hits: int = 0
    full_sync: bool = False
    initial: bool = False
    history_reset: bool = False
    items: list[NewEmailItem] = field(default_factory=list)


class SyncEngine:
    def __init__(
        self,
        settings: GmailSettings,
        repo: EmailRepository,
        classifier: EmailClassifier,
        rules: RuleClassifier,
        sensitive: SensitiveFilter,
        prefilter: PreFilter,
        clock: Clock,
        hash_salt: bytes,
    ) -> None:
        self._s = settings
        self._repo = repo
        self._classifier = classifier
        self._rules = rules
        self._sensitive = sensitive
        self._pre = prefilter
        self._clock = clock
        self._salt = hash_salt

    # --- ID yig'ish ---

    async def _full_ids(self, client: GmailClient, state: StateView | None) -> list[str]:
        now = self._clock.now_utc()
        days = self._s.initial_window_days
        if state is not None and state.last_synced_at is not None:
            gap = (now - state.last_synced_at).total_seconds() / 86400
            days = min(30, max(days, int(gap) + 2))
        ids: list[str] = []
        token: str | None = None
        for _ in range(MAX_LIST_PAGES):
            page = await client.list_messages(
                query=f"newer_than:{days}d",
                label_ids=("INBOX",),
                page_token=token,
                max_results=min(100, self._s.max_messages_per_sync),
            )
            ids.extend(page.ids)
            token = page.next_page_token
            if token is None or len(ids) >= self._s.max_messages_per_sync:
                break
        return ids[: self._s.max_messages_per_sync]  # messages.list: yangidan eskiga

    async def _history_ids(self, client: GmailClient, start: str) -> tuple[list[str], str | None]:
        ids: list[str] = []
        seen: set[str] = set()
        token: str | None = None
        last_hid: str | None = None
        for _ in range(MAX_LIST_PAGES * 5):
            page = await client.list_history(start, page_token=token)
            for mid in page.message_ids:
                if mid not in seen:
                    seen.add(mid)
                    ids.append(mid)
            last_hid = page.history_id or last_hid
            token = page.next_page_token
            if token is None:
                break
        return ids[-self._s.max_messages_per_sync :], last_hid  # history: eskidan yangiga

    async def collect(
        self, client: GmailClient, state: StateView | None, result: SyncResult
    ) -> tuple[list[str], str | None]:
        if state is None or state.history_id is None:
            result.full_sync = True
            result.initial = state is None or state.last_full_sync_at is None
            profile = await client.get_profile()  # historyId OLDINDAN: bo'shliq qolmasin
            return await self._full_ids(client, state), profile.history_id
        try:
            ids, hid = await self._history_ids(client, state.history_id)
        except HistoryExpired:
            result.full_sync = True
            result.history_reset = True
            profile = await client.get_profile()
            return await self._full_ids(client, state), profile.history_id
        return ids, hid or state.history_id

    # --- yuklash ---

    async def _fetch(self, client: GmailClient, ids: list[str]) -> list[EmailMeta]:
        sem = asyncio.Semaphore(FETCH_CONCURRENCY)

        async def one(mid: str) -> EmailMeta | None:
            async with sem:
                return await client.get_metadata(mid)

        metas = await asyncio.gather(*(one(m) for m in ids))
        return [m for m in metas if m is not None]

    # --- asosiy ---

    async def run(self, user_id: int, client: GmailClient) -> SyncResult:
        result = SyncResult()
        state = await self._repo.get_state(user_id)
        ids, new_history_id = await self.collect(client, state, result)
        known = await self._repo.existing_ids(user_id, ids)
        fresh = [m for m in ids if m not in known]
        result.fetched = len(fresh)
        metas = await self._fetch(client, fresh)
        metas.sort(key=lambda m: m.received_at)
        items = await self.process(user_id, metas, result)
        now = self._clock.now_utc()
        result.new = await self._repo.add_many(user_id, items, now)
        result.items = items
        await self._repo.save_state(
            user_id, history_id=new_history_id, synced_at=now, full=result.full_sync
        )
        return result

    async def process(
        self, user_id: int, metas: list[EmailMeta], result: SyncResult
    ) -> list[NewEmailItem]:
        out: dict[str, NewEmailItem] = {}
        to_classify: list[EmailMeta] = []
        for m in metas:
            verdict = self._sensitive.check(m)
            if verdict.sensitive:
                result.sensitive += 1
                out[m.message_id] = NewEmailItem(
                    message_id=m.message_id,
                    thread_id=m.thread_id,
                    sender=None,
                    subject=None,
                    received_at=m.received_at,
                    category="ignore",
                    summary=None,
                    filter_reason=f"sensitive:{verdict.reason}"[:40],
                    sensitive=True,
                    llm_used=False,
                    tag=None,
                    content_hash=None,
                )
                continue
            rule = self._rules.job_board(m) or self._rules.important_sender(m)
            if rule is None:
                reason = self._pre.check(m)
                if reason is not None:
                    rule = Classification("ignore", "", False, None, reason)
            if rule is not None:
                out[m.message_id] = self._item(m, rule, None)
                continue
            to_classify.append(m)

        # dublikat xesh: oldingi LLM tasnifi (DB) + shu batch ichidagi takrorlar
        hashes = {m.message_id: content_hash(self._salt, m) for m in to_classify}
        cached = await self._repo.find_by_hash(
            user_id, set(hashes.values()), self._clock.now_utc() - HASH_LOOKBACK
        )
        unique: dict[str, EmailMeta] = {}
        followers: dict[str, list[EmailMeta]] = {}
        for m in to_classify:
            h = hashes[m.message_id]
            hit = cached.get(h)
            if hit is not None:
                result.dedup_hits += 1
                cls = Classification(hit.category, hit.summary or "", True, hit.tag, "dup_hash")
                out[m.message_id] = self._item(m, cls, h)
            elif h in unique:
                followers.setdefault(h, []).append(m)
            else:
                unique[h] = m
        order = list(unique.items())
        classes = await self._classifier.classify(user_id, [m for _, m in order])
        for (h, m), cls in zip(order, classes, strict=True):
            if cls.llm_used:
                result.llm_items += 1
            out[m.message_id] = self._item(m, cls, h)
            for f in followers.get(h, []):
                result.dedup_hits += 1
                out[f.message_id] = self._item(f, cls, h)
        for it in out.values():
            if it.category == "important":
                result.important += 1
            elif it.category == "ignore" and not it.sensitive:
                result.ignored += 1
        return [out[m.message_id] for m in metas if m.message_id in out]

    def _item(self, m: EmailMeta, cls: Classification, h: str | None) -> NewEmailItem:
        ignored = cls.category == "ignore"
        # P34-M3: tasdiqlanmagan jo'natuvchi -> darhol push YO'Q (faqat digestda, belgi bilan)
        silent = cls.category == "important" and not m.auth_pass
        return NewEmailItem(
            message_id=m.message_id,
            thread_id=m.thread_id,
            sender=m.sender[:200],
            subject=strip_urls(m.subject)[:300] if m.subject else "",
            received_at=m.received_at,
            category=cls.category,
            summary=None if ignored else (cls.summary[:300] or None),
            filter_reason=cls.reason,
            sensitive=False,
            llm_used=cls.llm_used,
            tag=cls.tag,
            content_hash=h,
            notified_at=self._clock.now_utc() if silent else None,
            auth_pass=m.auth_pass,
            labels=m.labels,
        )
