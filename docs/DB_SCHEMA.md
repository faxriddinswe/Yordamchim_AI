# DB sxemasi (ERD + jadvallar)

> Holat: Faza 0 dizayn. Implementatsiya: SQLAlchemy 2.x declarative + Alembic. Migratsiyalar Postgres-mos bo'lishi shart (`ADR/0005`).

## Umumiy konvensiyalar
- PK: `id INTEGER` autoincrement (SQLite `INTEGER PRIMARY KEY`; Postgres `BIGINT GENERATED ... AS IDENTITY`). Tashqi ID'lar alohida ustunda.
- Vaqt: hamma `*_at` ustunlari **UTC**, SQLAlchemy `DateTime(timezone=True)`; SQLite'da ISO-8601 matn sifatida saqlanadi, custom `UTCDateTime` TypeDecorator naive datetime'ni rad etadi.
- Pul: `amount_minor BIGINT` (integer, float yo'q) + `currency CHAR(3)`. UZS uchun minor unit 2 (ISO 4217, # VERIFY), ya'ni 25 000 so'm = 2 500 000.
- Enum: `String` + CHECK constraint (native enum emas, Postgres migratsiyasini osonlashtiradi).
- JSON: SQLAlchemy `JSON` (SQLite TEXT, Postgres JSONB variant orqali).
- Soft delete faqat `finance_entries` da (`deleted_at`), qolganlarida hard delete.
- Har user-owned jadvalda `user_id` FK -> `users.id` `ON DELETE CASCADE`, va `user_id` bilan boshlanuvchi indeks.
- Maxfiylik: email body, karta raqami, CVV, OAuth token ochiq holda HECH QAYERDA saqlanmaydi.

## ERD

```mermaid
erDiagram
  users ||--o{ settings : has
  users ||--o{ reminders : has
  reminders ||--o{ reminder_fires : schedules
  users ||--o{ scheduled_jobs : owns
  users ||--o{ pending_actions : has
  users ||--o{ notes : has
  notes ||--o{ note_tags : tagged
  users ||--o{ finance_categories : defines
  finance_categories ||--o{ category_aliases : matches
  finance_categories ||--o{ finance_entries : classifies
  users ||--o{ finance_entries : records
  users ||--o{ budgets : sets
  finance_categories ||--o{ budgets : limits
  budgets ||--o{ budget_alerts : fires
  users ||--o{ oauth_tokens : stores
  users ||--|| gmail_sync_state : tracks
  users ||--o{ email_items : receives
  users ||--o{ resume_profiles : has
  vacancies ||--o{ vacancy_evaluations : scored
  users ||--o{ vacancy_evaluations : owns
  vacancies ||--o{ applications : applied
  users ||--o{ applications : owns
  applications ||--o{ application_events : logs
  email_items ||--o{ application_events : evidences
  users ||--o{ monitor_targets : owns
  monitor_targets ||--|| monitor_state : state
  monitor_targets ||--o{ github_seen : seen
  users ||--o{ llm_usage : spends
  users ||--o{ audit_log : audits

  users {
    int id PK
    bigint telegram_user_id UK
    string tz
    string locale
    datetime created_at
  }
  settings {
    int user_id PK
    string key PK
    json value
    datetime updated_at
  }
  reminders {
    int id PK
    int user_id FK
    string text
    datetime due_at "joriy occurrence"
    string tz "yaratilgandagi user tz"
    string rrule "nullable, FREQ=..;INTERVAL=n;BYDAY=.."
    datetime series_start_at "nullable, takroriy anker"
    json offsets "[-1440,-60,0]"
    string status "active|fired|done|cancelled"
    string idempotency_key "nullable, UNIQUE(user_id,key)"
    datetime created_at
    datetime updated_at
  }
  reminder_fires {
    int id PK
    int reminder_id FK
    int offset_minutes
    datetime fire_at
    string status "pending|sent|skipped|failed"
    int attempts
    datetime locked_until
    datetime sent_at
    bigint tg_message_id
    bool is_snooze
  }
  scheduled_jobs {
    int id PK
    int user_id FK
    string kind
    string ref_id "NOT NULL default '', e.g. monitor_target id"
    string cron "nullable: HH:MM yoki HH:MM@mon,thu"
    int interval_seconds "nullable"
    datetime next_run_at
    datetime last_run_at
    datetime locked_until
    string last_status
    string last_error_code
    int misfire_grace_seconds "NULL = coalesce"
    int attempts "ketma-ket xato (retry)"
    bool enabled
  }
  pending_actions {
    string id PK "short random"
    int user_id FK
    string kind
    json payload
    datetime expires_at
    datetime consumed_at
  }
  notes {
    int id PK
    int user_id FK
    text body "asl matn (ko'rsatish uchun)"
    text search_text "normalize_text(body); FTS5 shuni indekslaydi"
    datetime created_at
    datetime updated_at
  }
  note_tags {
    int note_id PK
    string tag PK
  }
  finance_categories {
    int id PK
    int user_id FK
    string name
    string kind "income|expense"
    bool archived
  }
  category_aliases {
    int id PK
    int category_id FK
    string alias
  }
  finance_entries {
    int id PK
    int user_id FK
    string kind "income|expense"
    bigint amount_minor
    string currency
    int category_id FK
    datetime occurred_at
    string note
    string source "text|voice|manual|import|auto"
    float confidence
    string status "pending|confirmed"
    string idempotency_key UK
    datetime created_at
    datetime updated_at
    datetime deleted_at
  }
  budgets {
    int id PK
    int user_id FK
    int category_id FK "nullable = total"
    string period "month|week"
    bigint limit_minor
    string currency
    date effective_from
  }
  budget_alerts {
    int id PK
    int budget_id FK
    date period_start
    int threshold_pct
    datetime sent_at
  }
  oauth_tokens {
    int id PK
    int user_id FK
    string provider "google"
    blob token_encrypted
    string scopes
    datetime access_expires_at
    datetime refresh_obtained_at
    datetime updated_at
  }
  gmail_sync_state {
    int user_id PK
    string history_id
    datetime last_synced_at
    string last_error_code
  }
  email_items {
    int id PK
    int user_id FK
    string gmail_message_id
    string thread_id
    string sender
    string subject
    datetime received_at
    string category "important|other|ignore"
    string summary "<=300 belgi"
    string filter_reason "nullable, lokal filtr"
    bool llm_used
    string tag "nullable: job_alert|job_reply|..."
    datetime notified_at
    datetime created_at
  }
  resume_profiles {
    int id PK
    int user_id FK
    int version
    text resume_text
    json filters
    datetime created_at
  }
  vacancies {
    int id PK
    string source "hh_email|hh_api|manual"
    string external_id
    string url
    string title
    string company
    bigint salary_from_minor
    bigint salary_to_minor
    string salary_currency
    string area
    datetime published_at
    string content_hash
    datetime fetched_at
  }
  vacancy_evaluations {
    int id PK
    int user_id FK
    int vacancy_id FK
    int resume_version
    bool rule_passed
    string rule_reason
    int score
    json reasons
    string model
    datetime created_at
  }
  applications {
    int id PK
    int user_id FK
    int vacancy_id FK
    string status
    text cover_letter
    datetime decided_at
    datetime applied_at
    datetime status_changed_at
  }
  application_events {
    int id PK
    int application_id FK
    string event
    int email_item_id FK "nullable"
    datetime at
  }
  monitor_targets {
    int id PK
    int user_id FK
    string kind "http|github_repo"
    string target "url yoki owner/repo"
    int interval_seconds
    int fail_threshold
    int cooldown_seconds
    int timeout_seconds
    int expected_status
    bool enabled
  }
  monitor_state {
    int target_id PK
    string status "unknown|up|down"
    int consecutive_failures
    datetime last_checked_at
    datetime last_change_at
    datetime last_alert_at
    int last_latency_ms
    string last_error_code
    string etag "github"
  }
  github_seen {
    int target_id PK
    string item_kind PK "issue|pr|run"
    string item_id PK
    datetime seen_at
  }
  llm_usage {
    int id PK
    int user_id FK
    datetime at
    string provider
    string model
    string task
    string tier
    int input_tokens
    int output_tokens
    int cached_input_tokens
    bigint cost_usd_micros
    bool cache_hit
    int latency_ms
    string status "ok|invalid_json|error|budget_blocked"
  }
  llm_cache {
    string key PK "sha256"
    string task
    string prompt_version
    string model
    json response
    int hits
    datetime created_at
    datetime expires_at
  }
  cache_entries {
    string key PK
    json value
    datetime expires_at
  }
  audit_log {
    int id PK
    int user_id FK
    datetime at
    string action
    string entity
    string entity_id
  }
```

## Jadvallar bo'yicha izohlar, constraint va indekslar

### users / settings
- `users.telegram_user_id` UNIQUE. Startda `OWNER_TELEGRAM_ID` bo'yicha upsert (seed).
- `settings` kalitlari (misol): `report.morning_time="08:00"`, `report.evening_time="20:00"`, `jobs.score_threshold=70`, `retention.email_days=90`, `llm.budget_usd=3`. Default qiymatlar kodda (`app/core/defaults.py`), DBda faqat override.

### reminders / reminder_fires
- `reminder_fires` UNIQUE(`reminder_id`, `offset_minutes`, `fire_at`) — restart yoki dublikat yaratishda ikki marta yuborilmaydi.
- Indeks: `reminder_fires(status, fire_at)` — due-checker so'rovi uchun.
- Snooze = yangi `reminder_fires` qatori (`offset_minutes=0`, `is_snooze=true`, yangi `fire_at`). Bir martalik: eski pending fire'lar `skipped`, `due_at` suriladi; takroriy: seriya buzilmaydi, qo'shimcha fire. Bir xil (reminder, offset, fire_at) qator qayta tiriltiriladi (UNIQUE).
- Status: `active` (rejada) -> `fired` (bir martalik, hamma fire tugadi; done/snooze kutilmoqda) -> `done`. O'chirish = hard delete (CASCADE); `cancelled` hozir ishlatilmaydi.
- Takroriy: `rrule` = RFC 5545 qismi (`FREQ=DAILY|WEEKLY|MONTHLY|YEARLY`, `INTERVAL`, `BYDAY` faqat WEEKLY). Occurrence'lar `series_start_at` ankeridan hisoblanadi (oy oxiri siljimaydi). Keyingi occurrence: joriy occurrence'ning snooze bo'lmagan fire'lari tugaganda (`max(now, due_at)` dan keyingisi: o'tib ketganlar coalesce).
- `offsets` (daqiqa, <=0, <=5 ta) reminder bo'yicha sozlanadi; kun karrali offset mahalliy devor soatida, qolgani mutlaq daqiqada (DST).

### scheduled_jobs
- Recurring tizim joblari: `gmail.sync`, `jobs.ingest`, `reports.morning`, `reports.evening`, `monitor.check` (har target uchun bitta qator, `ref_id`), `github.poll`, `maintenance.retention`, `maintenance.backup`, `llm.budget_check`.
- UNIQUE(`user_id`, `kind`, `ref_id`) (`ref_id` NOT NULL, standart `''`). Indeks: `(enabled, next_run_at)`.
- `cron` formati: `HH:MM` (har kuni) yoki `HH:MM@mon,thu` (haftalik) — croniter kerak emas. `cron` va `interval_seconds` ikkalasi NULL = bir martalik (`schedule_once`, bajarilgach `enabled=false`).
- `misfire_grace_seconds`: son = shundan ko'p kechiksa davr SKIP; NULL = coalesce (bir marta bajariladi). `attempts` ketma-ket xatolar (retry 60s/120s/..., `max_attempts` dan keyin keyingi davr + alert). `locked_until` = lease; yakunlash compare-and-set (`locked_until` o'zgarmagan bo'lsa).
- `cron` Asia/Tashkent bo'yicha talqin qilinadi (`users.tz`), `next_run_at` UTC'da saqlanadi.

### pending_actions
- Inline tugma payload'lari ([Confirm]/[Edit]/[Snooze]/[Mark applied]/[Skip]). `id` 10-12 belgili tasodifiy (base32), callback_data = `"<kind_short>:<id>"`.
- `consumed_at` bir martalikni ta'minlaydi (double-click himoyasi).

### notes + FTS5
- `notes.body` = asl matn; `notes.search_text` NOT NULL = `normalize_text(body)` (apostrof U+0027/U+02BB/U+2019 -> `'`, kichik harf va h.k.). FTS5 `content='notes'` tashqi kontent rejimida bo'lgani uchun normalizatsiyalangan matn alohida ustunda turishi shart (`body` indekslanmaydi). Servis har yozishda ikkalasini birga yangilaydi.
- `note_tags` PK(`note_id`, `tag`), `tag` kichik harfda, FK `ON DELETE CASCADE`; indeks `ix_note_tags_tag(tag)`. Indeks `ix_notes_user_id_created_at(user_id, created_at)`.
- FTS5 (faqat SQLite, migratsiya `0003`, `op.execute`, `dialect.name == "sqlite"` sharti bilan):
```sql
CREATE VIRTUAL TABLE notes_fts USING fts5(
  search_text,
  content='notes', content_rowid='id',
  tokenize='unicode61 remove_diacritics 2'
);
-- triggerlar: notes_fts_ai (AFTER INSERT), notes_fts_ad (AFTER DELETE, 'delete' buyrug'i),
-- notes_fts_au (AFTER UPDATE: 'delete' eski + insert yangi)
```
- Qidiruv so'rovi ham xuddi shu `normalize_text` dan o'tadi (`build_fts_query`), FTS operatorlari ekranlanadi.
- `/wipe notes`: `notes` qatorlari o'chadi, `_ad` trigger FTS indeksini ham tozalaydi; `note_tags` CASCADE.
- # VERIFY: `remove_diacritics 2` SQLite >= 3.27 talab qiladi (Docker image versiyasi).
- Postgres: `tsvector GENERATED` + GIN (`ADR/0005`); hozir migratsiyada o'tkazib yuboriladi, qidiruv Postgresda `DatabaseError` beradi.

### /wipe (qaysi jadval qaysi nom bilan)
| Nom | Jadval(lar) | Izoh |
|---|---|---|
| `notes` | notes, note_tags, notes_fts | |
| `reminders` | reminders, reminder_fires | fire'lar avval aniq o'chadi |
| `scheduled_jobs` | `reminders.*` kindlar va bir martalik joblar | `maintenance.*` va boshqa tizim joblari qoladi |
| `reports` | settings `report.*`/`weather.*` | job o'chmaydi, 08:00/20:00 yoqilgan holatga qaytadi |
| `pending_actions` | pending_actions | |
| `llm_cache` | llm_cache | user-scoped emas (bitta owner) |
| (yo'q) | `llm_usage`, `audit_log`, `settings` (qolgani), `cache_entries` | `llm_usage` byudjet qo'riqchisi manbai: o'chirilsa sarf nolga tushadi; mazmun yo'q. `audit_log` wipe izi |

### finance
- `finance_categories` UNIQUE(`user_id`, `name`, `kind`); `category_aliases` UNIQUE(`category_id`, `alias`), alias kichik harf ("taksi", "yandex", "metro" -> Transport).
- `finance_entries.idempotency_key` = `sha256(user_id, tg_message_id)` yoki callback id — bir xabar ikki marta yozilmaydi.
- Indeks: `(user_id, occurred_at)`, `(user_id, category_id, occurred_at)`. So'rovlar `deleted_at IS NULL`.
- `budgets.category_id NULL` = umumiy chiqim limiti. `budget_alerts` UNIQUE(`budget_id`, `period_start`, `threshold_pct`).
- Karta raqami/CVV ustuni yo'q; `note` saqlashdan oldin karta-ga o'xshash raqamlar (13-19 raqam) maskalanadi.

### Gmail
- `oauth_tokens.token_encrypted` = Fernet(JSON{refresh_token, access_token, expiry}). UNIQUE(`user_id`, `provider`).
- `email_items` UNIQUE(`user_id`, `gmail_message_id`). Faqat: ID, sender, subject, tasnif, qisqa xulosa (BRIEF). `summary` lokal filtrlangan (sezgir) xatlar uchun NULL.
- Indeks: `(user_id, received_at)`, `(user_id, category, notified_at)`.

### Jobs
- `vacancies` UNIQUE(`source`, `external_id`); indeks `content_hash` (manbalar orasidagi dedup: normalize(title+company+area)).
- `vacancy_evaluations` UNIQUE(`user_id`, `vacancy_id`, `resume_version`) — bir vakansiya bir resume versiyasi uchun bir marta baholanadi (LLM tejash).
- `applications` UNIQUE(`user_id`, `vacancy_id`) — **hech qachon ikki marta ariza yo'q** DB darajasida kafolatlangan. Status: `draft|skipped|applied_manual|applied_auto|viewed|invited|offer|rejected|withdrawn`.
- `application_events` holat o'zgarishi tarixi; `email_item_id` dalil sifatida.

### Monitoring
- `monitor_state` 1:1 target bilan; faqat oxirgi holat (tarix saqlanmaydi, minimal saqlash).
- `github_seen` PK(`target_id`, `item_kind`, `item_id`); 90 kundan eski qatorlar retention bilan o'chadi.

### LLM
- `llm_usage.cost_usd_micros` = integer (1e-6 USD). Oylik sarf: `SUM(cost_usd_micros) WHERE at >= oy boshi (Asia/Tashkent)`. Indeks `(user_id, at)`.
- `llm_cache.key = sha256(task | prompt_version | model | canonical_json(input))`. Kesh kirishlari kesilgan (email: sender+subject+500 belgi). `response` faqat sxemadan o'tgan JSON.
- `cache_entries`: umumiy TTL kesh (ob-havo, GitHub ETag javoblari).

### audit_log
- Faqat meta: `action` ("finance.delete", "wipe", "settings.update"), `entity`, `entity_id`. Kontent/summa yo'q.

## Pragmalar (SQLite)
`journal_mode=WAL`, `synchronous=NORMAL`, `foreign_keys=ON`, `busy_timeout=5000`. Har connection ochilganda (`event.listens_for(engine.sync_engine, "connect")`). Driver: `aiosqlite` (# VERIFY versiya pin).
