# Handoff: backend-core-engineer (Faza 1, 1-qadam: skelet)

Sana: 2026-11-30. Feature modullari, bot UX (/start, /help), LLM wrapper, Docker/CI yozilmadi.

## Nima qilindi
| Fayl | Mazmun |
|---|---|
| `pyproject.toml`, `uv.lock` | Python 3.12, uv, pinlangan versiyalar (PyPI'dan 2026-11-30 tekshirilgan): aiogram 3.34.0, aiohttp 3.14.5, aiosqlite 0.22.1, alembic 1.20.1, pydantic 2.14.4, pydantic-settings 2.16.3, sqlalchemy[asyncio] 2.1.9 (greenlet 3.5.6), tzdata 2026.6; dev: ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, pytest-asyncio 1.5.0. mypy strict (app, tests, migrations), ruff (E,F,W,I,B,UP,SIM,ASYNC,S,DTZ,RUF,C4,PT), pytest asyncio_mode=auto |
| `app/core/config.py` | `Settings` (SecretStr), `load_settings()` -> `ConfigError` (maydon nomi + sabab, QIYMATSIZ), `load_settings_or_exit()` (stderr + exit 1), `get_settings()` kesh |
| `app/core/logging.py` | JSON stdout; `RedactionFilter` (token, Bearer, karta 13-19 raqam, telefon, summa+valyuta, sezgir `extra` kalitlari: body/text/amount/subject/summary/payload/prompt/...); istisnoda faqat tur + redaksiyalangan stack |
| `app/core/db.py` | async engine, SQLite pragmalar (WAL, synchronous=NORMAL, FK ON, busy_timeout 5000), `Base` (naming convention), `UTCDateTime` (naive'ni rad etadi), `PkType`, `JsonType` (JSONB variant), `UnitOfWork` |
| `app/core/models.py` | users, settings, pending_actions, llm_usage, llm_cache, cache_entries, audit_log (DB_SCHEMA.md bo'yicha) |
| `app/core/repositories.py` | `UserRepository.ensure` (idempotent seed), `SettingsRepository`, `AuditRepository`, `dialect_insert()` (sqlite/postgres ON CONFLICT helper) |
| `app/core/{clock,tz,context,errors,health,migrate}.py` | `Clock/SystemClock/FixedClock`; UTC<->Asia/Tashkent yordamchilari; `UserContext`; xato ierarxiyasi (`AppError.code`); `/health` (`HealthService.register(name, async check)`); `ensure_schema_current(engine)` |
| `app/bot/middlewares/owner_only.py` | `OwnerOnlyMiddleware` (faqat numeric ID; begona -> jim drop, log: update_id/turi/from_user_id; from_user yo'q -> drop; owner uchun `data["user_ctx"]`) |
| `app/main.py` | settings -> logging -> DB head tekshiruvi -> owner seed -> /health (127.0.0.1:8080) -> long polling. Feature routerlari ulanmagan |
| `app/models.py` | Barcha modellar agregatori (Alembic va testlar uchun). Yangi modul `models.py` yaratsa shu yerga import qo'shadi |
| `alembic.ini`, `migrations/` | Async env (`render_as_batch`, `compare_type`), revision `0001` (7 core jadval). URL: `DATABASE_URL` env yoki `sqlalchemy.url` |
| `.env.example` | Qiymatsiz |
| `tests/` | 40 test: config, tz/clock, whitelist, logging redaction, db/pragmas/repos, migratsiya (upgrade -> `alembic check` -> downgrade), health |

## Qanday ishlatish
```
uv sync
cp .env.example .env   # serverda to'ldirish
uv run alembic upgrade head      # entrypoint/Docker shuni main'dan OLDIN bajarsin
uv run python -m app.main
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```
Yangi migratsiya: `uv run alembic revision --autogenerate -m "..."` (DATABASE_URL berilgan bo'lishi kerak); `env.py` `UTCDateTime`ni `sa.DateTime(timezone=True)` qilib yozadi. FTS5 (notes) va triggerlar `op.execute()` bilan, `if bind.dialect.name == "sqlite"` sharti bilan (notes egasi).

## Boshqa agentlar uchun eslatma
- `main.py` migratsiyani AVTOMATIK ishga tushirmaydi, faqat head tekshiradi (xato bo'lsa exit 1). devops: konteyner entrypoint'ida `alembic upgrade head`.
- `scheduled_jobs`, `reminders`, ... jadvallarini tegishli agent qo'shadi (yangi revision, `down_revision="0001"` zanjirda).
- Handler'da owner uchun `user_ctx: UserContext` (aiogram data) olinadi.
- Log: nazorat qilinmaydigan matnni `extra`ga bermang; sezgir kalit nomlari avtomatik `[REDACTED]`. Xabar tanasini logga umuman yozmang.
- `sqlalchemy[asyncio]` kerak (2.1 da greenlet default emas). Postgres uchun keyin `asyncpg` qo'shiladi (0.32.0 PyPI'da bor, hozir qo'shilmadi).
- ruff `DTZ` yoqilgan: `datetime.now()` taqiqlangan, faqat `Clock`.

## # VERIFY ro'yxati
1. `aiosqlite 0.22.1` + `sqlalchemy 2.1.9` kombinatsiyasi lokal testlarda ishladi; production Docker image'da SQLite versiyasi (FTS5 `remove_diacritics 2` uchun >= 3.27) hali tekshirilmagan (notes egasi).
2. UZS minor unit = 2 (ISO 4217) tasdiqlanmagan (finance egasi).
3. Postgres yo'li (`asyncpg`, `JSONB` variant, `BigInteger` PK identity) faqat sxema darajasida; Postgres'da migratsiya ishga tushirilmadi (Faza 8 CI "postgres-compat").
4. Redaction regexlari (summa/karta/telefon) evristik; yolg'on musbat/manfiy bo'lishi mumkin. Asosiy himoya: sezgir ma'lumotni logga bermaslik.
5. aiogram `dp.update.outer_middleware` tartibi: `UserContextMiddleware` (event_from_user) bizdan oldin ulanadi (aiogram 3.34.0 manbasida tekshirildi, `Dispatcher.__init__`). aiogram yangilanganda qayta tekshirish. Real Telegram bilan end-to-end sinalmadi (token yo'q; soxta token bilan Unauthorized -> exit 1 ishlashi tekshirildi).
6. `/health` HTTP serveri `aiohttp` ga tayanadi (aiogram'ning transitiv bog'liqligi, alohida pin qilindi).

## Ochiq xavflar
- `alembic upgrade head` CLI SQLite'da WAL pragmasini o'rnatmaydi (faqat ilova engine'i); WAL baribir fayl darajasida saqlanadi, muammo emas.
- SQLAlchemy 2.1.x yangi minor: kelajakda API farqlari bo'lsa 2.0.x ga tushirish mumkin.
- `main.py` da scheduler, alerts, error middleware hali yo'q (keyingi qadamlar).
- Haqiqiy token/owner ID kerak: Q7, Q8 (`OPEN_QUESTIONS.md`), ishga tushirishdan oldin serverdagi `.env` ga.


## Phase 1 review tuzatishlari (M3-M5 va kichiklar)
- **M3**: `ConfirmCb.pending_id` endi `str`; `cf:<action>:<id>:<owner_id>` 64 bayt ichida (testda eng yomon holat). `PendingActionRepository` (`app/core/repositories.py`): `create(user_id, kind, payload, ttl=15 daq)` -> 12 belgili base32 id (`new_pending_id`), `claim(user_id, id)` -> `ClaimedAction | None` (bitta atomik `UPDATE ... WHERE consumed_at IS NULL AND expires_at > now RETURNING`; ikkinchi claim, begona user, muddati o'tgani -> None), `purge_expired()` (muddati o'tgan + ishlatilganlarni o'chiradi, sonini qaytaradi; scheduler chaqiradi).
- **M4**: `pytest-cov==7.1.0` dev guruhda (PyPI'da tekshirildi, coverage 7.18.0 uv.lock orqali), uv.lock yangilandi. CI: `pytest -q --cov=app/core --cov-report=term-missing --cov-fail-under=80` (action pinlari tegilmadi). O'lchangan `app/core` coverage: **96.71%** (past: db.py 88%, kam qismi pragma/UoW xato yo'llari). Jami 119 test.
- **M5**: `JsonFormatter` istisno matni va traceback matnini YOZMAYDI; faqat `exc_type` va `exc_frames` (`dir/file.py:line:funksiya`, oxirgi 25 ta). `on_error` handler `exc_frames` ni `extra` orqali yozadi (istisno obyekti recordga qo'yilmaydi). Test: maxfiy qatorli ValueError logga tushmaydi.
- **main.py**: health server, Bot, build_llm, set_my_commands, polling bitta try/finally ichida (xatoda `runner.cleanup()` va `bot.session.close()`); test bor. `build_dispatcher` haqiqiy yo'l testi (begona update `feed_update` orqali handlerga yetmaydi). Haqiqiy HTTP /health 200 va 503 testi (port 0).
- **tz.local_to_utc**: DST fold -> birinchi (fold=0), gap -> oldinga siljitiladi (02:30 -> 03:30); hujjatlashtirildi va testlandi (America/New_York). Tashkentda DST yo'q.
- **i18n**: `error.unsupported` ishlatiladi: matn bo'lmagan kontent (`~F.text`) uchun fallback handler (oxirgi router; ovoz va h.k. feature routerlari fallback'dan oldin ulanishi shart).
- Eslatma: `app/llm/` ga tegilmadi.


## Security review tuzatishlari (2026-11-30)
- **M-1**: `app/core/logging.py`: token regex `(?<![A-Za-z0-9])(?:bot)?\d{5,}:...` (URL `/bot<token>/` ham); `AIza`+30 belgi ajratuvchisiz; `sk-`/`sk-ant-`/`sk-proj-`; `ghp_/github_pat_`; umumiy >=32 belgili harf+raqam aralash token. `register_secrets()`: runtime'da `SecretStr` qiymatlari (bot token, Fernet kalit, 3 ta API kalit) literal almashtiriladi (`main.py` `_runtime_secrets`). Testlar `tests/test_logging.py`.
- **M-2**: `Settings`: `APP_ENV=prod` + `LOG_LEVEL=DEBUG` -> fail-fast xato. `setup_logging(level, prod=, secrets=)`: prod'da root >= INFO; `anthropic, openai, httpx, httpcore, aiohttp, google, google_genai` loggerlari HAR DOIM >= WARNING (dev'da ham: DEBUG prompt/URL oqishi). Testlar `test_config.py`, `test_logging.py`.
- **M-5**: `OwnerOnlyMiddleware`: `event_chat.type == "private"` shart; chat yo'q yoki guruh/kanal -> jimgina drop (log'da faqat `reason`, mazmun/chat id yo'q). Fail-closed: chat'siz update (masalan inline_query, eski callback) ham tashlanadi. Eslatma bot-ux: `start_polling(allowed_updates=[...])` va BotFather `/setjoingroups` -> Disable hali ularning ishi (main.py'dagi polling chaqiruviga tegmadim).
- **L-1**: begona ID log'da `user_hash` (HMAC-SHA256, 12 hex; kalit `sha256("user-id-hash:v1:"+APP_ENCRYPTION_KEY)`, `derive_hash_key`). Drop log'i rate-limit: daqiqada 1 yozuv, `suppressed` hisoblagichi bilan. Kalit berilmasa (testlar) tasodifiy per-process.
- **L-7**: allaqachon bajarilgan: `new_pending_id()` `secrets.token_bytes(8)` dan 12 belgili base32 (`app/core/repositories.py`), TTL 15 daq, `claim` atomik bir martalik. Ketma-ket int emas (`ConfirmCb.pending_id: str`). O'zgarish kerak emas.
- Boshqa Low'lar (L-2..L-6 llm, L-8/L-9 devops) mening hududimda emas.
- # VERIFY: umumiy uzun-token regex'i yolg'on musbat berishi mumkin (>=32 belgili harf+raqam so'z, masalan sha256 hex log'ga tushsa maskalanadi) - ataylab.
- Natija: ruff check/format, mypy strict toza; 129 test yashil; `app/core` coverage 96.8% (chegara 80%).


# Faza 2: Qaydlar moduli (F5) + /wipe registry (2026-11-30)

## Nima qilindi
| Fayl | Mazmun |
|---|---|
| `app/modules/notes/models.py` | `Note(id, user_id, body, search_text, created_at, updated_at)`, `NoteTag(note_id, tag)`; `app/models.py` ga `notes_models` qo'shildi |
| `migrations/versions/20261130_0003_notes.py` | `0003`, `down_revision="0002"`. Jadvallar + FTS5 `notes_fts` (`unicode61 remove_diacritics 2`, external content) + 3 trigger (ai/ad/au, 'delete' buyrug'i bilan). FTS qismi faqat SQLite. Downgrade triggerlar/FTS'ni ham olib tashlaydi |
| `migrations/env.py` | `include_object`: `notes_fts*` (virtual + shadow jadvallar) autogenerate/`alembic check` dan chiqarildi |
| `app/modules/notes/text.py` | `normalize_text` (NFC, casefold, apostroflar `' ` ´ ʻ ʼ ‘ ’ ′` OLIB TASHLANADI: "o'zbek"="oʻzbek"="ozbek"), `extract_note_text`, `extract_tags`, `split_query`, `build_fts_query` |
| `app/modules/notes/repository.py`, `service.py` | DB va servis |
| `app/core/wipe.py` | `WipeRegistry` |
| `tests/test_notes.py` | 40+ test: kirill/lotin/apostrof/diakritik, in'ektsiya (20 payload), user izolyatsiyasi, teg, o'chirish, FTS sinxron (update/delete), log'da mazmun yo'q, migratsiya, wipe |

DB_SCHEMA'dan chetlanish: FTS ustuni `body` emas, `search_text` (apostrof-normalizatsiya qilingan nusxa; external content shu ustundan o'qiydi). DB_SCHEMA.md ni solution-architect yangilasin.

## Servis interfeysi (bot-ux uchun)
`NotesService(session_factory, clock)`; hamma metod `user_id` oladi; natija `Note(id, body, tags, created_at[UTC])`.
- `await save(user_id, body, *, tags=())` -> `Note`. `#teg` matndan avtomatik (kichik harf, max 10, 32 belgi). Bo'sh -> `ValidationFailed(code="note_empty")`, >4000 belgi -> `note_too_long`.
- `await save_from_message(user_id, text)` -> `Note | None`. Qoida: prefiks `saqla|saqlash|сақла|сақлаш|сохрани|сохранить|save|qayd` + MAJBURIY `:` (yoki `：`) + bo'sh bo'lmagan matn; registr farqsiz, ko'p qatorli matn saqlanadi. `Saqla sut` (ikki nuqtasiz) saqlanMAYDI (None) - "saqlab qo'y" kabi oddiy gaplar tasodifan qayd bo'lmasin. None bo'lsa handler boshqa oqimga o'tadi.
- `await search(user_id, query, *, limit=10, tag=None)` -> `list[Note]` (bm25 tartibi). So'zlar AND, oxirgisi prefiks; `#teg` so'rovda filtr; faqat teg bo'lsa tegli ro'yxat; bo'sh so'rov -> `[]`. Foydalanuvchi matni hech qachon FTS5 sintaksisi emas: faqat `\w` so'zlar, har biri `"..."` ichida, bind parametr. `OR/AND/NOT/NEAR` oddiy so'z.
- `list_recent(user_id, *, limit=10, offset=0, tag=None)`, `get(user_id, id)`, `tags(user_id) -> [(tag, count)]`, `delete(user_id, id) -> bool`, `delete_all(user_id) -> int`.
- Vaqtni ko'rsatishda `app.core.tz` bilan `users.tz` ga o'tkazing.
- Log: faqat `note_saved/note_deleted/notes_wiped` + id/soni; matn, so'rov, teg nomlari yo'q (testlangan).

## /wipe registry (`app/core/wipe.py`)
`WipeRegistry.register(name, async fn(user_id) -> int)`, `.names`, `await .wipe(user_id, only=None) -> WipeReport(deleted, failed, ok)`. Noma'lum nom -> `ValidationFailed`; bitta modul xatosi qolganlarini to'xtatmaydi (`failed[name]` = faqat istisno TURI). Funksiyalar idempotent bo'lsin. Oqim (ARCHITECTURE 8): tugma + "WIPE" -> backup (devops) -> `registry.wipe` -> `AuditRepository.add("wipe", entity=",".join(names))`.
Ulash (main.py'ga men tegmadim: parallel agentlar o'zgartirmoqda; ulash 5 qator):
```python
registry = WipeRegistry()
notes = NotesService(session_factory, clock)
notes.register_wipe(registry)  # "notes"


async def _wipe_llm_cache(_uid: int) -> int:
    return await llm_cache_store.clear()


registry.register("llm_cache", _wipe_llm_cache)  # llm-engineer: store.clear() bor
```
Boshqa modullar (reminders, finance, gmail, ...) o'zi `registry.register(...)` qiladi. Eslatma: `llm_cache.clear()` user-scoped emas (hozir bitta owner).

## Tekshiruv
ruff (app/modules, app/core, tests, migrations), mypy strict toza; 216 test yashil; coverage app/core+app/modules 98%.
`app/llm/sanitize.py:68` da ruff E501 bor (llm-engineer hududi, tegmadim).

## # VERIFY / ochiq xavflar
1. **Migratsiya zanjiri**: `0003.down_revision="0002"`, lekin `0002` (scheduler-reminders) fayli hali yo'q edi. Vaqtinchalik stub bilan zanjir (upgrade -> check -> downgrade base, single head) tekshirildi va stub O'CHIRILDI. Hozir `tests/test_migrations.py` va `test_migration_fts_objects` 0002 paydo bo'lguncha yiqiladi. 0002 qo'shilgach: `uv run pytest tests/test_migrations.py tests/test_notes.py`; revision id aynan `"0002"` va `down_revision="0001"` bo'lishi kerak, aks holda 0003 ni to'g'rilang.
2. Kirill <-> lotin transliteratsiya qidiruvi YO'Q ("Тошкент" lotincha "toshkent" ni topmaydi). Kerak bo'lsa alohida qaror.
3. `remove_diacritics 2` kirill harflarga ta'siri tekshirilmagan (ikki tomon bir xil normalizatsiya qilingani uchun mos keladi; `й`/`ё` bir xil ishlaydi).
4. Postgres: qidiruv `DatabaseError` ko'taradi, FTS migratsiya qismi o'tkazib yuboriladi (tsvector keyingi faza, ADR-0005).
5. Qayd mazmuni DB'da ochiq (shifrlanmagan); backup age bilan shifrlanadi (devops). Karta-ga o'xshash raqamlar qaydlarda maskalanmaydi (egasining erkin matni).
6. Teg filtri bilan qidiruvda `limit` SQL ichida qo'llanadi (to'g'ri); katta bazada bm25 + `LIKE` yo'q, tezlik muammosi kutilmaydi.

## /wipe: modullar ulandi (2026-11-30, ikkinchi o'tish)
- Yagona yig'ish joyi: `app.wiring.build_wipe_registry(session_factory, *, notes, llm_cache, report_settings, jobs) -> WipeRegistry` (faqat shu funksiya `wiring.py` ga qo'shildi; main.py'ga tegilmadi). bot-ux `/wipe` handleri uchun shuni chaqirib `registry.wipe(user_id)` ishlatadi; `llm_cache` = `LLMCacheStore` (`clear()` bor), `jobs` = `scheduler.repo`, `report_settings` = `SchedulerRuntime.report_settings`.
- Nomlar: `llm_cache, notes, pending_actions, reminders, reports, scheduled_jobs`. Har modul o'z `register_wipe` ini beradi: `app/modules/reminders/wipe.py`, `app/modules/reports/wipe.py` (`ReportSettings.reset`), `app/scheduler/wipe.py` (`JobRepository.delete_wipeable`), `app/core/wipe.py::register_core_wipe`, notes (`NotesService.register_wipe`).
- Qarorlar: (1) `llm_usage` o'chirilmaydi: byudjet qo'riqchisi va narx hisobi manbai, mazmun yo'q. (2) `scheduled_jobs` faqat `reminders.*` va bir martalik joblarni o'chiradi, `maintenance.*` hech qachon. (3) Hisobot joblari o'chirilmaydi, `reports` wipe ularni defaultga (08:00/20:00, yoqilgan) qaytaradi va `report.*`/`weather.*` sozlamalarini tozalaydi; o'chirilsa hisobotlar restartgacha jim qolardi (`ensure_jobs` faqat startda). (4) `audit_log` qoladi (wipe izi).
- Testlar: `tests/test_wipe_modules.py` (har modul, tizim joblari qoladi, user izolyatsiyasi, bitta xato boshqasini to'xtatmaydi, idempotentlik).
- `ruff format --check .` butun repoda toza; mypy strict toza; 405 test yashil.

## Faza 2 xavfsizlik tuzatishlari (P2-M1, P2-L1, P2-L2)

- **P2-M1.** `app/core/db.py`: `PRAGMA secure_delete=ON` majburlanadi; `wal_checkpoint_truncate(factory)` (SQLite; Postgres'da no-op; band/xatoda False, wipe'ni buzmaydi). `NotesRepository.fts_optimize()` (`INSERT INTO notes_fts(notes_fts) VALUES('optimize')`, faqat SQLite va `notes_fts` mavjud bo'lsa) `NotesService.delete`/`delete_all` da o'chirish tranzaksiyasida chaqiriladi, so'ng checkpoint. Registry `wipe()` oxirida ham checkpoint. Test (`tests/test_notes.py`): 20 noyob token yozilib, o'chirilgach DB + `-wal` + `-shm` baytlarida 0 ta qoladi (delete_all va /delnote rejimlari; sinov avval tokenlar faylda borligini tasdiqlaydi). `optimize` tanlandi (`rebuild` kerak bo'lmadi).
- **P2-L1.** `/wipe reminders` endi `pending_actions` (`kind LIKE 'reminder.%'`, shu user) va `llm_cache` (`task='reminder_parse'`) ni ham o'chiradi. Asos: llm_cache kaliti xesh va user-scoped emas, matn bo'yicha tanlab bo'lmaydi, shuning uchun shu vazifaning butun keshi tozalanadi (boshqa vazifalar keshi qoladi). Qayd'lar LLM'ga va pending'ga umuman tushmaydi, shuning uchun `/wipe notes` uchun qo'shimcha tozalash kerak emas. `/wipe all` da `llm_cache`/`pending_actions` modullari baribir hammasini o'chiradi. Test: `test_reminders_wipe_clears_pending_and_parse_cache`.
- **P2-L2.** `WipeRegistry.configure_audit(session_factory, clock=None)`; `wipe()` har modul uchun `audit_log` yozadi: `action="wipe"`, `entity=<modul nomi>`, `entity_id="ok"|"failed"` (mazmunsiz; `entity` 64 belgi limiti tufayli modul boshiga alohida qator). `WipeReport.audited` qo'shildi. `build_wipe_registry` audit'ni avtomatik sozlaydi (`clock` ixtiyoriy parametr, `app/main.py` o'zgartirilmadi: default `SystemClock`). `wipe_flow.py` da minimal o'zgarish: audit faqat `report.audited` False bo'lsa yoziladi (aks holda ikki baravar yozilmasin). Test: `test_registry_audit_ok_and_failed`.
- **Ochiq:** backup hook xatosi (`wipe.backup_failed`) hali `audit_log` ga yozilmaydi: u `wipe_flow.py` (bot-ux) darajasida, registry'ga kirmaydi. Taklif: bot-ux `audit.add(user, "wipe.backup_failed", entity="all")`. `main.py` dan `build_wipe_registry(..., clock=clock)` uzatilsa yaxshi (devops/main egasi).
- **Eslatma:** FTS segmentlari orasidagi eski tokenlar `optimize` bilan tozalanadi; `secure_delete` bo'lmasa yetarli emas, shuning uchun ikkalasi ham majburiy. Backup'lar (8 haftagacha) bu o'zgarishdan ta'sirlanmaydi (P2-L6).
- Holat: pytest 462 passed, 1 failed (`test_wipe_backup_failure_blocks`: bot-ux/devops backup matni "Zaxira" o'rniga "Yangi backup..." deb o'zgartirilgan, mening o'zgarishimga aloqasi yo'q); ruff: faqat `app/core/backup_status.py:82,84` E501 (boshqa agent); mypy strict toza.
