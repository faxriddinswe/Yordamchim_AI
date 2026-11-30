# security-reviewer handoff

## Faza 1 xavfsizlik sharhi (2026-11-30)

**Ko'rib chiqilgan:** commit `3f12dae` (Phase 1: LLM wrapper, bot basics, Docker/CI, /cost wiring) va to'liq `app/`, `docker/`, `docker-compose.yml`, `.github/workflows/ci.yml`, `.env.example`, `.gitignore`, `.dockerignore`, `pyproject.toml`, `uv.lock`, `git log -p --all`.
**Mezon:** `docs/SECURITY.md` (STRIDE, 3-5, 7-bo'limlar), `docs/BRIEF.md`.
**Kod o'zgartirilmadi.** Tuzatishlar orkestrator orqali tegishli agentlarga.

### Xulosa
- **Ochiq High: YO'Q.** Faza 1 shartli tasdiqlanadi: M-1 va M-2 ovozli xabar (STT) / fayl yuklash va Gmail fazalaridan OLDIN, M-3 va M-4 email/vakansiya kontenti LLM'ga yuborila boshlashidan OLDIN yopilishi shart. Aks holda ular High'ga ko'tariladi.
- Medium: 7, Low: 9, Info: 4.

### Haqiqatan bajarilgan tekshiruvlar
| Tekshiruv | Natija |
|---|---|
| `uv export --frozen --no-emit-project --no-hashes` + `pip-audit==2.10.1 --disable-pip --no-deps` (CI bilan bir xil) | `No known vulnerabilities found` (188 qatorli requirements) |
| `uv audit --frozen` (uv 0.13.8, experimental) | `Found no known vulnerabilities ... in 65 packages` |
| Git tarixida sir qidirish (`git log -p --all`: bot token, `sk-`, `sk-ant-`, `AIza`, `ghp_`, `github_pat_`, `BEGIN ... KEY`) | Faqat testdagi soxta qiymatlar (`123456789:AAAA...`, `sk-ant-secret-value`). Haqiqiy sir yo'q |
| Kuzatilayotgan fayllar | `.env` yo'q, faqat `.env.example` (bo'sh qiymatlar). `.env`, `.claude/settings.local.json` `.gitignore` da (`git check-ignore` tasdiqladi) |
| CI action SHA pinlari `git ls-remote` bilan | 4 tasi ham tegga mos: checkout v7.0.1 `3d3c42e5`, setup-uv v10.4.0 `1db35dd8`, setup-buildx v4.4.1 `f87e5991`, build-push v7.4.0 `c3c9e263` |
| `redact_text` ni amalda sinash | Bot token URL ko'rinishida va haqiqiy Gemini kaliti maskalanMAYDI (M-1) |
| SDK manbasi (`.venv`) | `anthropic/_base_client.py:604` DEBUG'da to'liq request options (prompt matni) ni log qiladi (M-2). `aiohttp ClientResponseError.__str__` URL'ni chiqaradi (`client_exceptions.py:110`), aiogram `stream_content` `raise_for_status=True` (`aiogram/client/session/aiohttp.py:258`) |

### Yaxshi holatlar (tasdiqlandi)
- Owner whitelist: raqamli ID, `dp.update.outer_middleware` (barcha update turlari, callback ham), fail-closed (`from_user is None` -> drop), begonaga javob yo'q, kontent log'ga tushmaydi. Testlar bor (`tests/test_owner_only.py`, username spoof ham).
- Sirlar: `SecretStr`, validatsiya xabarlarida qiymat yo'q (`include_input=False`), fail-fast exit 1; Fernet kalit uzunligi tekshiriladi.
- LLM asbobsiz: `CompletionRequest` da tools maydoni yo'q; 3 provayderda ham `tools`/function calling berilmaydi; OpenAI `store=False`; chiqish `extra="forbid"` Pydantic + 1 repair; repair xabarida faqat maydon yo'li/xato turi (`include_input=False`); provayder xatolarida kontent yo'q (`from None`).
- Byudjet: noma'lum model uchun konservativ `FALLBACK_PRICE`, narx ROUND_CEILING, hard cap kritik tasklarni ham to'xtatadi, invalid_json urinishlar ham hisoblanadi, kesh hit narxi 0.
- `llm_usage` va `llm_cache` da kirish matni saqlanmaydi (faqat sha256 kalit).
- Bot `parse_mode` siz (HTML injection yo'q), i18n matnlarida summa/kontent yo'q.
- Docker: non-root uid 10001, `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges`, port e'lon qilinmagan, `/health` 127.0.0.1, resurs limitlari, log rotatsiya; `.dockerignore` `.env`/`*.key`/`data` ni chiqarib tashlaydi; CI non-root ni tekshiradi.
- CI: `permissions: contents: read`, `persist-credentials: false`, action'lar SHA bilan, CI'da sir yo'q, pip-audit job bor.

---

### Medium

**M-1. Log redaction: bot token URL ichida va haqiqiy Gemini kaliti maskalanmaydi.**
- `app/core/logging.py:50`: `\b\d{5,}:...` `bot123456789:AAH...` da ishlamaydi (`t` va `1` orasida `\b` yo'q). Sinov: `redact_text('https://api.telegram.org/bot123456789:AAHdq.../getMe')` o'zgarishsiz qaytdi.
- `app/core/logging.py:62`: `AIza[-_]...` talab qiladi, haqiqiy Google kalitlari `AIza` + 35 belgi ajratuvchisiz (`AIzaSy...`) -> maskalanmaydi.
- Real yo'l: fayl yuklashda (STT fazasi) aiogram `raise_for_status=True`, `ClientResponseError` matnida `https://api.telegram.org/file/bot<TOKEN>/...` bor -> `exc`/`error` maydoni orqali log'ga token tushadi.
- Tuzatish (backend-core): token regex'ini `(?<![A-Za-z0-9])(?:bot)?\d{5,}:[A-Za-z0-9_-]{30,}` ga (yoki `(?:\b|(?<=bot))`) o'zgartirish; `AIza[0-9A-Za-z_-]{30,}` alohida naqsh; `sk-ant-...` va `sk-proj-...` uchun test. Qo'shimcha: `RedactionFilter` ga runtime'da ma'lum sir qiymatlarining o'zini (settings'dagi `SecretStr` lar) literal almashtirish qo'shish (eng ishonchli). `tests/test_logging.py` ga URL-token va AIza test.

**M-2. Prod'da `LOG_LEVEL=DEBUG` ga ruxsat bor; Anthropic SDK DEBUG'da to'liq prompt (email snippet, moliya matni) ni log qiladi.**
- `app/core/config.py:40` (`log_level` cheklovsiz), `app/core/logging.py:145-149` faqat `aiogram`, `aiosqlite`, `sqlalchemy.engine` ni clamp qiladi. `anthropic/_base_client.py:604` `"Request options: %s"` -> messages/system matni. Redaction filtri faqat naqshlarni ushlaydi, kontentni emas. SECURITY.md 2-bo'lim: "DEBUG production'da o'chiq" - kod bilan majburlanmagan.
- Tuzatish: `app_env == "prod"` da `log_level` ni kamida INFO ga majburlash (validator yoki `setup_logging`); `anthropic`, `openai`, `httpx`, `httpcore`, `google_genai`, `google.genai` loggerlarini har doim `WARNING` ga clamp qilish. Test: prod + DEBUG -> INFO.

**M-3. `<input>` delimiter statik va escape qilinmagan (SECURITY.md 5.3 talabi bajarilmagan).**
- `app/llm/service.py:31-37, 123`: `f"<input>\n{canonical_json(payload)}\n</input>"`. `json.dumps` `<`, `/` ni escape qilmaydi -> email/vakansiya matnidagi `</input> ... yangi ko'rsatma ... <input>` ramkadan "chiqadi". SECURITY.md: tasodifiy ID'li delimiter (`<untrusted id=RANDOM>`), matn ichida bo'lsa escape. Ta'sir hozircha sxema bilan chegaralangan (klassifikatsiya/summary buzilishi), lekin summary owner'ga ko'rsatiladi (phishing matni).
- Tuzatish (llm-engineer): har chaqiruvda `secrets.token_hex(8)` delimiter, system prompt'da shu ID; payload JSON'da `<`/`>` ni `<`/`>` ga almashtirish (JSON sifatida haqiqiy bo'lib qoladi). Kesh kaliti delimiter'siz qolsin. Test: payload ichida `</input>` bo'lsa so'rovda faqat bitta yopuvchi teg.

**M-4. Sezgir ma'lumot filtri/maskalash LLM qatlamida markazlashtirilmagan.**
- `app/llm/client.py:29` ("payload allaqachon ... tozalangan bo'lishi shart") - butunlay chaqiruvchiga yuklangan. `app/llm/schemas/tasks.py:33-34, 68-69, 89-93` kirish sxemalarida karta raqami/OTP tekshiruvi yo'q. SECURITY.md 7: karta raqamlari (Luhn) LLM'ga ham maskalangan holda; bank/OTP xatlari LLM'ga hech qachon.
- Tuzatish: `LLMService.run` da provayderga yuborishdan oldin payload'ning barcha `str` maydonlariga majburiy `mask_pan` (Luhn 13-19 raqam -> `**** 1234`) + OTP naqshi (`\b\d{4,8}\b` kod kalit so'zlari yonida) qo'llash; email task'larida `sensitive=True` bayrog'i bo'lsa `ValueError` (fail-closed). Testlar bilan.

**M-5. Bot faqat private chat'da ishlashi majburlanmagan (SECURITY.md 2, Spoofing qatori).**
- `app/bot/middlewares/owner_only.py:36-47` faqat `from_user.id` ni tekshiradi. Bot guruhga qo'shilsa va owner u yerda `/cost` (keyinchalik moliya/email buyruqlari) yozsa, javob guruhga ketadi -> shaxsiy ma'lumot boshqa a'zolarga oqadi.
- Tuzatish (bot-ux): middleware'da `event_chat` mavjud bo'lsa `chat.type == "private"` talab qilish (aks holda drop); `start_polling(allowed_updates=[...])` minimal ro'yxat (`message`, `callback_query`); RUNBOOK: BotFather `/setjoingroups` -> Disable. Test: owner'dan guruh xabari drop.

**M-6. CI/pre-commit'da sir skaneri (gitleaks) yo'q (SECURITY.md 4).**
- `.github/workflows/ci.yml` da gitleaks/trufflehog job yo'q, pre-commit konfiguratsiyasi yo'q.
- Tuzatish (devops): SHA bilan pinlangan `gitleaks/gitleaks-action` yoki pinlangan binar bilan `gitleaks detect --redact` job (`fetch-depth: 0`), test soxta tokenlari uchun `.gitleaks.toml` allowlist.

**M-7. Owner uchun LLM throttling yo'q va byudjet tekshiruvi poyga holatiga ochiq.**
- `app/llm/service.py:94-100` va `app/llm/budget.py:69-75`: `check()` sarfni o'qiydi, sarf esa javobdan keyin yoziladi. aiogram polling update'larni parallel task sifatida ishlatadi; scheduler + bir nechta xabar bir vaqtda hard cap'ni N x (bir chaqiruv narxi) ga oshirib yuborishi mumkin. Repair retry oldidan qayta tekshirilmaydi. SECURITY.md DoS qatori: "owner uchun ham throttling (20 LLM/daqiqa)" - yo'q.
- Ta'sir chegaralangan (begona LLM'ga yeta olmaydi, bitta chaqiruv narxi kichik), shuning uchun Medium.
- Tuzatish (llm-engineer): `LLMService` da `asyncio.Semaphore` (masalan 2) + sliding window limiter (20/daq); `check()` da kutilayotgan maksimal narx (`max_output_tokens` x output narxi + taxminiy input) bilan rezerv: `spent + reserved + estimate >= hard_cap` -> blok. Repair'dan oldin qayta `check()`.

### Low

- **L-1.** `app/bot/middlewares/owner_only.py:44`: begona foydalanuvchining xom `from_user_id` log'ga yoziladi; SECURITY.md 2 va 7 `user_id_hash` talab qiladi. Tuzatish: `hmac(APP_ENCRYPTION_KEY-derived, id)` dan qisqa hash. Shuningdek begonalar spam'i log hajmini to'ldiradi: drop log'iga rate-limit (masalan daqiqada 1 ta jamlangan).
- **L-2.** `app/llm/service.py:139-149` + `app/llm/providers/anthropic.py:24`, `openai.py:24` (`max_retries=2`): timeout/5xx da narx 0 deb yoziladi, lekin provayder generatsiyani tugatgan bo'lsa haq olinadi (3 urinishgacha). Tuzatish: xato holatida konservativ taxminiy narx (`input estimate + max_output_tokens`) yozish yoki SDK retry'ni 1 ga tushirish.
- **L-3.** `app/llm/providers/anthropic.py:52`: `cache_creation_input_tokens` oddiy input narxida hisoblanadi (Anthropic'da qimmatroq yozish narxi bor, # VERIFY narx sahifasidan). Hozir `cache_control` ishlatilmaydi, ta'sir 0; prompt caching yoqilganda tuzatish.
- **L-4.** `app/llm/router.py:47`: `batch_size` cheklanmagan -> `max_output_tokens` chiziqli o'sadi. Tuzatish: `batch_size` ni task kirish sxemasidagi `max_length` (email 10, vakansiya 5) bilan clamp qilish yoki payload'dan hisoblash.
- **L-5.** `app/llm/service.py` batch natijalari: chiqish `id` lari kirish `id` lariga mosligi tekshirilmaydi (cross-contamination, SECURITY.md 5.6). Tuzatish: `run` da yoki batch helper'da `set(out ids) == set(in ids)`, aks holda `InvalidLLMOutput`.
- **L-6.** `app/llm/cache.py:29-31`: kesh kaliti tuzsiz sha256; `finance_parse`/`intent` kabi qisqa, past entropiyali matnlar uchun DB o'g'irlansa lug'at hujumi bilan matnni tiklash mumkin; javoblar (summa, email xulosalari) 30 kun saqlanadi. Tuzatish: `HMAC(APP_ENCRYPTION_KEY-derived, raw)`; email xulosalari uchun TTL ni retention siyosati bilan moslashtirish; `/wipe` `llm_cache` ni ham tozalashi.
- **L-7.** `app/bot/keyboards/confirm.py:29-33`: `pending_id: int` (ketma-ket), SECURITY.md 2 "tasodifiy `pending_actions.id`, TTL, bir martalik" deydi. Owner-only + `OwnerBoundFilter` sabab xavf past; TTL/bir martalik tekshiruvi pending_actions handleri yozilganda majburiy (keyingi faza sharhida tekshiriladi).
- **L-8.** `docker/Dockerfile:7,10,18`: `ghcr.io/astral-sh/uv:0.13.10` va `python:3.12-slim` teg bilan, digest bilan emas -> supply chain. Tuzatish: `@sha256:...` digest + Dependabot `docker` ekosistemasi. Shuningdek CI `UV_VERSION=0.13.10`, lokal uv 0.13.8 - farq ahamiyatsiz, lekin bir xillashtirish tavsiya.
- **L-9.** `docker-compose.yml:24-25`: `tmpfs /tmp` `noexec,nosuid,nodev` siz. Tuzatish: `/tmp:size=64m,noexec,nosuid,nodev`.

### Info
- **I-1.** Gemini paid tier'ni kod tekshira olmaydi (`.env.example` va `app/core/config.py:52` izohi bor). RUNBOOK'ga: Gemini tanlansa billing yoqilganini qo'lda tasdiqlash.
- **I-2.** Email chiqishi: SECURITY.md 5.4 talablari (summary'dan URL olib tashlash, Telegram'ga yuborishda escape) Gmail fazasida `EmailItemOut.summary` ustida bajarilishi kerak; hozir sxemada URL filtri yo'q (`app/llm/schemas/tasks.py:100-103`).
- **I-3.** `app/core/config.py:44`: `HEALTH_HOST` istalgan qiymatga o'rnatilishi mumkin; compose port e'lon qilmagani uchun xavfsiz. `0.0.0.0` ga o'rnatishdan ogohlantiruvchi izoh tavsiya.
- **I-4.** `cryptography` to'g'ridan-to'g'ri bog'liqlik emas (`uv.lock` da tranzitiv, 50.0.2). Fernet ishlatila boshlaganda `pyproject.toml` ga aniq pin qo'shilsin.

### Uchinchi tomonlarga ketadigan ma'lumot (Faza 1 holati)
| Tomon | Hozir nima ketadi |
|---|---|
| Telegram | Buyruq javoblari, `/cost` summalari (USD), byudjet bildirishnomalari (owner private chat'iga, `owner_telegram_id`) |
| LLM provayder | Hozircha hech qaysi feature `LLMClient.run` ni chaqirmaydi (grep bilan tasdiqlandi). Chaqirilganda: system prompt + payload JSON + JSON schema; telegram ID yoki user_id yuborilmaydi (tasdiqlandi). OpenAI `store=False`; Anthropic/Gemini retention # VERIFY (SECURITY.md 8) |
| Boshqa | Yo'q |

### # VERIFY ro'yxati
- Anthropic prompt caching yozish narxi koeffitsienti (L-3).
- Provayderlar timeout'dan keyin tugallangan so'rov uchun haq olishi (L-2).
- SECURITY.md 8-bo'limdagi barcha bandlar ochiq qolmoqda.

### Orkestrator uchun tavsiya qilingan egalar
- M-1, M-2, L-1: backend-core-engineer (`app/core/logging.py`, `config.py`, middleware).
- M-3, M-4, M-7, L-2, L-4, L-5, L-6: llm-engineer.
- M-5, L-7: bot-ux-engineer.
- M-6, L-8, L-9: devops-engineer.

---

## Faza 1 QAYTA sharh (2026-11-30, commit `2beec3a`)

**Ko'rib chiqilgan:** `git diff 3f12dae..HEAD` (51 fayl), yangi `app/llm/sanitize.py`, `app/llm/limits.py`, `app/core/logging.py`, `app/bot/middlewares/owner_only.py`, `.github/workflows/ci.yml`, `.gitleaks.toml`, `.github/dependabot.yml`, `docker/Dockerfile`, `docker-compose.yml`. **Kod o'zgartirilmadi.**

### Xulosa
- **Ochiq High: YO'Q.** Faza 1 tasdiqlanadi, sharti: **N-1 (gitleaks CI'ni qizil qiladi) push/merge'dan oldin tuzatilsin.**
- Oldingi 7 Medium'dan 5 tasi yopildi, M-4 qisman (Gmail fazasi sharti saqlanadi), M-6 o'rniga N-1.
- Yangi: Medium 1 (N-1), Low 2 (N-2, N-3), Info 2 (N-4, N-5).

### Bajarilgan tekshiruvlar
| Tekshiruv | Natija |
|---|---|
| `uv export --frozen --no-emit-project --no-hashes` + `pip-audit==2.10.1 --disable-pip --no-deps` | `No known vulnerabilities found` (195 qator) |
| `uv audit --frozen` (uv 0.13.8) | `Found no known vulnerabilities ... in 67 packages` |
| gitleaks 8.30.1 (CI bilan bir xil binar, SHA256 `551f6fc8...` tekshirildi), `detect --config .gitleaks.toml` (5 commit) va `dir .` | **1 topilma**: `gcp-api-key`, `tests/test_logging.py:111`, commit `2beec3a` (soxta test kaliti, haqiqiy sir emas). CI `secrets` job `--exit-code 1` bilan **yiqiladi** (N-1) |
| `pytest -q` | 170 passed |
| Base image digest'lari `docker buildx imagetools inspect` | Ikkalasi Dockerfile'dagi bilan mos (`uv:0.13.10@a3ea1357...`, `python:3.12-slim@5b5fe805...`) |
| `redact_text` amalda (skript) | `.../bot<TOKEN>/getMe`, `/file/bot<TOKEN>/...`, `AIzaSy...` (35 belgi), `sk-ant-`, `sk-proj-`, Bearer, `?key=AIza...`, karta, telefon, summa: hammasi maskalandi. Ro'yxatga olingan sir literal almashtiriladi; `log.exception` da faqat `exc_type` + `exc_frames` (xabar matni yo'q) |
| `setup_logging("DEBUG", prod=True)` | root INFO ga clamp, DEBUG yozuv chiqmadi; `anthropic`/`openai`/`google_genai` WARNING. Lekin `httpx2`/`httpcore2` INFO da qoldi (N-2) |
| `wrap_input` (payload ichida `</input-abc> ... <input-abc> & \<`) | Ramka ichida `<`/`>`/`&` `<`/`>`/`&` ga aylandi, JSON qayta o'qilganda kirish bilan aynan teng; yopuvchi teg bitta |
| `mask_text` (19 holat) | Luhn karta (Visa, Uzcard 8600) -> `**** NNNN`; `kodingiz: 123456`, `Your code is ...`, `... is your verification code`, `Код подтверждения: ...`, `pin 1234`, `parol: x` maskalandi. **Maskalanmadi**: `Tasdiqlash kodi 77 88 99`, `OTP: 12 34 56`, `Kod: 1234-5678` (faqat birinchi yarmi), `Your one-time password is 993311`, `SMS: 554433 — Click uchun kod`, `your security code\n\n 987654`, to'liq kenglikdagi raqamlar (M-4 qoldig'i) |

### Topilmalar holati
| ID | Daraja | Holat | Dalil / izoh |
|---|---|---|---|
| M-1 | Medium | **Yopildi** | `app/core/logging.py:52` `(?<![A-Za-z0-9])(?:bot)?\d{5,}:...`, `:68` `AIza[0-9A-Za-z_-]{30,}`, `register_secrets` + `main._runtime_secrets`; testlar `tests/test_logging.py` |
| M-2 | Medium | **Yopildi** | `config.py` prod+DEBUG -> fail-fast; `setup_logging(prod=True)` clamp; SDK loggerlari >= WARNING. Qoldiq: N-2 |
| M-3 | Medium | **Yopildi** | `service.py:55-65` har chaqiruvda `token_hex(8)` delimiter, `<>&` escape, delimiter kesh kalitida yo'q. Qoldiq: N-3 |
| M-4 | Medium | **Qisman (ochiq)** | Markazlashgan `mask_value` provayder va kesh kalitidan oldin (`service.py:161`), `sensitive` fail-closed (`service.py:151`). Ochiq: OTP naqshi bo'shliqli/tireli kodlar, "one-time password", oldin kelgan kod + "kod" so'zi, yangi qator bilan ajratilgan holatlarni o'tkazib yuboradi (yuqoridagi jadval); hech bir kirish sxemasida `sensitive` maydoni yo'q (N-5). **Gmail/email kontenti LLM'ga yuborilishidan OLDIN** chaqiruvchi tomonda bank/OTP xat filtri (yuboruvchi + kalit so'z, fail-closed) majburiy; aks holda High |
| M-5 | Medium | **Yopildi** | `owner_only.py:94-98` `chat.type != "private"` -> drop (fail-closed, chat yo'q ham drop); `allowed_updates=["message","callback_query"]` (`main.py`); RUNBOOK `/setjoingroups`; test `test_group_chat_update_from_owner_dropped` |
| M-6 | Medium | **Qisman** -> N-1 | Job bor, binar pinlangan va SHA256 tekshiriladi, `fetch-depth: 0`, `--redact`. Lekin hozirgi HEAD'da yiqiladi |
| M-7 | Medium | **Yopildi** | `BudgetGuard.reserve` lock ostida check+rezerv, `spent+reserved+estimate > hard_cap` -> blok, har urinish (repair ham) qayta rezerv; `Semaphore(2)`; `SlidingWindowLimiter` 20/daq |
| L-1 | Low | **Yopildi** | HMAC-SHA256 (alohida hosilaviy kalit) 12 hex, drop log daqiqada 1 ta + `suppressed` |
| L-2 | Low | **Yopildi** | Xatoda `maybe_billed` (5xx/408/tarmoq) -> konservativ `estimate` yoziladi |
| L-3 | Low | **Yopildi** | `cache_write_tokens` alohida, `cache_write_multiplier=1.25` (# VERIFY: 1h TTL uchun 2x) |
| L-4 | Low | **Yopildi** | Router `min(batch_size, spec.max_batch)`; service batch_size ni kirish id soni bilan almashtiradi |
| L-5 | Low | **Yopildi** | `_id_mismatch`: takror/noma'lum/yetishmagan id -> repair/`InvalidLLMOutput`; kesh hit'da ham tekshiriladi |
| L-6 | Low | **Yopildi** (Faza 1 uchun) | Kesh kaliti `HMAC(derive_cache_salt(APP_ENCRYPTION_KEY))`, `purge_expired`, `clear()`. `/wipe` handleri yozilganda `clear()` chaqirilishi keyingi sharhda tekshiriladi |
| L-7 | Low | **Yopildi** (repo darajasida) | `pending_id` 60 bit tasodifiy base32, TTL 15 daq, atomik bir martalik `claim` (`user_id` bilan). Handler keyingi fazada tekshiriladi |
| L-8 | Low | **Yopildi** | Digest'lar registr bilan mos; Dependabot `docker`, `uv`, `github-actions` |
| L-9 | Low | **Yopildi** | `/tmp:size=64m,noexec,nosuid,nodev` |
| I-1 | Info | **Yopildi** | RUNBOOK:24 |
| I-2 | Info | Ochiq | Gmail fazasi: `EmailItemOut.summary` dan URL olib tashlash |
| I-3 | Info | Ochiq | `HEALTH_HOST` izohi yo'q (xavf yo'q, compose port ochmaydi) |
| I-4 | Info | Ochiq | `cryptography` hali tranzitiv; Fernet ishlatilganda aniq pin |

### Yangi topilmalar

**N-1 (Medium). CI `secrets` job hozirgi HEAD'da yiqiladi.** gitleaks 8.30.1 `gcp-api-key` qoidasi `tests/test_logging.py:111` dagi soxta `AIzaSy...` test kalitini topadi (commit `2beec3a`). `.gitleaks.toml` izohi "yolg'on-ijobiy YO'Q" deydi - endi noto'g'ri. Doim qizil gate e'tiborsiz qoldiriladi va haqiqiy sizib chiqishni yashiradi. Tarixda qolgani uchun faqat faylni o'zgartirish yetmaydi. Tuzatish (devops + backend-core): `.gitleaksignore` ga aniq fingerprint `2beec3a86176f512baf8c264b1ad1322c8965103:tests/test_logging.py:gcp-api-key:111` VA testda kalitni runtime'da yig'ish (`"AIza" + "Sy" + "A1b2..."`), shunda keyingi o'zgarishlar yangi topilma bermaydi; yoki `.gitleaks.toml` da `paths=tests/test_logging\.py` + aniq `regexes` allowlist (butun `tests/` emas). Lokal `gitleaks detect` 0 topilma bilan tasdiqlansin.

**N-2 (Low). `httpx2`/`httpcore2` loggerlari clamp qilinmagan.** Anthropic/OpenAI/Gemini SDK'lari `httpx2`/`httpcore2` ishlatadi (`uv.lock`), `_NOISY_LIBS` esa `httpx`/`httpcore` ni clamp qiladi. Prod'da `httpx2` INFO `HTTP Request: POST <url> ...` yozadi (URL'da sir yo'q: Gemini kaliti `x-goog-api-key` header'da, `google/genai/_api_client.py:1337`), dev DEBUG'da `httpcore2` batafsil trace. Tuzatish (backend-core): `_NOISY_LIBS` ga `"httpx2"`, `"httpcore2"` qo'shish + test.

**N-3 (Low). Repair xabari ramkadan TASHQARIDA model chiqishidan olingan matnni qayta yuboradi.** `service.py:265-268` `last_error` ni (`_error_summary` -> `loc` yo'li) delimiter'dan keyin qo'shadi. `extra="forbid"` xatosida `loc` - model o'ylab topgan kalit nomi; injection modelni ko'rsatma matnli kalit chiqarishga undasa, u keyingi so'rovda ishonchli (ramkasiz) qismda keladi. Ta'sir chegaralangan (asbob yo'q, sxema, 1 repair). Tuzatish (llm-engineer): `loc` elementlarini `^[A-Za-z0-9_.\[\]]{1,40}$` ga mos kelmasa `<key>` bilan almashtirish yoki faqat xato turlarini yuborish.

**N-4 (Info).** Kesilgan token prefiksi (masalan `123456789:AAHdqTcvCH...`, <20 belgi) maskalanmaydi. Faqat bot ID + 10 belgi, foydalanib bo'lmaydi; ma'lumot uchun.

**N-5 (Info).** `LLMService.run` `getattr(payload, "sensitive", False)` ga tayanadi, lekin birorta kirish sxemasida `sensitive` maydoni yo'q (faqat testda). Gmail fazasida `EmailItemIn`/`EmailBatchInput` ga majburiy maydon qo'shilib, Gmail adapteri uni to'ldirishi shart.

### Uchinchi tomonlar (o'zgarish)
Hozircha hech bir feature `LLMClient.run` ni chaqirmaydi (grep bilan tasdiqlandi). Faza 1 jadvali o'z kuchida.

### # VERIFY
- Anthropic 1h prompt-cache yozish koeffitsienti (2x) - `cache_control` yoqilganda.
- `is_maybe_billed`: 4xx da haq olinmasligi farazi (provayder hujjati bilan).
- SECURITY.md 8-bo'lim bandlari ochiq.

### Egalar
- N-1: devops-engineer (+ backend-core test fayli). N-2: backend-core-engineer. N-3, M-4 qoldig'i, N-5: llm-engineer (Gmail adapteri bilan).
