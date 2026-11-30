# Handoff: integrations-engineer-gmail (Faza 4: Gmail digest, F1)

Sana: 2026-11-30. Tekshiruv: `ruff check`/`ruff format --check` toza, `mypy` strict (210 fayl) toza, `pytest` 702 yashil, umumiy coverage 97%, `app/modules/gmail` ~97% (CLI `main` parser va 2-3 himoya satrlari tashqari). Haqiqiy Google client YO'Q: hammasi fake Gmail klienti/transport bilan; haqiqiy chaqiruv sinalmagan (# VERIFY ro'yxati pastda va `OPEN_QUESTIONS.md` G).

## Nima qilindi
| Joy | Mazmun |
|---|---|
| `migrations/versions/20261130_0005_gmail.py` | revision `0005` (down `0004`, zanjir: 0001->0002->0003->0004->0005, bitta head, `alembic check` toza, downgrade sinalgan). `gmail_accounts` (UNIQUE user, `token_encrypted` Fernet, status connected/reauth_required), `gmail_state` (history_id, last_synced_at, last_full_sync_at, last_error_code), `email_items` (UNIQUE user+message id; `sensitive`, `content_hash`, `tag`, `notified_at`; TANA YO'Q) |
| `app/modules/gmail/` | `config` (GMAIL_* ro'yxatlar, Desktop JSON), `crypto` (Fernet/MultiFernet), `oauth` (PKCE S256, faqat readonly, invalid_grant), `http` (aiohttp, retry/backoff/Retry-After), `client` (Gmail REST, kvota limiter), `accounts` (token DB + refresh), `filters` (sezgir + pre-filtr), `classify` (qoidaviy + LLM), `sync` (inkremental pipeline), `repository`, `service` (`GmailService`), `sections` (08:00 bo'limi), `jobs`, `wipe`, `wiring`, `cli`, `api` (public) |
| `docs/GMAIL_SETUP.md` | Egasi uchun aniq qadamlar (Personal/External, Testing 7 kun, In production, ulash A/B, uzish, xatolar jadvali) |
| `app/llm/schemas/tasks.py`, `app/llm/tasks.py`, `app/llm/prompts/email_classify_summarize.v2.md` | **N-5 yopildi**: `EmailItemIn.sensitive` va `EmailBatchInput.sensitive` MAJBURIY (default yo'q), `exclude=True` (provayderga/kesh kalitiga ketmaydi); `sensitive=True` element yaratib bo'lmaydi (ValidationError), batch `True` -> `LLMService.run` `ValueError` (provayder chaqirilmaydi). Prompt **v2** (v1 fayl o'chirildi): kirish ishonchsiz ma'lumot, ko'rsatmalarga ergashma, summary'da URL/email/kod yo'q. Kesh kaliti yangilanadi. `tests/test_llm_service.py`, `test_llm_security.py` 3 joyda `sensitive=False` qo'shildi |
| `app/wiring.py`, `app/main.py`, `app/models.py` (minimal) | `start_scheduler` oxirida `attach_gmail(...)` (GMAIL_ENABLED=false -> None, hech narsa ulanmaydi); `SchedulerRuntime.gmail`; `build_wipe_registry(..., gmail=)`; `main.py`: `gmail=` wipe ga va `services["gmail"]`; `app/models.py`: `gmail_models` |
| `pyproject.toml`, `uv.lock` | `cryptography==50.0.2` aniq pin (avval tranzitiv; S23). `uv lock --offline` bilan lock yangilandi (finance'ning matplotlib qatorlari ham lockda) |
| `.env.example`, `.gitignore` | `GMAIL_*` bo'lim; `secrets/` |
| Testlar | `tests/test_gmail_{filters,oauth,client,pipeline,service,cli_http}.py`, `tests/gmail_helpers.py` (FakeGmailClient: pagination, history, 404 reset, fail_with; FakeTransport; LLM responder) |

## Qanday ishlatish (bot-ux uchun `/gmail` servisi; `services["gmail"]`, None bo'lsa buyruq "Gmail o'chirilgan" desin)
```python
st = await gmail.status(user_ctx)           # GmailStatus(connected, state, email_masked, last_synced_at, last_error_code, counts_24h, text)
start = await gmail.begin_connect(user_ctx) # ConnectStart(url, expires_at, instructions)  /gmail connect
st = await gmail.finish_connect(user_ctx, pasted)  # /gmail code <manzil>; OAuthFlowError / ScopeNotAllowed (xabarda sir yo'q)
view = await gmail.digest_preview(user_ctx) # DigestView(important, other, counts, reauth_required)  oxirgi digest
res = await gmail.sync_now(user_ctx)        # SyncResult | None (ulanmagan/reauth)
ok = await gmail.disconnect(user_ctx)       # token o'chadi + Google'da revoke; ALOHIDA tasdiq (bot-ux)
await gmail.important_since(user_ctx, since); await gmail.recent_tagged(user_ctx, "job_alert", since)
body = await gmail.read_body(user_ctx, message_id)  # jobs uchun: tana ON DEMAND, SAQLANMAYDI; sezgir bo'lsa None
gmail.subscribe(async def hook(ev: EmailEvent))     # jobs keyingi fazada ulanadi
```
- `/gmail code <manzil>` xabarini bot-ux **darhol o'chirishi** (delete_message) va logga yozmasligi kerak (kod PKCE bilan bir martalik, lekin baribir).
- Handler `finish_connect` xatolarini (`OAuthFlowError`, `ScopeNotAllowed`) `e.code` bilan ko'rsatsin.
- `EmailEvent` (jobs): `user_id, message_id, sender, subject, summary, category, tag (job_alert|job_reply|None), received_at, auth_pass, labels`. Hodisa FAQAT sezgir bo'lmagan va (`important` yoki tag job_*) xatlar uchun. Hook xatosi sinxni buzmaydi; hodisa qayta yuborilmaydi (DB'dan `recent_tagged` bilan to'ldiring).

## Arxitektura qisqacha
- **Pipeline** (`sync.py`): ID yig'ish (history.list; 404 -> `HistoryExpired` -> `messages.list q=newer_than:Nd` to'liq sinx, bo'shliq bo'lsa N kengayadi; historyId getProfile'dan OLDINDAN olinadi) -> DBdagilarni tashlash -> `messages.get format=metadata` (5 parallel, kvota 4500 birlik/daq) -> **sezgir filtr** -> job-board/muhim jo'natuvchi qoidasi (LLM'siz) -> pre-filtr (promo/social/forums/List-Unsubscribe/List-Id/bulk/deny -> 'ignore', LLM'siz) -> dublikat xesh (HMAC; oldingi LLM tasnifi 30 kun) -> LLM batch<=10 yoki fallback -> `email_items`. `history_id` faqat hamma yozilgandan KEYIN saqlanadi; qayta urinish dublikatsiz (UNIQUE + ON CONFLICT DO NOTHING). Bir sinxda max `GMAIL_MAX_MESSAGES_PER_SYNC` (200, eng yangilari).
- **Sezgir filtr** (`filters.py`): QATTIQ (OTP/kod iboralari uz/ru/en, parol/tiklash/2FA, karta raqami/CVV/maskalangan karta, "kod so'zi + 3-8 raqam", LLM `mask_text` biror narsani o'zgartirsa, jo'natuvchi manzili parse bo'lmasa) hech qachon o'chmaydi; YUMSHOQ (bank/to'lov domenlari ro'yxati, to'lov/bank/karta kalit so'zlari, `CATEGORY_PURCHASES`) faqat `GMAIL_JOB_SENDERS`/`GMAIL_ALLOW_SENDERS` jo'natuvchilari uchun o'tkaziladi (hh.uz xabarnomalari "bank analitigi" kabi so'zlar tufayli yo'qolmasin). Normalizatsiya: NFKC (to'liq kenglik), Unicode raqamlar, ko'rinmas belgilar, apostrof variantlari. Sezgir xat: `email_items` da `sender/subject/summary/content_hash = NULL`, `category='ignore'`, `sensitive=True`, `filter_reason='sensitive:<kod>'`; LLM, hodisa, bildirishnoma, digest matniga KIRMAYDI (digestda faqat soni: "N ta bank/xavfsizlik xati ko'rsatilmadi"). `EmailClassifier` ichida ikkinchi tekshiruv (defense in depth).
- **M-4 qoldig'i**: sanitizer (Faza 2 da llm-engineer yopgan) bilan birga gmail filtri bo'shliq/tire bilan bo'lingan kodlar, "one-time password", to'liq kenglikdagi raqamlar, kod oldin kalit so'z keyin, yangi qator bilan ajratilgan holatlarni testlarda (`test_gmail_filters.py`) yopadi. `sanitize.py` o'zgartirilmadi.
- **I-2 yopildi**: LLM `summary` -> `clean_summary` (boshqaruv belgilari, URL, email, `mask_text`, <=200).
- **Tasnif xaritasi**: LLM `important` -> important; `job_related` -> other (+tag `job_related`), lekin javob/taklif kalit so'zi (interview/suhbat/taklif/offer/...) bo'lsa important+`job_reply`; `finance_notice`, `other` -> other; `newsletter`, `social` -> ignore. Fallback: `GMAIL_IMPORTANT_SENDERS` yoki `GMAIL_IMPORTANT_KEYWORDS` (Interview/Taklif/Dars/... uz/ru/en) -> important, aks holda other; summary = subject. LLM xatosi (`LLMError` ning hammasi: o'chiq/byudjet/rate-limit/invalid) -> fallback, sinx buzilmaydi.
- **Bildirishnoma**: DB'dagi `notified_at IS NULL` va `category='important'` va `received_at` oxirgi 24 soat; sinxda max 5 ta (`GMAIL_NOTIFY_LIMIT_PER_SYNC`) + "Yana N ta" qatori; yuborish xatosi -> keyingi sinxda qayta; eski (>24s) va birinchi (initial) sinx xatlari jimgina digestga. Telegram matni: jo'natuvchi, sarlavha, xulosa (plain text).
- **invalid_grant** (refresh yoki 401 qayta urinishdan keyin): akkaunt `reauth_required`, owner'ga **bir marta** alert (`gmail.reauth`, faqat holat o'zgarganda), keyingi sinxlar API'ga murojaat qilmaydi, 08:00 hisobotda eslatma, `finish_connect` holatni tiklaydi.
- **Token**: `gmail_accounts.token_encrypted = Fernet(JSON{refresh_token, access_token})` (kalit `APP_ENCRYPTION_KEY`; `TokenCipher(key, extra_keys=[eski...])` bilan MultiFernet rotatsiyasi, `rotate()` tayyor, avtomatik rotatsiya job'i yo'q). DB'da ochiq token yo'q (test), logga tushmaydi (test: logda sender/subject/token yo'q), `TokenSet` repr'i tokenni yashiradi, xato xabarlarida qiymat yo'q.
- **/wipe**: nom `gmail` = `email_items` + sinx metama'lumoti (kursor `history_id` QOLADI, aks holda keyingi sinx wipe qilingan xatlarni qayta yuklaydi). Token ATAYLAB `/wipe all` ga kirmaydi: `GmailService.disconnect` (alohida tasdiq bot-ux'da). Retention: `maintenance` vazifasi `gmail_items` (90 kun).

## Qarorlar / chetlanishlar
- Jadval nomlari topshiriq bo'yicha `gmail_accounts`/`gmail_state` (DB_SCHEMA.md'da `oauth_tokens`/`gmail_sync_state`): arxitektor hujjatni moslashtirsin. `email_items` ga qo'shilgan ustunlar: `sensitive`, `content_hash`; sezgir qatorlarda `sender/subject` NULL (DB_SCHEMA faqat `summary` NULL degan edi).
- Google OAuth: OOB bekor; device flow `gmail.readonly` ni qo'llamaydi (rasmiy) -> loopback + PKCE. Telegram varianti "manzilni yuborish" (sahifasiz loopback), CLI `auth` to'liq loopback. Konsol qadamlari: `docs/GMAIL_SETUP.md`.
- Gmail uchun alohida `GmailSettings` (`app/modules/gmail/config.py`, env prefiks `GMAIL_`): core `Settings` o'zgartirilmadi.
- `app/core/security.py` (Fernet) o'rniga `app/modules/gmail/crypto.py` (core'ga tegmaslik uchun); boshqa modul ham shifrlashi kerak bo'lsa core'ga ko'tariladi.
- Gmail klienti httpx emas aiohttp (loyihada aiohttp bor, `reports/http.py` bilan bir xil timeout 5/20/30; `app/core/http.py` hali yo'q). Retry: 4 urinish, exponential backoff + jitter, `Retry-After` hurmat qilinadi, 429/5xx/403 rateLimit/timeout.
- `ruff format app tests migrations` butun repoda ishlatildi (6 fayl qayta formatlandi; ko'pi o'zimniki, finance fayllari ham tegishi mumkin: faqat format).

## # VERIFY (haqiqiy Google bilan hech narsa sinalmagan)
1. Telegram oqimi (loopback manzilni qo'lda yuborish) va `access_type=offline`/`prompt=consent` desktop client'da.
2. `format=metadata` javobida `snippet`, `Authentication-Results` header; `CATEGORY_PURCHASES` label nomi; `q=newer_than:2d` sintaksisi.
3. Personal audience egasining konsolida mavjudligi; production+unverified token muddati amalda.
4. `messages.list` `labelIds` takroriy parametr (yarl bilan sinalgan, Gmail bilan emas); kvota raqamlari (rasmiy, 6000/daq).
5. Real LLM bilan `email_classify_summarize` v2 sifati va narxi (live eval yo'q): taxminan 200 xat/kun * ~150 token. Sxema (strict JSON Schema) provayderlarda rad etilmasligi.
6. Bank/OTP naqshlari evristik: yolg'on musbat (masalan "card", "bank", "payment", "verify your" iboralari) xatni 'sensitive' qiladi (xavfsiz tomon); yolg'on manfiy (kalit so'zsiz kod, boshqa til/imlo) mumkin. Uzcard/Humo/Click xat namunalari bilan sozlash kerak (egasi namuna bersa `GMAIL_SENSITIVE_SENDERS`/qoidalar to'ldiriladi).

## Ochiq xavflar
- **Prompt injection (qoldiq)**: LLM xatdagi ko'rsatmaga aldanib `important` kategoriya va ixtiyoriy (lekin URL/kodsiz, <=200 belgi) xulosa qaytarishi mumkin -> soxta "muhim" bildirishnoma (phishing matni Telegramga tushadi). Himoya: asbobsiz, sxema, tozalangan summary; bildirishnomada havola yo'q. Telegram'da sender manzili ko'rsatilmaydi (faqat nom): display-name spoofing xavfi; `auth_pass` hodisada bor, lekin bildirishnomada hozir ishlatilmaydi.
- Sezgir xatning mavjudligi (soni, vaqti, `filter_reason` kodi) DBda qoladi; mazmuni yo'q.
- Bir process faraz: `_pending` (ulash) va sinx lock xotirada; restartdan keyin `/gmail connect` qayta.
- Birinchi sinxda xatlar soni cheklangan (200, oxirgi 2 kun), undan eskisi yuklanmaydi (maqsadli).
- Bir sinxda 200 xat -> ~20 LLM chaqiruvi: LLM limiter (20/daq) tufayli keyingilari fallback'ga tushishi mumkin (qayta tasnif qilinmaydi).
- `llm_cache` TTL (30 kun) email xulosalarini saqlaydi (OPEN_QUESTIONS E); `llm_cache.response` ham `/wipe llm_cache` bilan tozalanadi.
- `SECURITY.md` yangilanishi (arxitektor): 3.3 jadval (Telegram: email sender-nomi/sarlavha/xulosa; LLM: sender+subject+snippet<=500, URL'siz, sezgir emas; Google), 5.7 va 11 (I-2, N-5, M-4 yopildi), 6-bo'lim (Personal audience rasmiy; Telegram oqimi), `DB_SCHEMA.md` (jadval nomlari/ustunlar), `ARCHITECTURE.md` 6.3 (sezgir qator mazmunsiz, hash, fallback) va 4.1 (`modules/gmail`). Men bu fayllarga tegmadim.
- Boshqa agentlar: bot-ux `/gmail` buyruqlari (`connect`, `code`, `status`, `digest`, `disconnect` + alohida tasdiq), `services["gmail"]` Optional; devops `secrets/` mount (read-only) va `GMAIL_*` env.
