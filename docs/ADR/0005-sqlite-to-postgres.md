# ADR-0005: SQLite (hozir) -> Postgres (kerak bo'lganda) yo'li

- Holat: **Qabul qilindi** (2026-11-30)

## Kontekst
Bitta user, bitta process, kichik hajm: SQLite WAL eng arzon va oddiy (alohida server yo'q, backup = bitta fayl). Lekin keyin multi-user yoki ko'p worker kerak bo'lishi mumkin.

## Qaror
Hozir **SQLite WAL + SQLAlchemy 2.x (async, `aiosqlite`) + Alembic**. Kod va migratsiyalar Postgres'ga o'tishni arzon qiladigan qoidalarga amal qiladi:

1. Faqat SQLAlchemy Core/ORM; xom SQL faqat dialect-specific joylarda (FTS5) va `if dialect == "sqlite"` sharti bilan, Postgres ekvivalenti yonida izoh sifatida.
2. Tiplar: `BigInteger` pul uchun, `DateTime(timezone=True)` + UTC TypeDecorator, `JSON` (Postgres'da `JSONB` variant: `JSON().with_variant(JSONB, "postgresql")`), enum = `String` + `CheckConstraint`.
3. Constraint nomlash konvensiyasi `MetaData(naming_convention=...)` — Alembic Postgres'da ham barqaror nomlar beradi. SQLite ALTER cheklovi uchun Alembic `render_as_batch=True`.
4. `INSERT ... ON CONFLICT` faqat repository ichida, dialect'ga mos `insert()` (`sqlalchemy.dialects.sqlite.insert` / `postgresql.insert`) bilan helper orqali.
5. Vaqt funksiyalari DBda emas, Python'da (`Clock`), ya'ni `CURRENT_TIMESTAMP` dialect farqlari yo'q.
6. Tranzaksiyalar qisqa; scheduler claim `UPDATE ... WHERE locked_until<now` (ikkala DBda ishlaydi).
7. CI: testlar SQLite'da; qo'shimcha "postgres-compat" job (Postgres service container bilan `alembic upgrade head` + smoke testlar) — Faza 8 da yoqiladi.

## Migratsiya rejasi (trigger bo'lganda)
Triggerlar: >1 user, >1 bot/worker process, yoki DB >2 GB, yoki web dashboard.
1. Postgres konteyner qo'shish, `DATABASE_URL=postgresql+asyncpg://...`.
2. FTS: `notes.body_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', body)) STORED` + GIN indeks; `notes_fts` o'rniga repository'da dialect bo'yicha so'rov.
3. Ma'lumot ko'chirish: Alembic bilan bo'sh Postgres sxema -> jadval-jadval export/import skripti (FK tartibida), sequence'larni `setval` bilan tiklash.
4. Scheduler: claim'ni `SELECT ... FOR UPDATE SKIP LOCKED` ga almashtirish (ko'p worker).
5. Backup: `pg_dump` + `age`.

## Oqibatlar
- Hozir qo'shimcha xarajat yo'q. Postgres'ga o'tish taxminan 1-2 kunlik ish bo'lib qoladi.
