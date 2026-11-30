# SECURITY

> Holat: **Faza 2, tuzatishlardan keyin** (2026-11-30). Muallif: solution-architect. Manba: `docs/handoff/security-reviewer.md` (Faza 1, Faza 1 qayta, Faza 2 sharhlari), `docs/handoff/backend-core-engineer.md` va `devops-engineer.md` (Faza 2 tuzatishlari), `docs/RUNBOOK.md`, `docs/ARCHITECTURE.md`.
> Har bandda **holat** ko'rsatilgan: `amalda` (kodda bor; grep bilan tekshirilgan, fayl ko'rsatilgan), `talab` (qaror qabul qilingan, kod hali to'liq emas), `reja` (keyingi fazalar).
> Eslatma: P2-M1, P2-M2, P2-L1..L5 tuzatishlari egasi agentlar handoff'iga va kod grep'iga asoslanib `amalda` deb belgilandi; security-reviewer ularni hali qayta sharhlamagan (11-bo'lim).
> Gmail, moliya, STT, jobs, monitoring, GitHub modullari hali yozilmagan; ularga oid bandlar `reja`.

## 1. Himoyalanadigan aktivlar
| Aktiv | Sezgirlik | Qayerda | Holat |
|---|---|---|---|
| Telegram bot token | Kritik (botni egallash) | env (`SecretStr`) | amalda |
| `APP_ENCRYPTION_KEY` | Kritik (Fernet, LLM kesh HMAC tuzi, log hash kaliti hosilasi) | env | amalda |
| Backup `age` maxfiy kaliti | Kritik (barcha backup'larni ochadi) | Faqat egasining parol menejeri + oflayn nusxa. Serverda faqat PUBLIC kalit (`BACKUP_AGE_RECIPIENT`); `AGE-SECRET-KEY-` recipient sifatida rad etiladi (RUNBOOK 7.1) | amalda |
| LLM API kalitlari | Yuqori (pul) | env | amalda |
| Eslatmalar, qaydlar | O'rta-yuqori | DB (ochiq matn), backup (shifrlangan) | amalda |
| Google OAuth refresh token (`gmail.readonly`) | Kritik | DB, Fernet bilan shifrlangan | reja (Gmail fazasi) |
| STT kaliti, GitHub fine-grained token | Yuqori / O'rta | env | reja |
| Moliya yozuvlari, email metadata + xulosa, resume/arizalar | Yuqori / O'rta | DB (email body saqlanmaydi) | reja |

## 2. Tahdid modeli (STRIDE, qisqa)

| STRIDE | Tahdid | Himoya | Holat |
|---|---|---|---|
| **S**poofing | Begona Telegram foydalanuvchisi botga yozadi | 9-bo'lim (owner-only + private chat) | amalda |
| S | Soxta email (phishing) | Email kontenti ishonchsiz; havolalar "bosing" deb tavsiya qilinmaydi; hh status faqat sender domen + `Authentication-Results` `pass` (# VERIFY) | reja |
| **T**ampering | Inline tugma callback'ini qalbakilashtirish/qayta ishlatish | `callback_data` = 60-bit tasodifiy `pending_actions.id` (payload serverda), TTL, atomik bir martalik `claim` (`UPDATE ... WHERE id AND user_id AND consumed_at IS NULL AND expires_at > now RETURNING`), `OwnerBoundFilter` ikkinchi qatlam | amalda |
| T | Prompt injection | 5-bo'lim | amalda (reminder_parse) |
| T | Supply chain | `uv.lock` pin, `pip-audit` + `uv audit` CI, gitleaks CI (pinlangan binar, SHA256), action'lar SHA bilan, base image digest bilan, age binari `ADD --checksum=sha256`, Dependabot (`uv`, `docker`, `github-actions`) | amalda |
| **R**epudiation | Kim/nima o'chirdi bilinmaydi | `audit_log`: har modul uchun alohida qator `action="wipe"`, `entity=<modul>`, `entity_id="ok"\|"failed"` (mazmunsiz; `WipeRegistry.configure_audit`). Qoldiq: backup sharti rad etgan urinish (`wipe.backup_failed`) audit'ga yozilmaydi | amalda (qoldiq Low) |
| **I**nformation disclosure | Loglarda sir/kontent | 8-bo'lim | amalda |
| I | DB yoki backup o'g'irlanishi | Backup `age` bilan shifrlangan, maxfiy kalit serverda yo'q; `/wipe`; `PRAGMA secure_delete=ON` majburiy, FTS5 `optimize` + `wal_checkpoint(TRUNCATE)` (7.4). Qoldiq: jonli DB disk ustida ochiq; wipe qilingan ma'lumot backuplarda 8 haftagacha (7.3) | amalda |
| I | Uchinchi tomonlarga ortiqcha ma'lumot | 3-bo'lim jadvali; markaziy `mask_value` LLM'dan oldin | amalda |
| I | Telegram cloud chat E2E emas | `parse_mode` yo'q; karta/parol ko'rsatilmaydi; egasi xabardor | amalda |
| **D**oS | Begona spam, LLM xarajatini portlatish | Owner-only (begona xabar LLM'ga yetmaydi; drop log daqiqada 1 ta jamlangan); 10-bo'lim byudjet qo'riqchisi | amalda |
| D | Tashqi API sekin/yiqilgan | timeout + retry, scheduler lease; Open-Meteo javobi 256 KB, 1 soat kesh | amalda |
| **E**levation | LLM chiqishi orqali amal bajarish | LLM'da tool yo'q; chiqish `extra="forbid"` Pydantic; qaytarib bo'lmas amallar faqat owner tugmasi/kodi bilan | amalda |
| E | Konteyner/host | non-root uid 10001, `read_only`, `cap_drop: ALL`, `no-new-privileges`, tmpfs `noexec,nosuid,nodev`, port e'lon qilinmagan, `/health` 127.0.0.1. VPS hardening (SSH kalit, ufw) | konteyner amalda; VPS reja |

## 3. Ma'lumot oqimi jadvali (qaysi ma'lumot qaysi uchinchi tomonga)

### 3.1 Faza 2 holati (amalda)
| Uchinchi tomon | Nima ketadi | Nima KETMAYDI | Izoh / siyosat |
|---|---|---|---|
| Telegram (Bot API) | Owner bilan suhbat: buyruqlar, eslatma xabarlari (matn), hisobotlar (ob-havo, eslatmalar), qayd ro'yxatlari va qidiruv natijalari (200 belgi preview), `/wipe` tasdiq kodi, `/cost` summalari (USD), byudjet va alert/restart xabarlari (mazmunsiz: faqat xato turi, job turi, urinish soni) | Backup fayllari (hozircha), tokenlar, API kalitlar | Faqat owner private chat'i. E2E emas, Telegram serverlarida saqlanadi. `parse_mode` ishlatilmaydi |
| LLM provayder (Anthropic / OpenAI / Gemini paid) | **Faqat `reminder_parse` task'i**, va faqat qoidaviy parser ishonchi **< 0.8** bo'lsa (va erkin matn `looks_like_reminder` filtridan o'tsa): maskalangan eslatma matni (<=1000 belgi) + `now_local`, `weekday`, `tz`. Tasodifiy delimiter ichida | **Qaydlar (notes) LLM'ga umuman ketmaydi** (grep bilan tasdiqlangan). Telegram ID / user_id, karta raqamlari (Luhn -> `**** 1234`), OTP kodlari (maskalanadi) | Bitta chaqiruv, asbobsiz, `extra=forbid` sxema. OpenAI `store=False`. Retention/training siyosati # VERIFY (12-bo'lim). Gemini **free tier** taqiqlangan |
| Open-Meteo | Faqat `latitude`/`longitude` **2 o'nlik xona** (default Toshkent markazi 41.31 / 69.28), `timezone=Asia/Tashkent`, `daily` maydonlar ro'yxati, `forecast_days=3`, umumiy `User-Agent: yordamchim-bot/1.0`; server IP manzili (tarmoq darajasida) | Boshqa hech narsa (kalitsiz API) | Koordinata o'rnatuvchi buyruq yo'q (faqat default). Kelajakda qo'shilsa: koordinata 1-2 xonaga yaxlitlanishi SHART. Bepul API shartlari (nomtijoriy, CC BY 4.0) # VERIFY |
| GitHub (faqat build vaqtida) | age reliz arxivini yuklab olish (SHA256 tekshiriladi) | Runtime'da hech narsa | — |
| Hosting provayder (VPS) | Butun DB disk ustida (ochiq), shifrlangan backup'lar `/backups` da, mazmunsiz `backup_status.json` (`backup-status` volume) | — | Disk darajasida provayderga ishonch. Production deploy hali qilinmagan |

### 3.2 Backup va tashqi saqlash
| Manzil | Nima ketadi | Holat |
|---|---|---|
| Lokal `/backups` (server diski) | Faqat `age` bilan shifrlangan `app-<UTC>.db.age` (14 kunlik + 8 haftalik) | amalda |
| Tashqi (off-host) saqlash | Faqat shifrlangan `*.db.age`. Variantlar (RUNBOOK 7.3): (a) uy kompyuteri/NAS'dan **pull** rsync (tavsiya: VPS'da tashqi kalit yo'q), (b) rclone -> bulut (B2/S3/Drive; faqat yozish ruxsatli kalit VPS'da), (c) haftalik Telegram document (app kodi kerak, qilinmagan) | **Egasining tanlovi kutilmoqda.** Tanlanmaguncha tashqi nusxa YO'Q: server diski yo'qolsa backup'lar ham yo'qoladi |

Ochiq (shifrlanmagan) snapshot faqat backup konteynerining tmpfs'ida (0600, `mktemp -d` 0700) yashaydi va `trap` bilan o'chiriladi; `memswap_limit=mem_limit` (swap'ga tushmaydi). tmpfs sig'imi oldindan tekshiriladi (DB+WAL vs `df`; sig'masa aniq xato). Backup konteyneriga `.env` berilmaydi (faqat `BACKUP_*`); `network_mode: none` (`docker-compose.yml`, amalda). Bot konteyneri `/backups` ni ko'rmaydi; faqat `backup-status` volume'ni `:ro` ulaydi.

Backup monitoringi (amalda, `app/core/backup_status.py`, `app/wiring.py`): kunlik maintenance `backup_status` vazifasi oxirgi muvaffaqiyatli backup > 26 soat yoki holat fayli yo'q/buzuq bo'lsa owner'ga `backup.stale` alerti (mazmunsiz). Cheklov: alert kunlik, shuning uchun backup yiqilgandan 24-48 soatgacha kechikishi mumkin.

### 3.3 Keyingi fazalar (reja)
| Uchinchi tomon | Nima ketadi | Nima KETMAYDI |
|---|---|---|
| LLM provayder | Email: sender, subject, ~500 belgi snippet; moliya matni; resume + vakansiya matni; intent | Bank/OTP/parol-tiklash xatlari (lokal filtr, fail-closed, `sensitive=True` -> `ValueError`), email to'liq body |
| STT provayder | Ovozli xabar audio (<=60s) | — |
| Google (Gmail API) | OAuth so'rovlari, message ID bo'yicha so'rovlar (`gmail.readonly`) | Bizning DB ma'lumotlarimiz |
| hh (faqat `HH_API_ENABLED`) | Qidiruv parametrlari, `User-Agent` | Resume, shaxsiy ma'lumot (`ADR/0006`, hozir o'chiq) |
| GitHub API | Fine-grained read-only token, repo nomlari | — |
| Monitored URL'lar | HTTP GET | — |

## 4. Sirlar boshqaruvi
- Faqat env (`.env` serverda `chmod 600`, repoda faqat `.env.example`). `pydantic-settings` `SecretStr`; validatsiya xabarlarida qiymat yo'q; yetishmasa exit 1. (amalda)
- gitleaks CI (to'liq tarix, `--redact`, `.gitleaks.toml` aniq allowlist). Pre-commit hook reja.
- `.gitignore`: `.env`, `*.age`, `age-key*.txt`, `key.txt`, `backups/`. `.dockerignore` da ham `*.age`, `age-key*`, `age-backup-key*` (P2-I5, amalda).
- Rotatsiya: bot token (BotFather `/revoke`), LLM kalitlar, age kaliti (RUNBOOK 7.1: eski maxfiy kalitni ham saqlash, eski backup'lar uchun kerak).
- OAuth refresh token DBda `Fernet(APP_ENCRYPTION_KEY)`; MultiFernet bilan rotatsiya (reja, Gmail fazasi; `cryptography` aniq pin, I-4).

## 5. Prompt-injection himoyasi (amalda, `app/llm/service.py`)
1. **LLM asbobsiz**: tools/function calling/web yo'q.
2. **Sxema bilan tasdiqlash**: Pydantic `extra="forbid"`, enum, uzunlik (`text<=300`), IANA `tz` tekshiruvi. Xato -> 1 repair -> rad. Repair xabarida model chiqishidan faqat xavfsiz `loc` yo'li (`_safe_loc`).
3. **Ishonchsiz kontent ajratilgan**: har chaqiruvda `secrets.token_hex(8)` delimiter; payload JSON'da `<`, `>`, `&` escape; delimiter kesh kalitida yo'q.
4. **Majburiy maskalash**: provayder va kesh kalitidan oldin `mask_value` (Luhn karta, OTP naqshlari, Unicode raqamlar). `sensitive` bayroqli payload -> `ValueError` (fail-closed).
5. **Chiqish ta'sirini cheklash**: faqat oldindan belgilangan maydonlar; owner tasdiqlaydi; Telegram'ga plain text.
6. **Batch izolyatsiyasi**: chiqish id'lari kirish id'lariga aynan mos bo'lishi shart (`_id_mismatch`).
7. Testlar: injection golden set. Email uchun summary'dan URL olib tashlash (I-2) reja.

## 6. Google OAuth: Testing vs Production (token muddati nuansi) — reja (Gmail fazasi)

Rasmiy hujjat: https://developers.google.com/identity/protocols/oauth2 (2026-11-30 tekshirildi), "Refresh token expiration" bo'limi:
- Publishing status **"Testing"** va user type **External** bo'lgan loyiha **7 kunda muddati tugaydigan refresh token** oladi (faqat `name/email/profile` scope'lari bundan mustasno).
- Boshqa sabablar: user ruxsatni bekor qildi; token **6 oy ishlatilmadi**; user **parolni o'zgartirdi va token Gmail scope'iga ega**; bitta akkaunt + bitta client uchun **100 ta tirik refresh token limiti**; time-based access tugadi; admin cheklovi.
- `gmail.readonly` — **restricted scope** (https://developers.google.com/workspace/gmail/api/auth/scopes).
- Unverified apps (https://support.google.com/cloud/answer/7454865): "Personal mode" ilovalar verifikatsiyadan ozod; verifikatsiyasiz ilova 100 yangi user bilan cheklanadi.

**Qaror (standart):**
1. Agar mavjud bo'lsa "Personal mode". # VERIFY: 7 kunlik cheklov va restricted scope.
2. Aks holda External, **"In production"**, verifikatsiyaga yubormasdan. # VERIFY.
3. "Testing" faqat dev'da; production'ga o'tgach **yangi** refresh token.
4. `invalid_grant` -> Gmail moduli "reauth kerak" holati -> owner'ga bir martalik xabar.
5. Loopback/desktop client + owner kompyuterida `scripts/gmail_auth.py`. # VERIFY: OOB bekor, loopback ruxsat.

## 7. /wipe oqimi va ma'lumot qoldiqlari

### 7.1 Oqim (amalda, `app/bot/services/wipe_flow.py`, `app/core/wipe.py`, `app/wiring.py::build_wipe_registry`)
1. `/wipe <modul|all>` -> ogohlantirish + [Tasdiqlash] tugmasi (60-bit pending id, owner-bound).
2. Tugma -> yangi bir martalik kod (60-bit, TTL 5 daqiqa, alohida `kind`). Owner `WIPE <kod>` yozadi (fullmatch). Noto'g'ri/eskirgan/ikkinchi marta -> hech narsa o'chmaydi. Parallel ikki `WIPE kod` -> faqat bittasi claim qiladi.
3. **Backup sharti** (7.2) -> bajarilmasa `wipe.backup_failed`, hech narsa o'chirilmaydi.
4. `WipeRegistry.wipe(only=...)`: modullar `llm_cache, notes, pending_actions, reminders, reports, scheduled_jobs`. Bitta modul xatosi boshqasini to'xtatmaydi. Tizim joblari (`maintenance.*`) o'chirilmaydi; `reports` default sozlamaga qaytadi. `/wipe reminders` shu user'ning `pending_actions` (`kind LIKE 'reminder.%'`) va `llm_cache` (`task='reminder_parse'`, butun vazifa keshi) yozuvlarini ham o'chiradi (`app/modules/reminders/wipe.py`, P2-L1). Wipe oxirida `wal_checkpoint(TRUNCATE)`.
5. `audit_log`: har modul uchun `action="wipe"`, `entity=<modul>`, `entity_id="ok"|"failed"` (faqat nomlar; P2-L2).
6. Ataylab saqlanadi: `llm_usage` (byudjet manbai, mazmun yo'q; aks holda wipe byudjetni chetlab o'tishga xizmat qiladi), `audit_log`.

### 7.2 Oxirgi backup yangiligi tekshiruvi (fail-closed) — **amalda (P2-M2 yopilgan)**
- Variant (c) amalga oshirilgan, lekin `/backups` mount'i o'rniga alohida holat fayli bilan (hujum yuzasi kichikroq):
  - `docker/backup/backup.sh` muvaffaqiyatli shifrlashdan keyin `$BACKUP_STATUS_DIR/backup_status.json` ni atomik yozadi: `{"v":1,"at":<ISO-UTC>,"sha256_of_age_file":<hex>}` (mazmunsiz). Holat papkasi yozilmasa backup xato bilan tugaydi.
  - `docker-compose.yml`: named volume `backup-status` — backup konteyneri rw, bot `/backup-status:ro`. Bot `/backups` ni ko'rmaydi, age kaliti va yozish huquqi yo'q.
  - `app/core/backup_status.py`: `BackupStatus(path, max_age).check(clock)` -> `FRESH | STALE | MISSING` (fayl yo'q, buzuq JSON, tz'siz yoki kelajakdagi vaqt = MISSING); `wipe_hook(clock)` yangi bo'lmasa `BackupNotFresh` ko'taradi.
  - `app/main.py`: `WipeFlow(..., backup=backup_status.wipe_hook(clock))`; `app/bot/services/wipe_flow.py`: hookdagi HAR QANDAY istisno -> `wipe.backup_failed`, hech narsa o'chirilmaydi (fail-closed). Tekshiruv `WIPE <kod>` tasdiqlangandan keyin, registry chaqirilishidan oldin bajariladi.
- Sozlamalar (`app/core/config.py`, `.env.example`): `BACKUP_REQUIRED_FOR_WIPE` (default `true`; `false` bo'lsa hook ham, `backup.stale` alerti ham o'chadi — **faqat dev**), `BACKUP_MAX_AGE_HOURS` (default 26, 1..168), `BACKUP_STATUS_PATH` (default `/backup-status/backup_status.json`).
- Testlar: `tests/test_backup_status.py`, `scripts/test_backup_restore.sh` (holat fayli sha/vaqt, papka yo'q).
- Cheklov: oxirgi backup'dan keyingi (<= 26 soat) ma'lumot wipe bilan tiklab bo'lmas holda yo'qoladi; `wipe.warn` buni aytadi. Kuchliroq variantlar (a) trigger-fayl orqali wipe oldidan yangi backup, (b) bot ichida age bilan backup — egasi tanlasa ADR bilan.
- Ochiq kichik bandlar: `wipe.warn` matnida "oxirgi backup: <vaqt>" ko'rsatilmaydi va "24 soatgacha" deyiladi (chegara 26 soat) — bot-ux, Info. Prod'da `BACKUP_REQUIRED_FOR_WIPE=false` qo'yilishini kod taqiqlamaydi (RUNBOOK/deploy tekshiruvi). `backup-status` volume egaligi real `docker compose up` da sinalmagan (# VERIFY, devops).

### 7.3 Backuplarda wipe qilingan ma'lumot qoladi (8 haftagacha)
- Retention 14 kunlik + 8 haftalik (`docker/backup/backup.sh`). `/wipe` faqat jonli DB'ni tozalaydi; o'chirilgan ma'lumot shifrlangan backup'larda (va tanlansa tashqi nusxalarda) **8 haftagacha** yashaydi. Bu ataylab (tiklash imkoni).
- P2-L6 (amalda, `app/bot/i18n.py` `wipe.warn`): "wipe qilingan ma'lumot shifrlangan backuplarda 8 haftagacha qoladi" jumlasi qo'shilgan. Darhol butunlay yo'q qilish kerak bo'lsa: egasi qo'lda `backups/` (va tashqi nusxa) fayllarini o'chiradi — qaytarib bo'lmas amal, faqat egasi.

### 7.4 Jonli DB'dagi qoldiqlar (amalda, yopilgan)
- **P2-M1 (yopilgan):** `app/core/db.py` ulanishda `PRAGMA secure_delete=ON` ni majburlaydi (Debian default'iga tayanmaydi). `NotesRepository.fts_optimize()` (`INSERT INTO notes_fts(notes_fts) VALUES('optimize')`, faqat SQLite va `notes_fts` mavjud bo'lsa) `NotesService.delete` (`/delnote`) va `delete_all` (`/wipe notes`) tranzaksiyasida chaqiriladi, so'ng `wal_checkpoint_truncate()`; `WipeRegistry.wipe()` oxirida ham checkpoint (Postgres'da no-op, xatoda wipe buzilmaydi). Test (`tests/test_notes.py`): 20 noyob token o'chirilgach DB, `-wal`, `-shm` baytlarida 0 ta qoladi. Qoldiq: o'chirishdan OLDIN olingan backuplar (7.3).
- **P2-L1 (yopilgan):** 7.1 4-band; test `test_reminders_wipe_clears_pending_and_parse_cache`. Qaydlar LLM'ga va `pending_actions` ga tushmaydi, `/wipe notes` uchun qo'shimcha tozalash kerak emas.
- **P2-L5 (yopilgan, RUNBOOK):** RUNBOOK 7.4/7.5 yagona `umask 077` papka, `shred -u restored.db`, `app.db.before-restore` ni 7 kun ichida o'chirish, restore'ni iloji bo'lsa owner kompyuterida qilish. Cheklov: `shred` SSD/COW fayl tizimlarida kafolat bermaydi.

## 8. Log redaction va `exc_frames` siyosati (amalda, `app/core/logging.py`)
- JSON log. `RedactionFilter`: bot token (URL ichida `bot<TOKEN>` ham), `AIza...`, `sk-ant-`, `sk-proj-`, Bearer, `?key=`, karta, telefon, summa naqshlari maskalanadi; bundan tashqari settings'dagi barcha `SecretStr` qiymatlar **literal** almashtiriladi (`register_secrets`).
- **Istisnolar:** `JsonFormatter` istisno xabarini va traceback matnini YOZMAYDI; faqat `exc_type` va `exc_frames` (`dir/file.py:line:funksiya`, oxirgi 25 ta). Sabab: `aiohttp ClientResponseError` kabi xabarlar URL'da token, ValueError'lar foydalanuvchi matnini olib yuradi. `on_error` handler `exc_frames` ni `extra` orqali yozadi. Alert matnlari ham faqat `type(exc).__name__`.
- **Mazmun siyosati:** log chaqiruvlarida faqat id, son, tur, kod. Eslatma/qayd matni, qidiruv so'rovi, teg nomlari, summa, koordinata log'ga tushmaydi (testlar bilan).
- **Darajalar:** prod + `LOG_LEVEL=DEBUG` -> konfiguratsiya xatosi (fail-fast) va `setup_logging(prod=True)` root'ni INFO'ga clamp qiladi. SDK loggerlari (`anthropic`, `openai`, `google_genai`, `httpx`, `httpcore`, `httpx2`, `httpcore2`, `aiogram`, `sqlalchemy.engine`) WARNING'gacha clamp.
- Begona foydalanuvchi: xom ID emas, HMAC-SHA256 (alohida hosilaviy kalit) 12 hex; daqiqada 1 ta jamlangan yozuv + `suppressed` soni.

## 9. Owner-only va private chat (amalda, `app/bot/middlewares/owner_only.py`)
- `dp.update.outer_middleware`: barcha update turlari (callback ham) `from_user.id == OWNER_TELEGRAM_ID` (raqamli, env). `from_user is None` -> drop (fail-closed). Begonaga javob yo'q.
- `chat.type != "private"` -> drop (chat yo'q bo'lsa ham drop): bot guruhga qo'shilsa ham owner'ning guruhdagi buyrug'iga javob guruhga ketmaydi.
- `allowed_updates=["message","callback_query"]`. RUNBOOK: BotFather `/setjoingroups` -> Disable.
- Ikkinchi qatlam: `OwnerBoundFilter` (callback `owner_id`) va servislarda `user_id` scoping.

## 10. Byudjet qo'riqchisi (amalda, `app/llm/budget.py`, `limits.py`)
- `LLM_MONTHLY_BUDGET_USD` (default 3), `LLM_HARD_CAP_USD` (default 5, budget'dan kichik bo'lolmaydi).
- 80% -> bir martalik ogohlantirish; budget -> nomuhim (`critical=False`) tasklar to'xtaydi; `critical=True` tasklar (`intent_classify`, `reminder_parse`, `finance_parse`) hard cap'gacha ishlaydi; hard cap -> HAMMA tasklar (STT ham) to'xtaydi, reminder faqat qoidaviy parser bilan ishlaydi. Bildirishnomalar oyiga bir marta (`settings` jadvalida).
- Poyga himoyasi: `reserve` lock ostida `spent + reserved + estimate > hard_cap` -> blok; har urinish (repair ham) qayta rezerv. `Semaphore(2)` + sliding window 20 chaqiruv/daqiqa.
- Konservativlik: noma'lum model -> `FALLBACK_PRICE`, narx `ROUND_CEILING`, 5xx/timeout/tarmoq xatosida taxminiy narx yoziladi (`maybe_billed`), invalid_json ham hisoblanadi. `llm_usage` `/wipe` bilan o'chirilmaydi.

## 11. Qolgan ochiq xavflar
| ID | Daraja | Xavf | Shart / egasi |
|---|---|---|---|
| M-4 qoldig'i | Medium (Gmail'da High'ga ko'tariladi) | `mask_text` OTP naqshlari ba'zi shakllarni o'tkazib yuboradi (bo'shliqli/tireli kodlar, "one-time password", kod so'zdan oldin, yangi qator bilan ajratilgan); kirish sxemalarida `sensitive` maydoni yo'q (N-5) | **Email kontenti LLM'ga yuborilishidan OLDIN**: Gmail adapterida bank/OTP xat filtri (yuboruvchi + kalit so'z, fail-closed), `EmailItemIn` da majburiy `sensitive`. llm-engineer + integrations-engineer-gmail |
| I-2 | Info | Email summary'dan URL olib tashlanmaydi | Gmail fazasi |
| P2-L2 qoldig'i | Low | `wipe.backup_failed` (rad etilgan urinish) `audit_log` ga yozilmaydi (`wipe_flow.py` darajasida) | bot-ux: `audit.add(user, "wipe.backup_failed", entity=...)` |
| P2-L3 qoldig'i | Low | `backup.stale` alerti kunlik: 24-48 soat kechikish | Qabul qilingan; kerak bo'lsa tekshiruv tezligini oshirish (devops) |
| — | Info | `wipe.warn` "24 soatgacha" deydi, chegara 26 soat; "oxirgi backup: <vaqt>" ko'rsatilmaydi (7.2) | bot-ux |
| — | Info | Prod'da `BACKUP_REQUIRED_FOR_WIPE=false` kod bilan taqiqlanmagan | backend-core (prod'da validator) yoki RUNBOOK tekshiruv ro'yxati |
| — | Operatsion | Tashqi backup nusxasi yo'q (3.2) | Egasining tanlovi |
| — | Operatsion | Production deploy, VPS hardening, prod kaliti bilan restore mashqi, `backup-status` volume real Docker sinovi hali qilinmagan | devops + egasi |
| I-3, I-4, P2-I1 | Info | security-reviewer handoff'ida | — |

**Yopilgan (Faza 2 tuzatishlari, handoff + grep bo'yicha; security-reviewer qayta sharhi kutilmoqda):**
| ID | Qayerda |
|---|---|
| P2-M1 FTS5 qoldiqlari | `app/core/db.py` (`secure_delete=ON`, `wal_checkpoint_truncate`), `app/modules/notes/repository.py` (`fts_optimize`), `app/modules/notes/service.py`, `app/core/wipe.py` (7.4) |
| P2-M2 wipe oldidan backup | `app/core/backup_status.py`, `app/main.py` (`wipe_hook`), `docker/backup/backup.sh`, `docker-compose.yml` (`backup-status` volume `:ro`) (7.2) |
| P2-L1 modul wipe nusxalari | `app/modules/reminders/wipe.py` |
| P2-L2 audit | `app/core/wipe.py` (`configure_audit`), `app/wiring.py` (qoldiq yuqorida) |
| P2-L3 backup alerti | `app/wiring.py` maintenance `backup_status`, `BackupStatus.alert_if_unhealthy` |
| P2-L4 backup tarmog'i | `docker-compose.yml` `network_mode: none` |
| P2-L5 restore qoldiqlari | `docs/RUNBOOK.md` 7.4/7.5 |
| P2-L6 retention ogohlantirishi | `app/bot/i18n.py` `wipe.warn` |
| P2-I4, P2-I5 | CI age SHA256 pin; `.dockerignore` age naqshlari |

## 12. Boshqa qoidalar
- Karta raqami/CVV saqlanmaydi; LLM'ga faqat maskalangan holda.
- Bank/OTP/parol xatlari: lokal filtr fail-closed, testlar bilan (reja, Gmail fazasi).
- Backup restore: CI'da avtomatik sinov (`scripts/test_backup_restore.sh`); prod kaliti bilan qo'lda mashq birinchi backup'dan keyin va har chorakda (RUNBOOK 7.6).

## 13. # VERIFY ro'yxati (security)
- Google "Personal mode" mavjudligi va token muddati; unverified production + restricted scope 7 kunlik cheklovsiz.
- Gmail `format=metadata` da `Authentication-Results` header.
- LLM/STT provayderlarining API data retention / training siyosati (Anthropic, OpenAI, Google paid).
- GitHub fine-grained token maksimal muddati.
- Telegram `callback_data` 64 bayt cheklovi.
- `PRAGMA secure_delete=ON` faqat ilova engine'ining ulanish pragmalarida (`app/core/db.py`); `alembic` CLI ulanishida qo'llanmaydi (migratsiyalar foydalanuvchi ma'lumotini o'chirmaydi, xavf past). Image yangilanganda bayt-darajali test (`tests/test_notes.py`) yashil qolishini kuzatish.
- `backup-status` volume egaligi (uid 10001) va `network_mode: none` real `docker compose up` da (devops VERIFY 1).
- Open-Meteo bepul API shartlari (nomtijoriy, CC BY 4.0).
- Anthropic 1h prompt-cache yozish koeffitsienti; `is_maybe_billed` 4xx farazi.
