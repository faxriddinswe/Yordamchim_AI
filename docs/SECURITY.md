# SECURITY

> Holat: **Faza 2** (2026-11-30). Muallif: solution-architect. Manba: `docs/handoff/security-reviewer.md` (Faza 1, Faza 1 qayta, Faza 2 sharhlari), boshqa `docs/handoff/*.md`, `docs/RUNBOOK.md`, `docs/ARCHITECTURE.md`.
> Har bandda **holat** ko'rsatilgan: `amalda` (kodda bor va security-reviewer tasdiqlagan), `talab` (qaror qabul qilingan, kod hali to'liq emas), `reja` (keyingi fazalar).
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
| **R**epudiation | Kim/nima o'chirdi bilinmaydi | `audit_log` (`action="wipe"`, faqat modul nomlari). Qoldiq: xato/qisman yo'l yozilmaydi (P2-L2) | qisman |
| **I**nformation disclosure | Loglarda sir/kontent | 8-bo'lim | amalda |
| I | DB yoki backup o'g'irlanishi | Backup `age` bilan shifrlangan, maxfiy kalit serverda yo'q; `/wipe`. Qoldiq: FTS5 indeksida o'chirilgan qayd tokenlari (P2-M1) | qisman |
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
| Hosting provayder (VPS) | Butun DB disk ustida (ochiq), shifrlangan backup'lar `/backups` da | — | Disk darajasida provayderga ishonch. Production deploy hali qilinmagan |

### 3.2 Backup va tashqi saqlash
| Manzil | Nima ketadi | Holat |
|---|---|---|
| Lokal `/backups` (server diski) | Faqat `age` bilan shifrlangan `app-<UTC>.db.age` (14 kunlik + 8 haftalik) | amalda |
| Tashqi (off-host) saqlash | Faqat shifrlangan `*.db.age`. Variantlar (RUNBOOK 7.3): (a) uy kompyuteri/NAS'dan **pull** rsync (tavsiya: VPS'da tashqi kalit yo'q), (b) rclone -> bulut (B2/S3/Drive; faqat yozish ruxsatli kalit VPS'da), (c) haftalik Telegram document (app kodi kerak, qilinmagan) | **Egasining tanlovi kutilmoqda.** Tanlanmaguncha tashqi nusxa YO'Q: server diski yo'qolsa backup'lar ham yo'qoladi |

Ochiq (shifrlanmagan) snapshot faqat backup konteynerining tmpfs'ida (0600, `mktemp -d` 0700) yashaydi va `trap` bilan o'chiriladi; `memswap_limit=mem_limit` (swap'ga tushmaydi). Backup konteyneriga `.env` berilmaydi (faqat `BACKUP_*`).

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
- `.gitignore`: `.env`, `*.age`, `age-key*.txt`, `key.txt`, `backups/`. `.dockerignore` ga age naqshlari qo'shilishi tavsiya (P2-I5).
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
4. `WipeRegistry.wipe(only=...)`: modullar `llm_cache, notes, pending_actions, reminders, reports, scheduled_jobs`. Bitta modul xatosi boshqasini to'xtatmaydi. Tizim joblari (`maintenance.*`) o'chirilmaydi; `reports` default sozlamaga qaytadi.
5. `audit_log("wipe", entity=<modullar>)` (faqat nomlar).
6. Ataylab saqlanadi: `llm_usage` (byudjet manbai, mazmun yo'q; aks holda wipe byudjetni chetlab o'tishga xizmat qiladi), `audit_log`.

### 7.2 Oxirgi backup yangiligi talabi (fail-closed) — **talab, kod ulanmagan (P2-M2 ochiq)**
- Hozir `WipeFlow(backup=None)`: hook jimgina o'tkazib yuboriladi. Bu SECURITY talabiga zid; prod'da `/wipe` ishlatilishidan OLDIN yopilishi shart.
- Talab (minimal, security-reviewer varianti (c)): wipe oldidan hook `/backups/daily` (bot konteyneriga **read-only** mount) ichidagi eng yangi `*.db.age` fayl yoshini tekshiradi. Fayl yo'q, o'qib bo'lmaydi yoki yoshi **> 26 soat** -> **rad etadi** (`wipe.backup_failed`, hech narsa o'chirilmaydi). Har qanday kutilmagan xato ham rad (fail-closed). `wipe.warn` matnida "oxirgi backup: <mahalliy vaqt>" ko'rsatiladi.
- Cheklov: oxirgi backup'dan keyingi (<= 26 soat) ma'lumot wipe bilan tiklab bo'lmas holda yo'qoladi; egasi buni ogohlantirishda ko'radi. Kuchliroq variantlar (a) trigger-fayl orqali wipe oldidan yangi backup, (b) bot ichida age bilan backup (hujum yuzasi oshadi) — egasi tanlasa ADR bilan.
- Bot konteyneriga age kaliti yoki `/backups` ga yozish huquqi berilmaydi.
- Egalar: devops (read-only mount) + bot-ux (hook, matn).

### 7.3 Backuplarda wipe qilingan ma'lumot qoladi (8 haftagacha)
- Retention 14 kunlik + 8 haftalik (`docker/backup/backup.sh`). `/wipe` faqat jonli DB'ni tozalaydi; o'chirilgan ma'lumot shifrlangan backup'larda (va tanlansa tashqi nusxalarda) **8 haftagacha** yashaydi. Bu ataylab (tiklash imkoni).
- Talab (P2-L6, bot-ux): `wipe.warn`/`wipe.done` matnida "zaxira nusxalarda 8 haftagacha qoladi" jumlasi. Darhol butunlay yo'q qilish kerak bo'lsa: egasi qo'lda `backups/` (va tashqi nusxa) fayllarini o'chiradi — qaytarib bo'lmas amal, faqat egasi.

### 7.4 Jonli DB'dagi qoldiqlar (ochiq)
- **P2-M1 (Medium, ochiq):** FTS5 external-content indeksida o'chirilgan qayd tokenlari (deyarli butun matn) segment birlashtirilguncha DB faylida va keyingi backup'larda qoladi. Talab: `notes` wipe va `/delnote` dan keyin `INSERT INTO notes_fts(notes_fts) VALUES('optimize')`; `PRAGMA secure_delete=ON` ni `sqlite_pragmas` da majburlash (Debian default'iga tayanmaslik); wipe oxirida `PRAGMA wal_checkpoint(TRUNCATE)`; baytlar darajasida test. Egasi: backend-core.
- **P2-L1 (Low):** `/wipe reminders` alohida ishlatilganda eslatma matni `llm_cache.response` (30 kun TTL) va `pending_actions.payload` da qoladi. `/wipe all` ularni ham tozalaydi. Talab: reminders wipe `llm_cache` dan `task='reminder_parse'` va `pending_actions` dan `kind LIKE 'reminder.%'` ni ham o'chirsin.
- **P2-L5 (Low):** restore'dan keyin ochiq `restored.db` va `app.db.before-restore` nusxalari; RUNBOOK 7.4/7.5 yo'llarini birlashtirish, `umask 077`, `shred -u`.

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
| P2-M2 | Medium | `/wipe` oldidan backup yangiligi tekshirilmaydi (7.2) | Prod'da `/wipe` dan OLDIN. devops + bot-ux |
| P2-M1 | Medium | FTS5 qoldiq tokenlari (7.4) | Keyingi relizdan OLDIN. backend-core |
| M-4 qoldig'i | Medium (Gmail'da High'ga ko'tariladi) | `mask_text` OTP naqshlari ba'zi shakllarni o'tkazib yuboradi (bo'shliqli/tireli kodlar, "one-time password", kod so'zdan oldin, yangi qator bilan ajratilgan); kirish sxemalarida `sensitive` maydoni yo'q (N-5) | **Email kontenti LLM'ga yuborilishidan OLDIN**: Gmail adapterida bank/OTP xat filtri (yuboruvchi + kalit so'z, fail-closed), `EmailItemIn` da majburiy `sensitive`. llm-engineer + integrations-engineer-gmail |
| I-2 | Info | Email summary'dan URL olib tashlanmaydi | Gmail fazasi |
| P2-L1, P2-L5 | Low | 7.4 | scheduler-reminders + backend-core; devops |
| P2-L2 | Low | `audit_log` wipe xatolarini yozmaydi | bot-ux |
| P2-L3 | Low | Backup muvaffaqiyatsizligida owner'ga alert yo'q (faqat healthcheck) | devops: kunlik "eng yangi backup > 26 soat" -> `alerts.notify_owner("backup.stale")`; 7.2 hook bilan bir xil tekshiruv |
| P2-L4 | Low | Backup konteyneri default tarmoqda | devops: `network_mode: none` |
| P2-L6 | Low | Wipe matni backup retention haqida aytmaydi (7.3) | bot-ux |
| — | Operatsion | Tashqi backup nusxasi yo'q (3.2) | Egasining tanlovi |
| — | Operatsion | Production deploy, VPS hardening, prod kaliti bilan restore mashqi hali qilinmagan | devops + egasi |
| I-3, I-4, P2-I1, P2-I4, P2-I5 | Info | security-reviewer handoff'ida | — |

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
- `PRAGMA secure_delete` default'i `python:3.12-slim` sqlite kompilyatsiyasiga bog'liq (bugun 1); digest yangilanganda o'zgarishi mumkin.
- FTS5 `automerge` qoldiq tokenlar yashash muddati (o'lchanmagan).
- Open-Meteo bepul API shartlari (nomtijoriy, CC BY 4.0).
- Anthropic 1h prompt-cache yozish koeffitsienti; `is_maybe_billed` 4xx farazi.
