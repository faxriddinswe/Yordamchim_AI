# ARCHITECTURE (yagona haqiqat manbai)

> Holat: **Faza 2** (Faza 1-2 kodi bilan moslandi: core, bot, llm, scheduler, reminders, notes, reports, /wipe, backup). Faza 3+ bo'limlari (moliya, Gmail, jobs, monitoring, STT) **reja**. Muallif: solution-architect. Sana: 2026-11-30.
> Bog'liq hujjatlar: `docs/DB_SCHEMA.md`, `docs/ADR/`, `docs/SECURITY.md`, `docs/COSTS.md`, `docs/OPEN_QUESTIONS.md`, `docs/research/hh.md`.
> Bu hujjatga zid kod yozilsa, avval shu hujjat (yoki yangi ADR) yangilanadi.

## 1. Kontekst

Bitta egasi (owner) uchun Telegram yordamchi bot. Timezone `Asia/Tashkent` (UTC+5, DST yo'q). DBda hamma vaqt **UTC**, foydalanuvchiga ko'rsatishda `Asia/Tashkent`. Narx maqsadi: oyiga ~$5-10 (`docs/COSTS.md`: taxminan $8-9 VPS bilan).

```mermaid
flowchart LR
  Owner((Owner<br/>Telegram)) <--> TG[Telegram Bot API]
  TG <-- long polling --> Bot[Yordamchim bot<br/>1 process, asyncio]
  Bot --> DB[(SQLite WAL)]
  Bot --> LLM[LLM provider API]
  Bot --> STT[STT provider API]
  Bot --> Gmail[Gmail API<br/>read-only]
  Bot --> GH[GitHub REST<br/>read-only token]
  Bot --> Meteo[Open-Meteo]
  Bot --> Sites[Monitored URLs]
  Bot -. ixtiyoriy, faqat ruxsat bo'lsa .-> HH[api.hh.ru]
```

## 2. Asosiy arxitektura qarorlari (qisqa)

| Mavzu | Qaror | Manba |
|---|---|---|
| Process modeli | Bitta Python 3.12 process, bitta asyncio event loop: aiogram long polling + scheduler loop + /health HTTP server | bu hujjat |
| Scheduler | DB-driven due-checker (APScheduler yo'q) | `ADR/0001-scheduler.md` |
| STT | Provayder API interfeys ortida; lokal model yo'q | `ADR/0002-stt.md` |
| Hosting | Hetzner Cloud eng kichik VPS (CPX02, Helsinki) + Docker compose | `ADR/0003-hosting.md` |
| LLM | Provayderga bog'liq bo'lmagan wrapper, task -> tier (cheap/strong) | `ADR/0004-llm-provider.md` |
| DB | SQLite WAL + SQLAlchemy 2.x + Alembic, Postgres-mos sxema | `ADR/0005-sqlite-to-postgres.md` |
| Ish qidirish manbasi | hh applicant API yopilgan; asosiy manba hh.uz email-alertlari Gmail orqali; ariza faqat qo'lda | `ADR/0006-jobs-source.md`, `research/hh.md` |

## 3. Qatlamlar

```
app/bot (handlers, keyboards, middlewares)       <- Telegram I/O, faqat UX
        |  DTO / Pydantic
app/modules/<x>/service.py                        <- biznes logika, transaction chegarasi
        |
app/modules/<x>/repository.py                     <- SQLAlchemy so'rovlari, faqat DB
        |
app/core/db (engine, session, base models)

app/llm, app/stt, app/core/http                   <- tashqi adapterlar (port/adapter)
app/scheduler                                     <- due-checker loop, job registry
```

Qoidalar (majburiy):
1. **Handler** faqat: input parse (aiogram filter), service chaqirish, javobni formatlash. Handlerda SQL yoki LLM chaqiruvi yo'q.
2. **Service** transaction chegarasi (`async with uow:`), biznes qoidalar, boshqa modul service'larini faqat ularning public interfeysi (`app/modules/<x>/api.py`) orqali chaqiradi. Boshqa modulning repository'siga to'g'ridan-to'g'ri murojaat taqiqlangan.
3. **Repository** faqat DB. Har metod `user_id` qabul qiladi (multi-user uchun tayyorlik, pastda 9-bo'lim).
4. **Adapterlar** (`LLMClient`, `STTClient`, `GmailClient`, `HHClient`, `WeatherClient`, `GitHubClient`) `typing.Protocol` interfeys ortida; testlarda fake bilan almashtiriladi.
5. Vaqt: `app/core/clock.py` dagi `Clock` protokoli (`now_utc()`); `datetime.now()` to'g'ridan-to'g'ri chaqirish taqiqlangan (testda vaqtni boshqarish uchun).
6. Har tashqi HTTP: `app/core/http.py` dagi umumiy `httpx.AsyncClient` (timeout: connect 5s, read 20s; retry: 3 marta exponential backoff + jitter, faqat idempotent so'rov va 429/5xx/timeout).

## 4. Repo tuzilishi

### 4.1 Faza 1-2 haqiqiy tuzilma (amalda, 2026-11-30 kod bo'yicha)

```
app/
  main.py        # entrypoint: settings (fail-fast) -> logging (redaction, secrets) -> DB head tekshiruvi
                 # (migratsiyani o'zi qilmaydi; docker/entrypoint.sh `alembic upgrade head`) -> owner seed
                 # -> /health (127.0.0.1) -> Bot, build_llm -> BackupStatus -> wiring.start_scheduler
                 # -> wiring.build_wipe_registry -> build_dispatcher(services=...) -> long polling
  wiring.py      # KOMPOZITSIYA ILDIZI (modullar uchun): start_scheduler() -> SchedulerRuntime
                 # (Scheduler, Alerter, HeartbeatStore, ReminderService, ReportSettings, ReportBuilder,
                 # Maintenance, fetcher); build_wipe_registry() -> WipeRegistry (yagona yig'ish joyi)
  models.py      # barcha ORM modellar agregatori (Alembic + testlar)
  core/          # config, db (WAL, secure_delete=ON, wal_checkpoint_truncate, UoW), clock, tz, context,
                 # errors, health, migrate, logging, models, repositories (users, settings, audit,
                 # pending_actions), alerts, wipe (WipeRegistry + audit), backup_status
  bot/           # router, commands, i18n, parsing, states, notifications, cost_reporter,
                 # scheduler_notifier, middlewares/owner_only, keyboards/{confirm,reminders},
                 # handlers/{basic,cost,confirm,notes,reminders,reports,wipe,errors,fallback},
                 # services/{pending,confirmations,reminder_flow,wipe_flow,reply}
  llm/           # client (Protocol), service, router, tasks, budget, limits, cache, usage, pricing,
                 # cost, sanitize (mask_value), schemas/, providers/{anthropic,openai,gemini,fake,factory}
  scheduler/     # loop (due-checker + poller'lar), registry, repository, schedule (cron/next_run),
                 # models, maintenance (kunlik retention), heartbeat, notifier, users, wipe
  modules/
    reminders/   # api, service, repository, models, schemas, parser, rules, recurrence, planning,
                 # lifecycle, fires, jobs, notifier, texts, errors, wipe
    notes/       # models, repository (FTS5 + optimize), service, text (normalizatsiya), wipe service ichida
    reports/     # api, jobs, providers (ReportBuilder), sections, settings, weather (Open-Meteo), http,
                 # texts, wipe
migrations/versions/  # 0001 core, 0002 scheduler+reminders, 0003 notes (+FTS5, faqat SQLite)
docker/              # Dockerfile, entrypoint.sh, backup/{Dockerfile,backup.sh,loop.sh,snapshot.py,restore.sh}
scripts/test_backup_restore.sh
```

Kompozitsiya qoidalari (amalda):
- Servislar faqat `app/main.py` + `app/wiring.py` da yaratiladi va bog'lanadi; handlerlar ularni aiogram `services` (dispatcher data) orqali oladi. Modul ichida global singleton yo'q.
- Yangi modul: scheduler job/poller va maintenance vazifasini `start_scheduler` ichida, wipe funksiyasini `build_wipe_registry` ichida (bitta qator) ulaydi. `main.py` faqat yangi bot servisini `services={...}` ga qo'shadi.
- `main.py` hozir ham bot darajasidagi obyektlarni (LLM, `NotesService`, `PendingStore`, `WipeFlow`, dispatcher) o'zi yig'adi; modul/scheduler/wipe yig'ilishi `wiring.py` da.
- Modullararo bog'liqlik (haqiqiy): `reports.sections -> reminders.api` (ruxsat etilgan), `reports.settings/jobs -> scheduler.*`. Istisno: `reports/texts.py` `reminders.texts` (oy/hafta kuni nomlari) ni to'g'ridan-to'g'ri import qiladi; qoida 2 ga ko'ra `reminders.api` orqali yoki `core` ga ko'chirilishi kerak (kichik qarz).
- `notes` da `api.py` yo'q (boshqa modul chaqirmaydi); kerak bo'lganda qo'shiladi.
- `app/core/security.py` (Fernet), `app/core/http.py`, `app/stt/`, `modules/{finance,gmail,jobs,monitoring}` hali YO'Q (4.2 reja).

### 4.2 Maqsadli tuzilma (BRIEF bo'yicha, Faza 3+ reja)

```
app/
  main.py                 # entrypoint: settings validatsiya -> DB migrate check -> bot + scheduler + health
  core/
    config.py             # pydantic-settings, startda validatsiya, fail-fast
    db.py                 # engine (SQLite WAL pragmalar), session factory, UoW
    clock.py, ids.py, money.py (minor units), tz.py
    logging.py            # JSON logging + redaction filter
    security.py           # owner guard, token shifrlash (Fernet)
    http.py, health.py, errors.py, alerts.py (owner'ga xato alerti, rate-limited)
  bot/
    router.py, middlewares/ (owner_only, error, throttling), keyboards/, formatters/
  llm/
    client.py (Protocol), providers/{anthropic,openai,gemini}.py, router.py (task->tier->model),
    budget.py, cache.py, usage.py, schemas/ (Pydantic chiqish sxemalari), prompts/ (versiyalangan)
  stt/
    client.py (Protocol), providers/{openai,gemini}.py
  modules/
    reminders/ notes/ finance/ gmail/ jobs/ monitoring/ reports/
      api.py  service.py  repository.py  models.py  schemas.py  jobs.py (scheduler job handlerlari)
  scheduler/
    loop.py (due-checker), registry.py (job kind -> handler), cron.py (next_run hisoblash)
tests/  migrations/  docker/  .github/workflows/
docs/ ...
```

## 5. Modullar va chegaralar

| Modul | Mas'uliyat | Egasi (agent) | Tashqi bog'liqlik | Public API (misol) |
|---|---|---|---|---|
| core | config, db, logging, security, http, health, alerts | backend-core-engineer | - | `get_settings()`, `UnitOfWork` |
| bot | routing, owner guard, keyboards, xabar formatlash | bot-ux-engineer | Telegram | - |
| llm | wrapper, budget, cache, usage log | llm-engineer | LLM API | `llm.run(task, input) -> PydanticModel` |
| stt | ovoz -> matn | llm-engineer | STT API | `stt.transcribe(bytes, mime) -> str` |
| scheduler | due-checker, job registry | scheduler-reminders-engineer | - | `schedule_once()`, `register_job_kind()` |
| reminders | parse (LLM 1 marta), fire'lar, snooze/done | scheduler-reminders-engineer | llm | `create_from_text()`, `due_today()` |
| notes | saqlash, FTS5 qidiruv, teglar | backend-core-engineer | - | `save()`, `search()` |
| finance | parse, kategoriya, budget alert, hisobot+chart, CSV | finance-engineer | llm, matplotlib | `record()`, `spent_today()` |
| gmail | sync, lokal filtr, klassifikatsiya, digest, javob aniqlash | integrations-engineer-gmail | Gmail, llm | `important_since()`, `on_new_email` hook |
| jobs | vakansiya ingest, filtr, score, qoralama, ariza holati | integrations-engineer-jobs | gmail (api), llm, (hh ixtiyoriy) | `new_matches_since()`, `applications_today()` |
| monitoring | URL uptime, GitHub | monitoring-engineer | httpx, GitHub | `status_summary()` |
| reports | 08:00 / 20:00 hisobot yig'ish | bot-ux-engineer | barcha modul `api.py` | `build_morning()`, `build_evening()` |

Bog'liqlik yo'nalishi: `reports -> (hamma modul api)`, `jobs -> gmail.api` (hh xatlarini olish uchun), `* -> llm, core`. Sikl taqiqlangan. `import-linter` standart sifatida qabul qilingan, lekin **hali CI'da yo'q** (`pyproject.toml`/`ci.yml` da topilmadi) — reja (devops + backend-core).

Holat: amalda — core, bot, llm, scheduler, reminders, notes, reports. Reja — finance (Faza 3), gmail (Faza 4), jobs, monitoring, stt.

## 6. Asosiy ma'lumot oqimlari

### 6.1 Kiruvchi xabar (matn/ovoz)
```mermaid
sequenceDiagram
  participant T as Telegram
  participant M as owner_only middleware
  participant H as handler
  participant S as STT
  participant I as intent router
  participant L as LLM (cheap)
  participant Svc as module service
  T->>M: update
  M-->>M: from_user.id != OWNER_ID -> drop + log(meta only)
  M->>H: owner update
  H->>S: voice? -> transcribe (<=60s, aks holda rad)
  H->>I: text
  I-->>I: 1) buyruq/prefiks qoidalari (/remind, "Saqla:", "taksi 25000" regex)
  I->>L: 2) faqat qoida topmasa: classify_intent (JSON sxema)
  I->>Svc: parse natijasi
  Svc-->>H: natija yoki confidence past -> [Confirm]/[Edit]
  H->>T: javob
```
- Intent: avval **qoidaviy** (regex: summa + so'z, "Saqla:", "eslat"), keyin LLM. Ko'p moliya xabarlari ("taksi 25000") LLM'siz parse bo'ladi.
- Inline tugmalar: `callback_data` ichida faqat qisqa `pending_actions.id` (tugmalar 64 bayt cheklovi, # VERIFY Telegram Bot API `InlineKeyboardButton.callback_data` 1-64 bayt). Payload DBda, TTL 24 soat, bir martalik (`consumed_at`).

### 6.2 Eslatma
1. Matn -> LLM `parse_reminder` (bir marta) -> `{text, due_local, recurrence?}` -> validatsiya (o'tmishda emas, tz Asia/Tashkent) -> `reminders` + `reminder_fires` (standart offset: -1 kun, -1 soat, 0; o'tib ketgan offsetlar yaratilmaydi).
2. Due-checker har 30s `reminder_fires.status='pending' AND fire_at<=now` ni claim qiladi -> Telegram yuboradi -> `sent`.
3. Takroriy eslatma: fire yuborilgach keyingi vaqt **kod** bilan hisoblanadi (`dateutil.rrule`), LLM qayta chaqirilmaydi.

### 6.3 Gmail digest (reja, Faza 4)
```mermaid
flowchart LR
  A[scheduled job gmail.sync<br/>har 10 daqiqa] --> B[history.list / messages.list<br/>yangi ID'lar]
  B --> C[messages.get format=metadata<br/>From, Subject, Date]
  C --> D{lokal filtr<br/>bank/OTP/parol/2FA}
  D -- sezgir --> E[category=ignore yoki important_local<br/>LLM'ga YO'Q]
  D -- oddiy --> F[snippet ~500 belgi olish]
  F --> G{kesh: sha256 sender+subject+snippet}
  G -- hit --> H
  G -- miss --> I[LLM cheap batch 10 ta<br/>classify+summary JSON]
  I --> H[email_items: id, sender, subject, category, summary]
  H --> J[important -> darhol xabar<br/>qolgani -> 08:00 digest]
  H --> K[jobs.on_email hook:<br/>hh alert / javob / taklif]
```
- Body hech qachon DBga yozilmaydi; snippet faqat xotirada, LLM chaqiruvidan keyin tashlanadi.
- Lokal filtr ro'yxati: sender domen/allowlist (banklar), subject regex (`OTP|kod|code|parol|password|verification|tasdiqlash|2FA|login`), Gmail `CATEGORY_*` label. Shubhali holatda LLM'ga yubormaslik (fail-closed).

### 6.4 Ish qidirish (F2) — `ADR/0006` asosida
```mermaid
flowchart LR
  S1[hh.uz email alert<br/>Gmail orqali] --> N[normalize -> vacancies<br/>dedup: source+external_id, content_hash]
  S2[qo'lda: link/matn yuborish] --> N
  S3[hh API<br/>faqat ruxsat olinsa] -.-> N
  N --> R{qoidaviy filtr<br/>kalit so'z, maosh, shahar, stop-list}
  R -- o'tmadi --> X[skip, sabab saqlanadi]
  R -- o'tdi --> SC[LLM cheap match score 0-100<br/>resume bo'yicha, kesh]
  SC -- score>=threshold --> CL[LLM strong cover letter qoralama]
  CL --> TG[Telegram: vakansiya + ball + qoralama<br/>Open link, Mark applied, Skip]
  TG -- Mark applied --> AP[applications status=applied_manual<br/>UNIQUE user+vacancy]
```
- Kunlik limit: `JOBS_DAILY_DRAFT_LIMIT` (standart 5) cover letter, `JOBS_DAILY_NOTIFY_LIMIT` (standart 15).
- `AUTO_APPLY` flag arxitekturada bor (standart `false`), lekin hh uchun ariza API'si yo'q, shuning uchun hozir hech qanday auto-submit adapteri yo'q. Yoqish = egasi ruxsati + yangi ADR.
- Javob/taklifni aniqlash: `gmail` yangi xatni `jobs.on_email` hook'iga beradi; sender domen (`hh.uz`, `hh.ru`, kompaniya domeni) + kalit so'zlar bo'yicha qoidaviy, noaniqda LLM cheap -> `application_events` -> darhol Telegram xabar.

### 6.5 Moliya (reja, Faza 3)
- Qoidaviy parser birinchi: `(<so'z>) (<son>)( ming| mln| k)?` -> summa UZS minor units. Kirim kalit so'zlari (maosh, oylik, kirim, tushdi). Kategoriya: `category_aliases` lug'ati.
- Qoida ishlamasa yoki ishonch < 0.8 -> LLM cheap `parse_finance` -> [Confirm]/[Edit].
- Har yozuvdan keyin budget tekshiruv: 80% / 100% chegarasi, har (budget, period, threshold) uchun bitta alert (`budget_alerts` UNIQUE).
- Hisobot: SQL agregatsiya + matplotlib (Agg backend, `run_in_executor` ichida, event loopni bloklamaslik uchun) -> PNG Telegram'ga.

### 6.6 Monitoring
- Har target `scheduled_jobs` da o'z intervali bilan. Xato: timeout / status != expected. `consecutive_failures >= fail_threshold` (standart 3) -> DOWN alert; keyin `cooldown` (standart 30 daqiqa) ichida takror alert yo'q; birinchi muvaffaqiyat -> RECOVERED alert (downtime davomiyligi bilan).
- GitHub: fine-grained read-only token, `If-None-Match` (ETag) bilan polling har 10 daqiqa; ko'rilgan ID'lar `github_seen` da.

### 6.7 Hisobotlar
- `reports.morning` (standart 08:00) va `reports.evening` (standart 20:00) `scheduled_jobs` da, Asia/Tashkent cron. `/report_time morning 07:30` buyrug'i `settings` va `next_run_at` ni yangilaydi.
- Hisobot **shablon bilan** (LLM'siz) yig'iladi; LLM faqat ixtiyoriy "kun xulosasi" bandi uchun (byudjet 80% dan oshsa avtomatik o'chadi).
- Ob-havo: Open-Meteo (kalitsiz, non-commercial, <10k so'rov/kun), kesh 1 soat.

## 7. Scheduler (qisqa; batafsil `ADR/0001`)
- Bitta `asyncio` task: har `SCHEDULER_TICK_SECONDS` (30s) `scheduled_jobs` va `reminder_fires` dan due qatorlarni **atomik claim** qiladi (`UPDATE ... SET locked_until=now+lease WHERE id=? AND (locked_until IS NULL OR locked_until<now)`).
- Har job handler idempotent bo'lishi shart. Restartdan keyin o'tkazib yuborilgan joblar: `misfire_grace` ichida bo'lsa bajariladi, aks holda keyingi vaqtga suriladi (hisobotlar uchun: kechikkan ertalabki hisobot 3 soatgacha yuboriladi, keyin skip).

## 8. Kesishuvchi masalalar
- **Konfiguratsiya:** `pydantic-settings`, `.env`; majburiy: `TELEGRAM_BOT_TOKEN`, `OWNER_TELEGRAM_ID`, `DATABASE_URL`, `APP_ENCRYPTION_KEY`; modul kalitlari faqat modul yoqilganda majburiy (`GMAIL_ENABLED` va h.k.). Startda yetishmasa -> aniq xato va exit 1.
- **Logging:** JSON (stdout). Redaction filter: token, Authorization, email body, summa, telefon, karta-ga o'xshash raqamlar. INFO darajada faqat meta (modul, event, id, davomiylik).
- **Xatolar:** global aiogram error handler + scheduler job wrapper -> `alerts.notify_owner()` (bir xil xato 30 daqiqada 1 marta).
- **Health:** `aiohttp`/oddiy HTTP `127.0.0.1:8080/health` (DB ping, scheduler oxirgi tick yoshi < 2 daqiqa, polling tirik). Docker `HEALTHCHECK` shu endpointga.
- **Crash heartbeat (amalda):** scheduler har tick'da `HeartbeatStore` (DB, `app/scheduler/heartbeat.py`) ni yangilaydi; toza to'xtashda `clean` belgisi, startda toza bo'lmagan to'xtash aniqlansa owner'ga `app.restart` alerti; tashqi kuzatuv: Docker `restart: unless-stopped` + healthcheck. Ixtiyoriy tashqi dead-man switch: owner'ning o'zi `OPEN_QUESTIONS` da (healthchecks.io bepul tarif, # VERIFY).
- **Backup (amalda, `docker/backup/`, `docker-compose.yml` `backup` servisi):** kunlik (std 22:30 UTC = 03:30 Toshkent) `sqlite3.Connection.backup` snapshot (tmpfs) -> `integrity_check` -> `age -r $BACKUP_AGE_RECIPIENT` (serverda faqat public kalit) -> `/backups/daily/app-<UTC>.db.age`, yakshanba nusxasi `weekly/`. Retention **14 kunlik + 8 haftalik** (`BACKUP_KEEP_DAILY`, `BACKUP_KEEP_WEEKLY`). Backup konteyneri `network_mode: none`, non-root, read_only. Muvaffaqiyatdan keyin `backup-status` volume'ga mazmunsiz `backup_status.json` (`at`, sha256) yoziladi; bot uni `/backup-status` da **read-only** o'qiydi va `/backups` ni ko'rmaydi. Kunlik maintenance'da eskirgan/yo'q backup -> `alerts.notify_owner("backup.stale")`. Restore: `docker/backup/restore.sh`, `docs/RUNBOOK.md` 7; CI'da `scripts/test_backup_restore.sh`. **Telegram document sifatida haftalik yuborish qilinmagan**; tashqi (off-host) nusxa egasining tanlovi (`SECURITY.md` 3.2) — tanlanmaguncha yo'q.
- **Retention:** `email_items` 90 kun, `llm_usage` 400 kun, `llm_cache` 30 kun, `vacancies` (ariza qilinmagan) 60 kun, `monitor` tarixi saqlanmaydi (faqat state). `settings` orqali o'zgartiriladi. Kunlik `maintenance.retention` job.
- **/wipe (amalda, `app/bot/services/wipe_flow.py`, `app/core/wipe.py`, `app/wiring.py::build_wipe_registry`):** ikki bosqichli tasdiq (tugma -> bir martalik `WIPE <kod>`, TTL 5 daqiqa), modul bo'yicha yoki `all` (`llm_cache, notes, pending_actions, reminders, reports, scheduled_jobs`). Wipe oldidan yangi backup **olinmaydi**; o'rniga oxirgi backup **yangiligi tekshiriladi** (fail-closed): `BackupStatus.wipe_hook` `/backup-status/backup_status.json` ni o'qiydi, fayl yo'q/buzuq/kelajakdagi vaqt yoki yoshi > `BACKUP_MAX_AGE_HOURS` (26) -> `wipe.backup_failed`, hech narsa o'chirilmaydi. `BACKUP_REQUIRED_FOR_WIPE` (default `true`; faqat dev'da `false`). Har modul natijasi `audit_log` ga (mazmunsiz). Notes o'chirilganda FTS5 `optimize` + `PRAGMA secure_delete=ON` + `wal_checkpoint(TRUNCATE)`. Wipe qilingan ma'lumot shifrlangan backuplarda 8 haftagacha qoladi (ogohlantirish matnida aytiladi). Batafsil: `SECURITY.md` 7.

## 9. Multi-user'ga keyin o'tish uchun qulay joylar (hozir QURILMAYDI)
1. `users` jadvali bor, hamma user-owned jadvalda `user_id` FK. Hozir bitta qator (owner), startda seed.
2. Repository metodlari har doim `user_id` oladi; service'lar `UserContext` (user_id, tz, locale) bilan ishlaydi. Owner guard middleware `UserContext` ni yaratadi; keyin uni "ro'yxatdan o'tgan userlar" lookup'iga almashtirish yetarli.
3. Timezone `users.tz` da (hozir doim `Asia/Tashkent`), kod konstantaga emas, kontekstga tayanadi.
4. OAuth tokenlar `oauth_tokens(user_id, provider)` da, env'da emas.
5. LLM budget `llm_usage.user_id` bo'yicha hisoblanadi (global budget = hamma userlar yig'indisi + per-user cap keyin).
6. Scheduler joblari `user_id` ustuniga ega; due-checker allaqachon ko'p qatorli.
7. Kerak bo'lmaydigan narsalar: auth/web dashboard, to'lov, RBAC, sharding. Ular uchun abstraksiya **yozilmaydi** (YAGNI); faqat yuqoridagi ID/kontekst intizomi.
8. Postgres yo'li: `ADR/0005`.

## 10. Qabul qilingan standartlar (owner'dan so'ralmagan, arxitektor qarori)
Bu ro'yxat `OPEN_QUESTIONS.md` dagi "qabul qilingan standartlar" bilan bir xil; o'zgartirish uchun shu yerda va ADR'da yangilang.

| # | Standart | Qiymat |
|---|---|---|
| S1 | Scheduler | DB-driven due-checker, tick 30s |
| S2 | Eslatma offsetlari | -1 kun, -1 soat, 0; snooze tugmalari 10 daq / 1 soat / ertaga 09:00 |
| S3 | Hisobot vaqtlari (boshlang'ich) | 08:00 va 20:00 Asia/Tashkent, buyruq bilan o'zgaradi |
| S4 | Valyuta | UZS standart; summa integer minor units (`amount_minor`), `currency` CHAR(3) |
| S5 | Boshlang'ich kategoriyalar | Chiqim: Oziq-ovqat, Transport/Taksi, Uy/Kommunal, Aloqa/Internet, Sog'liq, Kiyim, Ko'ngilochar, Ta'lim, Sovg'a, Boshqa. Kirim: Maosh, Freelance, Boshqa kirim. Limitlar standart bo'yicha YO'Q (owner o'rnatadi) |
| S6 | Budget alert | 80% va 100%, har period uchun bir marta |
| S7 | Moliya ishonch chegarasi | < 0.8 -> [Confirm]/[Edit] |
| S8 | Gmail polling | har 10 daqiqa, faqat INBOX, `newer_than:2d` birinchi sync |
| S9 | Email muhimlik | important -> darhol; other -> ertalabki digest; ignore -> ko'rsatilmaydi |
| S10 | Jobs score chegarasi | 70/100 (`JOBS_SCORE_THRESHOLD`), kunlik 5 qoralama, 15 xabar |
| S11 | AUTO_APPLY | `false`, hh uchun adapter yo'q |
| S12 | Monitoring | interval 5 daqiqa, 3 ketma-ket xato, cooldown 30 daqiqa, timeout 10s |
| S13 | GitHub polling | 10 daqiqa, ETag |
| S14 | LLM byudjet | `LLM_MONTHLY_BUDGET_USD=3`; 80% ogohlantirish; 100% da nomuhim tasklar o'chadi (critical: reminder/finance parse qoladi, `LLM_HARD_CAP_USD=5` da hammasi o'chadi) |
| S15 | LLM tier | cheap: klassifikatsiya/ekstraksiya/score; strong: faqat cover letter |
| S16 | STT | maksimal ovoz 60s; provayder owner kalitiga qarab (`ADR/0002`) |
| S17 | Retention | 8-bo'limdagi qiymatlar |
| S18 | Backup | kunlik, shifrlangan (`age`, serverda faqat public kalit), lokal 14 kunlik + 8 haftalik; `/wipe` oldidan oxirgi backup <= 26 soat (fail-closed); tashqi nusxa egasi tanlovi (Telegram document qilinmagan) |
| S19 | Hosting | Hetzner CPX02 Helsinki, Docker compose, 1GB swap |
| S20 | Ob-havo | Open-Meteo, Toshkent koordinatalari (41.31, 69.28), kesh 1 soat |
| S21 | Til | Bot javoblari o'zbekcha (lotin), log/kod inglizcha |
| S22 | Dependency boshqaruvi | `uv` + `uv.lock`, pip-audit CI |
| S23 | Token shifrlash | Fernet (`cryptography`), kalit `APP_ENCRYPTION_KEY` env'da |
| S24 | Dedup | vacancy: (source, external_id) UNIQUE + content_hash; ariza: (user_id, vacancy_id) UNIQUE |
