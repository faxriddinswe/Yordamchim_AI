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
