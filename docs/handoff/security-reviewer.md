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

---

## Faza 2 xavfsizlik sharhi (2026-11-30, `d1e99e8..HEAD` = `7ab5373`, `044ac36`)

**Ko'rib chiqilgan:** 122 fayl: `/wipe` oqimi (`app/bot/services/wipe_flow.py`, `app/core/wipe.py`, modul `wipe.py` lari), confirm/pending (`app/bot/handlers/confirm.py`, `app/bot/services/{confirmations,pending,reminder_flow}.py`, `app/core/repositories.py`), reminder parser + LLM (`app/modules/reminders/parser.py`, `app/llm/{sanitize,service,tasks}.py`, `reminder_parse.v2.md`), notes FTS5 (`app/modules/notes/*`, migratsiya `0003`), Open-Meteo (`app/modules/reports/{weather,http,settings}.py`), scheduler/alert/heartbeat, backup (`docker/backup/*`, `scripts/test_backup_restore.sh`, `docker-compose.yml`, RUNBOOK 7), CI. **Kod o'zgartirilmadi.**

### Xulosa
- **Ochiq High: YO'Q.** Faza 2 **shartli tasdiqlanadi**: P2-M1 va P2-M2 keyingi relizdan (prod'da `/wipe` ishlatilishidan) OLDIN yopilsin yoki egasi ongli ravishda qabul qilsin (variantlar quyida).
- Medium: 2, Low: 6, Info: 5. Faza 1 qoldiqlari: N-1, N-2, N-3, L-6 (wipe), L-7 (handler) yopildi; M-4 qoldig'i, I-2, I-3, I-4, N-5 Gmail fazasigacha ochiq.

### Haqiqatan bajarilgan tekshiruvlar
| Tekshiruv | Natija |
|---|---|
| `uv export --frozen --no-emit-project --no-hashes` + `pip-audit==2.10.1 --disable-pip --no-deps` | `No known vulnerabilities found` (195 qator) |
| `uv audit --frozen` (uv 0.13.8) | `Found no known vulnerabilities ... in 67 packages` |
| gitleaks 8.30.1 (SHA256 `551f6fc8...` tekshirildi) `detect --config .gitleaks.toml --redact` (8 commit) va `dir .` | **no leaks found** (N-1 yopildi) |
| Git tarixida age kalitlari (`AGE-SECRET-KEY-1...`, `age1...`), kuzatilayotgan `*.age`/kalit fayllari | Yo'q. `.gitignore`: `*.age`, `age-key*.txt`, `key.txt`, `keys.txt`, `backups/` |
| `pytest -q` | 425 passed |
| `sh scripts/test_backup_restore.sh` (lokal age) | `PASS: backup -> age -> restore` (18 jadval, head 0003; noto'g'ri kalit va maxfiy kalit-recipient rad etildi) |
| age v1.3.2 tegi `git ls-remote` | Mavjud (`b74dce4c`); Dockerfile `ADD --checksum=sha256` bilan pinlangan |
| SQLite qoldiq ma'lumot sinovi (stdlib sqlite3, `python:3.12-slim` image'da ham) | `PRAGMA secure_delete` = 1 (Debian kompilyatsiyasi): oddiy jadvaldan o'chirilgan qatorlar faylda va `Connection.backup` nusxasida QOLMAYDI. **Lekin** FTS5 (`content='notes'`, 0003 triggerlari bilan aynan model): 20 qayd o'chirilgandan keyin `MATCH` 0 qaytaradi, ammo token matni DB faylida 6 marta qoladi; `INSERT INTO notes_fts(notes_fts) VALUES('optimize')` (yoki `'rebuild'`) dan keyin 0 (P2-M1) |
| Log chaqiruvlari (`grep log.* extra=` barcha yangi modullarda) | Faqat id/son/tur/kod; eslatma/qayd matni, summa, koordinata log'ga tushmaydi |
| Alert/heartbeat matnlari (`notify_owner` 5 chaqiruv joyi) | Faqat `type(exc).__name__`, job kind, AppError kodi, urinish soni, vaqt. Mazmun yo'q |
| FTS5 so'rovi | `split_query` faqat `\w` qoldiradi, har so'z qo'shtirnoqda, `"` ikkilanadi, `MATCH :q` bind; teglar `:t{i}` bind, `MAX_TAGS=10`; SQL'da faqat o'zgarmas matn. **SQL/FTS in'ektsiya yo'q** |

### Yaxshi holatlar (tasdiqlandi)
- **Confirm/pending:** `claim` bitta `UPDATE ... WHERE id AND user_id AND consumed_at IS NULL AND expires_at > now RETURNING` (atomik, bir martalik, TTL, user-scoped). Ikki marta bosish/replay -> `confirm.stale`. `OwnerBoundFilter` (callback `owner_id` == `user_ctx.user_id`) OwnerOnlyMiddleware ustidan ikkinchi qatlam; callback'da payload yo'q, faqat 60-bit tasodifiy id.
- **/wipe:** 2 bosqich (tugma -> yangi 60-bit kod, 5 daq TTL, `WIPE <kod>` fullmatch). Kod va intent turli `kind`; intent id'ni `WIPE` matni bilan, kodni callback bilan ishlatib bo'lmaydi (kind tekshiruvi). Modullar wipe vaqtida registry bilan qayta tekshiriladi. Ikki parallel `WIPE kod` -> faqat bittasi claim qiladi. Begona foydalanuvchi middleware'da drop. `audit_log` faqat modul nomlari. `llm_usage` ataylab saqlanadi (byudjet chetlab o'tilmasin, mazmun yo'q) - asoslangan.
- **LLM:** reminder parser avval qoidalar (>=0.8 bo'lsa LLM yo'q), LLM bir marta, asbobsiz, `extra=forbid` sxema (`text<=300`, `tz` IANA tekshiruvi, enum'lar, izchillik validatori); kirish 1000 belgiga kesiladi; markaziy `mask_value` (kengaytirilgan OTP/karta/Unicode raqam) va tasodifiy delimiter (Faza 1 M-3) amal qiladi; N-3 `_safe_loc` bilan yopildi. Erkin matn `looks_like_reminder` filtridan o'tmasa LLM'ga bormaydi. Notes LLM'ga umuman ketmaydi (grep bilan tasdiqlandi).
- **Telegram chiqishi:** `parse_mode` hech qayerda yo'q (`Bot(token=...)` default'siz) -> foydalanuvchi/LLM matni HTML sifatida talqin qilinmaydi.
- **Open-Meteo:** faqat `latitude/longitude` (2 xona, default Toshkent markazi 41.31/69.28), `daily` maydonlar, `timezone`, `forecast_days`, umumiy `User-Agent: yordamchim-bot/1.0`. Koordinata o'rnatuvchi buyruq yo'q (faqat default). Javob 256 KB bilan cheklangan, xato matnida URL/javob yo'q, 1 soat kesh.
- **Backup:** serverda faqat public kalit (`AGE-SECRET-KEY-*` rad etiladi, testda tekshirilgan); backup konteyneriga `.env` berilmaydi (faqat `BACKUP_*`), non-root 10001, `read_only`, `cap_drop: ALL`, `no-new-privileges`, tmpfs `noexec,nosuid,nodev`, `memswap_limit=mem_limit` (ochiq snapshot swap'ga tushmaydi); ochiq snapshot `mktemp -d` (0700) ichida 0600, `trap` bilan o'chiriladi; `.part` -> `mv` atomik; `restore.sh` `umask 077`, jonli DB'ga tegmaydi, `OUT` ustiga yozmaydi, `mode=ro` bilan tekshiradi; age binari SHA256 bilan pinlangan, base image digest bilan.

---

### Medium

**P2-M1. `/wipe notes` (va `/delnote`) dan keyin qayd matni FTS5 indeksida (DB faylida va keyingi backup'larda) qoladi.**
- `migrations/versions/20261130_0003_notes.py:26-30` (`notes_fts_ad` trigger `'delete'` buyrug'i), `app/modules/notes/service.py:112-117` (`delete_all`), `app/modules/notes/repository.py:119-121`. FTS5 external-content'da `'delete'` faqat o'chirish belgisini yozadi; eski segmentlardagi tokenlar (normallashtirilgan `search_text`, ya'ni deyarli butun qayd matni) segment birlashtirilguncha `notes_fts_data` da qoladi. Sinovda 20 ta o'chirilgan qaydning tokenlari faylda topildi; `Connection.backup` ularni har kungi shifrlangan backup'ga ham ko'chiradi.
- Nega Medium: foydalanuvchiga "QAYTARIB BO'LMAS tarzda o'chiriladi" (`app/bot/i18n.py:134-136`) deyiladi, SECURITY.md 2 (I qatori) `/wipe` ni DB o'g'irlanishiga qarshi himoya sifatida sanaydi. DB fayli o'g'irlansa "o'chirilgan" qaydlar matni tiklanadi.
- Tuzatish (backend-core/notes egasi): `delete_all` dan keyin shu tranzaksiyada `INSERT INTO notes_fts(notes_fts) VALUES('optimize')` (sinovda qoldiqni 0 ga tushirdi; `secure_delete=1` sharti bilan). `secure_delete` ni kompilyatsiyaga tayanmasdan `app/core/db.py:sqlite_pragmas` da `PRAGMA secure_delete=ON` bilan majburlash. Wipe oxirida `PRAGMA wal_checkpoint(TRUNCATE)` (eski WAL freymlari). `/delnote` uchun: maintenance job'da kunlik `optimize` (arzon, bitta foydalanuvchi). Test: qayd qo'shish -> wipe -> DB fayli baytlarida noyob token yo'q.

**P2-M2. `/wipe` oldidan backup olinmaydi (ARCHITECTURE:200 va SECURITY.md:84 talabi bajarilmagan).**
- `app/main.py:173` `WipeFlow(...)` `backup=` siz; `app/bot/services/wipe_flow.py:92-97` hook `None` bo'lsa jimgina o'tkazib yuboriladi. bot-ux handoff (5-band) buni ochiq deb qayd etgan. Natija: tasdiqlangan `/wipe all` oxirgi tungi backup'dan keyingi (24 soatgacha) ma'lumotni tiklab bo'lmas holda yo'qotadi; foydalanuvchi matni backup haqida hech narsa demaydi.
- Variantlar (egasi/orkestrator qarori; qaytarib bo'lmas amal bo'lgani uchun men tanlamayman):
  (a) bot konteyneriga `/backups` ni ulamasdan, umumiy volume'da "trigger" fayl + backup konteyneri uni kuzatadi, bot `last_ok` yangilanishini (masalan 120 s) kutadi, aks holda `wipe.backup_failed` (fail-closed). Bot'ga age/kalit kerak emas.
  (b) bot ichida `sqlite3.backup` + `age` (public kalit) bilan shifrlangan nusxa - bot'ga `BACKUP_AGE_RECIPIENT` va `/backups` yozish huquqi qo'shiladi (hujum yuzasi oshadi).
  (c) minimal: hook backup'ning yangiligini tekshiradi (`/backups/daily` ichidagi eng yangi fayl < 26 soat, read-only mount), eskirgan bo'lsa rad etadi; plus `wipe.warn` matniga "oxirgi backup: <vaqt>" qo'shiladi. Arzon, lekin oxirgi 24 soat baribir yo'qoladi.
  Qaysi biri bo'lmasin: SECURITY.md 7 va ARCHITECTURE shunga moslansin. Egalar: devops (backup tomoni) + bot-ux (hook).

### Low

- **P2-L1. Modul bo'yicha wipe boshqa jadvallarda nusxalarni qoldiradi.** `/wipe reminders`: eslatma matni `llm_cache.response` da (`ReminderOutput.text`, 30 kun TTL) va `pending_actions.payload` da (`app/bot/services/reminder_flow.py:66-71`, `kind=reminder.create`, maintenance purge'gacha) qoladi. `app/modules/reminders/wipe.py:18-24` faqat `reminders`/`reminder_fires` ni o'chiradi. Tuzatish (scheduler-reminders + backend-core): reminders wipe'i `llm_cache` dan `task='reminder_parse'` yozuvlarini va `pending_actions` dan `kind LIKE 'reminder.%'` ni ham o'chirsin (`llm_cache.task` ustuni bor); test bilan.
- **P2-L2. `audit_log` faqat muvaffaqiyatli yo'lda yoziladi va natijani aks ettirmaydi.** `app/bot/services/wipe_flow.py:92-105`: backup xatosi, `ValidationFailed`, qisman muvaffaqiyatsiz modullar alohida yozilmaydi; `entity` so'ralgan modullar (bajarilganlar emas). Tuzatish (bot-ux): `action="wipe"` + `entity` = `ok:<modullar>;fail:<modullar>` yoki alohida `wipe.failed`/`wipe.backup_failed` yozuvlari (faqat nomlar, son).
- **P2-L3. Backup muvaffaqiyatsizligi haqida owner'ga alert yo'q.** `docker/backup/loop.sh:8` faqat konteyner logiga yozadi; healthcheck `unhealthy` ni hech kim kuzatmaydi (RUNBOOK 7.2 buni ochiq xavf deb tan oladi). Masalan tmpfs 128m dan katta DB (`docker-compose.yml:63`) backup'ni jimgina to'xtatadi. Tuzatish (devops): bot scheduler'ida kunlik tekshiruv - `/backups/daily` (read-only mount) eng yangi fayl yoshi > 26 soat -> `alerts.notify_owner("backup.stale", ...)` (mazmunsiz); tmpfs hajmini DB hajmiga bog'lash yoki snapshot'ni `/backups/.tmp` (0700) ga yozib darhol shifrlash.
- **P2-L4. Backup konteyneriga tarmoq kerak emas, lekin default network'da.** `docker-compose.yml:38-71`. Tuzatish (devops): `network_mode: none` (age/sqlite tarmoqsiz ishlaydi). Shuningdek `bot-data` rw ulanishi (WAL `-shm` uchun) hujjatlangan; qabul qilinadi.
- **P2-L5. Restore'dan keyin ochiq (shifrlanmagan) DB nusxalari qoladi.** RUNBOOK 7.4 `/tmp/restored.db` ga yozadi va faqat `id.txt` ni `shred` qilishni aytadi; 7.5 esa `$PWD/restored.db` ni ishlatadi (yo'llar mos emas) va `app.db.before-restore` ham ochiq qoladi. Tuzatish (devops, RUNBOOK): yagona yo'l (`umask 077` papka), tugagach `shred -u restored.db`, `before-restore` ni ham muddat bilan o'chirish; maxfiy kalitni serverga emas, iloji bo'lsa restore'ni owner kompyuterida qilish.
- **P2-L6. `/wipe` va backup retention: o'chirilgan ma'lumot shifrlangan backup'larda 8 haftagacha yashaydi.** 14 kunlik + 8 haftalik retention (`docker/backup/backup.sh:10-11`); `wipe.warn` matni buni aytmaydi. Bu xususiyat (tiklash imkoni), lekin foydalanuvchiga ochiq aytilishi kerak. Tuzatish (bot-ux + docs): `wipe.warn`/`wipe.done` ga "zaxira nusxalarda N haftagacha qoladi" jumlasi; SECURITY.md 7 ga yozish.

### Info
- **P2-I1.** `app/bot/services/wipe_flow.py:89-91`: `claim` kind tekshiruvidan OLDIN; `WIPE <boshqa_pending_id>` (masalan eslatma tasdig'i) o'sha amalni iste'mol qiladi. Faqat owner, faqat o'z amali; zarar yo'q. Xohlansa `claim(..., kind=CODE_KIND)` WHERE shartiga.
- **P2-I2.** `ReminderCb` (`app/bot/keyboards/reminders.py:23-26`) da `owner_id` yo'q va Delete tugmasi tasdiqsiz. OwnerOnlyMiddleware + servisda `user_id` scoping bor -> xavf yo'q; SECURITY.md 5.5 ("o'chirish faqat owner tugmasi") bajarilgan.
- **P2-I3.** Forward qilingan uchinchi shaxs xabarlari (raqamli) erkin matn sifatida reminder parser'ga va zarur bo'lsa LLM'ga ketadi. `mask_value` + delimiter + sxema bilan cheklangan; LLM `text` maydoni 300 belgi, plain text, owner tasdiqlaydi. Qabul qilinadi.
- **P2-I4.** CI'da `apt-get install age` versiyasi pinlanmagan (faqat test bosqichi; prod image SHA bilan pinlangan). Ahamiyatsiz.
- **P2-I5.** `.dockerignore` da `*.age`, `age-key*.txt`, `key.txt` yo'q (`backups` bor). Image'larga faqat aniq papkalar `COPY` qilingani uchin hech narsa tushmaydi, lekin build context'ga yuboriladi. Tuzatish (devops, ixtiyoriy): `.gitignore` dagi naqshlarni `.dockerignore` ga ham qo'shish.

### docs/SECURITY.md muvofiqligi (ma'lumot oqimi jadvali)
Hujjat hali "Holat: Faza 0"; Faza 2 da yangilanmagan. Farqlar:
| Qator | Hujjatda | Haqiqat | Kerakli o'zgarish |
|---|---|---|---|
| Open-Meteo | "Toshkent koordinatalari (shahar darajasida)" | Mos: lat/lon 2 xona (default shahar markazi) + `timezone=Asia/Tashkent` + umumiy UA + server IP | `timezone` va UA ni qo'shish; kelajakda koordinata sozlamasi qo'shilsa 1-2 xonaga yaxlitlash sharti |
| Telegram | "haftalik shifrlangan backup fayli" | Amalga oshirilmagan (RUNBOOK 7.3: "hali qilinmagan") | "reja" deb belgilash |
| Tashqi backup saqlash | Yo'q | RUNBOOK 7.3: rsync (pull) / rclone (B2/S3/Drive) variantlari; tanlanmagan | Tanlanganda yangi qator: faqat `*.db.age` (shifrlangan) ketadi |
| LLM provayder | "moliya/eslatma matni" | Hozir faqat eslatma matni (qoidaviy parser ishonchi < 0.8 bo'lsa, maskalangan, <=1000 belgi) + `now_local`, `weekday`, `tz`. Qaydlar LLM'ga KETMAYDI | Aniqlashtirish |
| 7-bo'lim `/wipe` | "oldin shifrlangan backup" | Yo'q (P2-M2) | P2-M2 qaroriga ko'ra |
| 1-bo'lim aktivlar | age kaliti "env / parol menejeri" | Serverda faqat public kalit (env), maxfiy kalit parol menejerida (RUNBOOK 7.1) | Mos |
Egasi: security-reviewer (orkestrator ruxsati bilan keyingi qadamda yangilayman) yoki solution-architect.

### Uchinchi tomonlar (Faza 2 holati)
| Tomon | Nima ketadi |
|---|---|
| Telegram | Eslatma xabarlari (matn), hisobotlar (ob-havo, eslatmalar), qayd ro'yxatlari/qidiruv natijalari (200 belgi preview), `/wipe` kodi, alert/restart xabarlari (mazmunsiz) |
| LLM provayder | Faqat `reminder_parse`: maskalangan eslatma matni (<=1000) + vaqt konteksti; user/telegram ID yo'q |
| Open-Meteo | Yuqoridagi jadval |
| GitHub (build vaqtida) | age reliz arxivi yuklab olinadi (SHA256 tekshiriladi); runtime'da hech narsa |

### # VERIFY
- `PRAGMA secure_delete` default'i `python:3.12-slim` (Debian) sqlite kompilyatsiyasiga bog'liq (bugun 1); digest yangilanganda o'zgarishi mumkin -> P2-M1 dagi aniq PRAGMA tavsiyasi shu sababli.
- FTS5 `automerge` default parametrlari qoldiq tokenlar qancha vaqt yashashini belgilaydi (sqlite.org/fts5.html) - aniq muddat o'lchanmagan.
- Open-Meteo bepul API shartlari (nomtijoriy, CC BY 4.0) - `weather.py` docstring'idagi 2026-11-30 tekshiruviga tayanildi.
- Faza 1 # VERIFY bandlari o'z kuchida.

### Egalar
- P2-M1: backend-core-engineer (db pragmalar) + notes egasi. P2-M2: devops-engineer + bot-ux-engineer (egasi variantni tanlaydi).
- P2-L1: scheduler-reminders-engineer + backend-core. P2-L2, P2-L6, P2-I1: bot-ux-engineer. P2-L3, P2-L4, P2-L5, P2-I4, P2-I5: devops-engineer.
- SECURITY.md yangilash: security-reviewer / solution-architect.

---

## Faza 3-4 xavfsizlik sharhi (2026-11-30, `976ed0a..HEAD` = `a5565ac`: finance + Gmail)

**Ko'rib chiqilgan:** `app/modules/gmail/*` (to'liq), `app/modules/finance/{parser,rules,export,charts,wipe,service,jobs}.py`, `app/llm/schemas/tasks.py`, `email_classify_summarize.v2.md`, `app/wiring.py`, `app/main.py`, migratsiyalar 0004/0005, `.env.example`, `.gitignore`, `.dockerignore`, `docker-compose.yml`, `docs/GMAIL_SETUP.md`, `docs/SECURITY.md`. **Kod o'zgartirilmadi.** Working tree'dagi commit qilinmagan bot-ux fayllari (`app/bot/handlers/gmail.py`, `gmail_flow.py`, finance handlerlari) bu sharh doirasiga KIRMAYDI (faqat ko'z yugurtirildi, quyida Info).

### Xulosa
- **Ochiq High: BOR (1 ta, P34-H1).** Faza 3-4 **TASDIQLANMAYDI**: finance qismi o'zi bo'yicha muammosiz (faqat Info), lekin Gmail'ni prod'da `GMAIL_ENABLED=true` + `GMAIL_LLM_ENABLED=true` bilan yoqish P34-H1 yopilmaguncha taqiqlanadi. Vaqtinchalik yechim: `GMAIL_LLM_ENABLED=false` (qoidaviy tasnif; mazmun LLM'ga ketmaydi) yoki Gmail o'chiq.
- High 1, Medium 3, Low 9, Info 8.
- Oldingi qoldiqlar: **N-5 yopildi** (`EmailItemIn/EmailBatchInput.sensitive` majburiy, `True` -> ValidationError/ValueError), **I-4 yopildi** (`cryptography==50.0.2` aniq pin), **I-2 qisman** (sxemali URL olib tashlanadi, yalang'och domen/`t.me`/`@user` qoladi -> P34-M2), **M-4 qoldig'i** Gmail filtri bilan qisman yopildi, qolgani P34-H1 ga o'tdi.

### Haqiqatan bajarilgan tekshiruvlar
| Tekshiruv | Natija |
|---|---|
| `uv export --frozen --no-emit-project --no-hashes` (221 qator) + `pip-audit==2.10.1 --disable-pip --no-deps` | `No known vulnerabilities found` (matplotlib 3.11.2, pillow 13.0.0, numpy 2.5.5, fonttools 4.69.1, contourpy 1.4.0, kiwisolver 1.5.1, pyparsing 3.3.3, cryptography 50.0.2 ham) |
| `uv audit --frozen` (uv 0.13.8) | `Found no known vulnerabilities ... in 76 packages` |
| gitleaks 8.30.1 (arxiv SHA256 `551f6fc8...` CI'dagi bilan mos) `detect --config .gitleaks.toml --redact` (11 commit) va `dir .` | **no leaks found** (ikkalasi) |
| `.gitignore`: `secrets/` | `git check-ignore secrets/google_client.json` -> `.gitignore:44`. `.env.example` da faqat bo'sh/izohli `GMAIL_*` |
| `pytest -q` (butun repo, working tree) | 699 passed, **3 failed** (`tests/test_bot_handlers.py`: commit qilinmagan bot-ux o'zgarishlari; HEAD kodiga aloqasi yo'q) |
| Sezgir filtr yolg'on-manfiy sinovi (59 holat, uz/ru/en, homoglif, ko'rinmas belgi, to'liq kenglik/arab raqamlari, forward, display-name, exempt jo'natuvchi) + 13 ta real o'zbek bank xabari shakli | **18/59 FN** + realistik bank xabarlarining 9/13 i FN (P34-H1). Ushlanadi: to'liq kenglik/arab raqamlari, ZWJ, `kod`+raqam, `Tasdiqlash kodi 48 29 13`, `Код ...`, Google security/2SV, Telegram login code, exempt (hh.uz) jo'natuvchidagi OTP |
| Isbot-test (pytest, scratchpad, loyiha fake'lari bilan, haqiqiy SQLite fayl): 6 ta sezgir xat (bank jo'natuvchi, parol tiklash, `Kod:`, bo'shliqli kod, `one‑time password` (U+2011), hh.uz + `Код для входа`) noyob markerlar bilan, LLM "hammasi important" javob beradi | Markerlar **hech birida yo'q**: LLM so'rovlari (system+user), `llm_cache` jadvali, BARCHA loggerlar (DEBUG, aiosqlite SQL parametrlari ham), `EmailEvent` hodisalari, Telegram bildirishnomalari, alertlar, 08:00 digest bo'limi, DB fayli + `-wal` + `-shm` baytlari. Oddiy xat LLM'ga ketgani va bildirishnoma kelgani tasdiqlandi (test haqiqatan ishlagan) |
| Token baytlari: `begin_connect` -> `finish_connect` (FakeTransport, refresh `1//REFRESH-SECRET`, access `ya29.ACCESS`) | DB/WAL/SHM baytlarida `REFRESH-SECRET`, `ya29.ACCESS`, `1//` **yo'q** (Fernet). `code_verifier` token so'roviga ketadi |
| State/CSRF | Noto'g'ri `state` -> `OAuthFlowError` (pending saqlanadi); muvaffaqiyatdan keyin xuddi shu manzil qayta -> `OAuthFlowError` (replay yo'q); `compare_digest`; TTL 10 daq; per-user |
| Ortiqcha scope (`gmail.readonly` + `https://mail.google.com/`) | `ScopeNotAllowed` + `POST /revoke {"token": <refresh>}` (refresh token bekor qilinadi = butun grant). Kamaytirilgan scope (granular consent) ham rad etiladi |
| `redact_text` Google tokenlari | `ya29.`, `1//...`, `GOCSPX-...`, `Bearer` maskalanadi; `?code=4/0A...&state=` **maskalanmaydi** (P34-L6) |
| `clean_summary` (I-2) | `https://`, `HTTPS://`, `www.`, email, `Kod 998877` tozalanadi; `evil.com/login`, `t.me/evilbot`, `@evilbot`, `xn--...com`, to'liq kenglikdagi `ｈｔｔｐｓ://` **qoladi** (P34-M2) |
| Bo'sh env (`GMAIL_SENSITIVE_SENDERS=`) | Standart bank domenlari ro'yxati `''` bilan almashtiriladi; `noreply@kapitalbank.uz` "Hisobga 100 000 UZS tushdi" -> sezgir EMAS (P34-M1) |
| Google OAuth hujjatlari qayta tekshirildi (support.google.com/cloud/answer/15549945, developers.google.com/identity/protocols/oauth2, 2026-11-30) | **Personal** user type mavjud: "faqat ilovani YARATGAN bitta Google akkaunti", verifikatsiya va user cap yo'q, faqat setup'da tanlanadi, keyin o'zgartirib bo'lmaydi. 7 kunlik muddat faqat **External + Testing** ga tegishli. 100 refresh token/akkaunt/client, eng eskisi jimgina bekor; Gmail scope'li token parol o'zgarganda bekor; 6 oy ishlatilmasa bekor. `GMAIL_SETUP.md` bilan mos (bitta nuans P34-L9) |
| Finance: CSV formula-injection (`csv_safe`), LLM yo'li maskalash, log chaqiruvlari, diagramma, wipe | Hammasi joyida (quyida); log `extra` larida summa/izoh/nom yo'q (grep) |

### Yaxshi holatlar (tasdiqlandi)
- **OAuth:** PKCE S256 (86 belgili verifier), 192-bit `state`, `compare_digest`, bir martalik pending, faqat `gmail.readonly` ham so'rovda (`build_auth_url` -> `validate_scopes`), ham javobda (aniq tenglik), ortiqcha scope -> revoke; `include_granted_scopes` yo'q; `TokenSet` repr'ida token yo'q; xato xabarlarida faqat Google `error` kodi (`_err` alnum, <40). CLI faqat `127.0.0.1` ga bog'lanadi, ekranga faqat havola va holat chiqaradi.
- **Token saqlash:** `Fernet(JSON{refresh,access})` (`gmail_accounts.token_encrypted`), MultiFernet interfeysi, `rotate()`; `disconnect` Google'da revoke + lokal o'chirish (revoke xatosi o'chirishni to'xtatmaydi). Backup'da token faqat Fernet shifrida (+ age), ochish uchun `.env` dagi `APP_ENCRYPTION_KEY` ham kerak.
- **Sezgir pipeline:** filtr LLM'dan, qoidaviy tasnifdan va dublikat xeshdan OLDIN; sezgir qator `sender/subject/summary/content_hash = NULL`; `EmailClassifier` ikkinchi to'siq; sxema darajasida `sensitive=True` element yaratib bo'lmaydi; hodisa/bildirishnoma/digest faqat `sensitive=False` qatorlardan; `counts` faqat son. QATTIQ qoidalar allow-list bilan o'chmaydi (testda hh.uz + OTP ushlandi).
- **Prompt-injection:** asbobsiz, tasodifiy delimiter (Faza 1), prompt v2 "UNTRUSTED DATA", chiqish enum + id mosligi (`_id_mismatch` + classify'da fallback), summary `clean_summary` (<=200), bildirishnoma plain text, `parse_mode` yo'q.
- **email_items maxfiyligi:** tana saqlanmaydi (`read_body` xotirada), snippet DB'ga yozilmaydi, retention 90 kun (`purge_expired`, maintenance), `content_hash` = HMAC(kalitdan hosila), `/wipe gmail` = items + sinx meta; `history_id` saqlab qolish qarori asosli (raqam, PII emas; o'chirilsa wipe qilingan xatlar qayta yuklanadi) - qabul qilinadi. Tokenning `/wipe all` ga kirmasligi `GMAIL_SETUP.md` 5 da ochiq yozilgan - qabul qilinadi (P34-L8 sharti bilan).
- **Finance:** `csv_safe` `= + - @ TAB CR LF` (bosh bo'shliq/NBSP/BOM/ZWSP dan keyin ham) -> `'` prefiksi, faqat matnli ustunlar (`category`, `note`), qolganlari tizim qiymatlari; LLM'ga faqat qoidaviy ishonch < 0.8 va raqam bo'lsa, `prepare` (Luhn karta -> `[karta]`) + markaziy `mask_value` (OTP/CVV), <=500 belgi; LLM `note` qayta `mask_text`; `scrub_note` saqlashdan oldin; log'larda faqat id/threshold/kind/source; diagramma faqat kategoriya nomlari, jamilar va sanalar (izoh yo'q), `pyplot` siz Agg, `MPLCONFIGDIR` `/tmp` da (read-only konteyner); `/wipe finance` yozuvlar, kategoriyalar, byudjet+alertlar, `finance.%` pending/settings va `llm_cache(task='finance_parse')` ni o'chiradi.

---

### High

**P34-H1. Sezgir filtr keng tarqalgan bank/OTP xat shakllarini o'tkazib yuboradi -> summa, karta oxirgi 4 raqami, qoldiq, OTP LLM provayderiga (va DB `subject`/`summary`, Telegram bildirishnomasiga) ketadi.**
- BRIEF/SECURITY talabi: "bank/OTP/parol-tiklash xatlari LLM'ga HECH QACHON" (Faza 1 M-4: "Gmail'dan oldin fail-closed filtr, aks holda High"). Filtr bor, lekin evristikasi asosiy o'zbek bank xabari shaklini yopmaydi; sinovda (jo'natuvchi standart ro'yxatda bo'lmaganda) **FN**:
  - `Kapitalbank` / `Pokupka: 50000 UZS, *4821, Ostatok: 1200000 UZS`; `Anorbank xabarnoma` / `Hisobga 1 500 000 UZS tushdi`; `Uzumbank` / `Xarid 45 000 so'm *4821`; `Hamkorbank` / `Oylik maosh 8 000 000 so'm`; `Pul oʼtkazmasi` / `Sizga 500 000 soʻm oʻtkazildi`; `Fwd: Kapitalbank` (egasining o'zi forward qilgan); `Payslip` / `Net pay 12 000 000 UZS`.
  - OTP: `Use 482913 to sign in`, subject `482913`, `G-482913`, `Войти` / `Используйте 482913`, `Akkauntga kirish` / `4829 ni kiriting`.
- Sabablar (`app/modules/gmail/filters.py`):
  - `:77-83` `_SOFT_KEYWORDS` `\b(...|bank\w*|...)` - qo'shma nomlarda (`kapitalbank`, `anorbank`, `uzumbank`, `hamkorbank`) `\b` `bank` oldida yo'q -> mos kelmaydi; `pokupka/ostatok/xarid/qoldiq/tushdi/yechildi/o'tkazma/otkazildi/maosh/oylik/UZS/so'm/sum/сум` yo'q.
  - `:64-69` karta naqshi `[*x•·]{2,}\d{4}` - bitta yulduzcha `*4821` (bank xabarlarida standart) ushlanmaydi.
  - `:73-74, :124-125` raqamli kod faqat `kod/code/код/pin` so'zi bilan; `sign in / log in / вход / войти / kirish / login` + 4-8 raqam yo'q; subject faqat raqam (`482913`, `G-482913`) yo'q.
  - `app/modules/gmail/config.py:267-273` standart bank domenlari to'liq emas (masalan octobank, garantbank, poytaxtbank, universalbank, aab, kdb, hayotbank, smartbank, tengebank, ziraatbank - # VERIFY domenlar egasining real xatlaridan), forward qilingan xat esa egasining o'z manzilidan keladi - domen qoidasi umuman ishlamaydi.
- Ta'sir: real bank tranzaksiya xatlari (summa, qoldiq, karta oxiri, merchant) va ba'zi OTP'lar uchinchi tomon LLM'iga ketadi, `email_items.subject/summary` da 90 kun saqlanadi, LLM `important` desa Telegram'ga push qilinadi. Hujumchi kerak emas - oddiy kundalik pochta.
- Tuzatish (integrations-engineer-gmail; testlar `tests/test_gmail_filters.py` ga, yuqoridagi barcha FN holatlar golden set sifatida):
  1. `bank` ni so'z ichida ham ushlash: `\w*bank\w*|\w*банк\w*`; o'zbek/rus tranzaksiya lug'ati: `xarid|pokupka|покупк\w*|ostatok|остаток|qoldiq|tushdi|yechildi|списан\w*|зачислен\w*|o'?tkaz\w*|maosh|oylik|зарплат\w*|payslip|salary|statement|выписк\w*`.
  2. **Summa + valyuta** QATTIQ qoida (allow-list bilan o'chmaydi): `\d[\d\s.,]{2,}\s?(uzs|so'?m|sum|сум|usd|rub|руб|eur|\$|€)` va teskari tartib.
  3. Karta: `[*x•·]\s?\d{4}\b` (bitta belgi ham), `(ending|оканч\w*|tugaydigan)\s+(in\s+)?\d{4}`.
  4. OTP: `(sign[- ]?in|log[- ]?in|вход\w*|войт\w*|kirish|login|verify|confirm)` + `_DIGIT_GROUP`; subject `^\W*[A-Z]{0,3}-?\d{4,8}\W*$`.
  5. Forward: subject `^(fwd?|fw|пересл\w*|tf)\s*:` bo'lsa YUMSHOQ qoidalar ham QATTIQ hisoblansin (exempt bekor).
  6. Gomoglif skeleti: `normalize` dan keyin kirill `а е о р с х у к і` -> lotin xaritasi bilan ikkinchi o'tish (P34-L ga qarang, shu yerda arzon).
- **Gate:** tuzatish + golden set yashil bo'lguncha prod'da `GMAIL_LLM_ENABLED=false` (yoki `GMAIL_ENABLED=false`). Egasi `GMAIL_SENSITIVE_SENDERS` ga o'z banklarini qo'shishi yordam beradi, lekin forward va noma'lum domenlarni yopmaydi.

### Medium

**P34-M1. `GMAIL_SENSITIVE_SENDERS=` (bo'sh) standart bank ro'yxatini butunlay o'chiradi; `.env.example` aksini va'da qiladi.**
- `app/modules/gmail/config.py:307` (`sensitive_senders: str = DEFAULT_...`), `.env.example` Gmail bo'limi: "bo'sh = standart ro'yxat". pydantic-settings bo'sh qiymatni default o'rniga qo'yadi (sinovda `repr(s.sensitive_senders) == ''`, `kapitalbank.uz` xati sezgir emas). Shuningdek `GMAIL_IMPORTANT_KEYWORDS=`, `GMAIL_JOB_SENDERS=`. Egasi namunani izohsiz nusxalasa bank filtrining bir qatlami jimgina o'chadi.
- Tuzatish (integrations-engineer-gmail): sezgir ro'yxat **qo'shimcha** bo'lsin (`DEFAULT ∪ env`), standartni o'chirib bo'lmasin; boshqa ro'yxatlar uchun `env_ignore_empty=True` yoki validator (bo'sh -> default). Test: bo'sh env bilan `kapitalbank.uz` sezgir.

**P34-M2. Telegram'ga ketadigan summary/subject'da yalang'och domen, `t.me/...`, `@username` qoladi (I-2 qisman) va Telegram ularni avtomatik havolaga aylantiradi.**
- `app/modules/gmail/text.py:173` `_URL_RE` faqat `https?://|www.`; NFKC'siz (to'liq kenglikdagi `ｈｔｔｐｓ://` qoladi). `strip_urls` subject'ga ham (`sync.py:438`, `classify.py:83-103`) shu. Bot API `parse_mode` siz ham URL/mention entity'larini avtomatik aniqlaydi -> injection orqali "Muhim xat" bildirishnomasida bosiladigan `evil.com/login` / `t.me/evilbot`.
- Tuzatish (integrations-engineer-gmail): NFKC'dan keyin URL regex; yalang'och domen naqshi `\b[\w-]+(\.[\w-]+)*\.[a-z]{2,24}\b(/\S*)?` -> olib tashlash yoki "defang" (`evil[.]com`); `\bt\.me/\S+`, `(?<!\w)@\w{4,32}` olib tashlash; test golden set. Ixtiyoriy: bildirishnomani `link_preview_options.is_disabled` bilan yuborish (bot-ux).

**P34-M3. Bildirishnomada faqat display-name ko'rsatiladi va autentifikatsiya hisobga olinmaydi -> phishing kuchaytirgichi.**
- `app/modules/gmail/texts.py:292-304` `short_sender` = display name (masalan "Kapitalbank Xavfsizlik" `<x@evil.example>` dan); LLM injection bilan `important` -> bot o'zi "Muhim xat: Kapitalbank Xavfsizlik" deb push qiladi. `auth_pass` (`client.py:158`) bildirishnomada ishlatilmaydi va o'zi ham zaif (P34-L3). Handoff buni ochiq xavf deb tan olgan.
- Tuzatish (integrations-engineer-gmail + bot-ux): bildirishnoma/digestda `Ism (domen.uz)` ko'rsatish; DMARC/SPF/DKIM `pass` bo'lmagan xat uchun "tasdiqlanmagan jo'natuvchi" belgisi va darhol push o'rniga faqat digest; LLM `important` ni faqat `auth_pass` yoki `GMAIL_IMPORTANT_SENDERS`/kontakt bo'lsa push qilish.

### Low

- **P34-L1. `read_body` faqat birinchi 5000 belgini va faqat QATTIQ qoidalarni tekshiradi, lekin to'liq matnni qaytaradi.** `app/modules/gmail/service.py:438-441`. Hozir chaqiruvchi yo'q; jobs fazasida (vakansiya matni LLM'ga) yopilishi SHART: butun matnni tekshirish (bo'laklab), YUMSHOQ qoidalar ham, qaytarishdan oldin `mask_text` + uzunlik chegarasi. Egasi: integrations-engineer-gmail (jobs bilan).
- **P34-L2. `message_id` validatsiyasiz URL yo'liga qo'yiladi.** `app/modules/gmail/client.py:295, 306` (`f"messages/{message_id}"`). `read_body` public API; `../` bilan boshqa `users/me/*` read-only endpointlarga yo'l. Tuzatish: `^[0-9a-fA-F]{1,32}$` tekshiruvi (yoki `quote(safe="")`). Egasi: integrations-engineer-gmail.
- **P34-L3. `auth_pass` zaif:** `client.py:143,158` - birinchi `Authentication-Results` sarlavhasini (`setdefault`) oladi va istalgan `dkim=pass`/`spf=pass` ni qabul qiladi (hujumchining o'z domeni ham pass beradi; From bilan moslik yo'q). jobs (hh holati) unga tayanadi (SECURITY 2 S qatori). Tuzatish: faqat `mx.google.com` authserv-id'li sarlavha, `dmarc=pass` yoki `dkim=pass header.d=` From domeniga mos. Egasi: integrations-engineer-gmail.
- **P34-L4. Kalit almashtirish amalda yo'q; shifr ochilmasa reauth oqimi ishlamaydi.** `app/modules/gmail/wiring.py:43` `TokenCipher(key)` - eski kalitlar uchun env yo'q (SECURITY 4 "MultiFernet bilan rotatsiya" faqat API darajasida). `APP_ENCRYPTION_KEY` almashsa/yo'qolsa (`accounts.py:137,147`) `GmailError(gmail_token_undecryptable)` -> har sinxda umumiy xato + scheduler alerti, `reauth_required` holati va "qayta ulang" xabari yo'q. RUNBOOK'da `APP_ENCRYPTION_KEY` ni parol menejerida saqlash (backup'dan tiklashda token uchun kerak) haqida so'z yo'q. Tuzatish: `APP_ENCRYPTION_KEYS_OLD` (vergulli, `SecretStr`) + startup'da `rotate()`; undecryptable -> `_on_reauth`; RUNBOOK 7.1 ga band. Egalar: integrations-engineer-gmail + backend-core + devops (RUNBOOK).
- **P34-L5. Gmail client secret log redaction'ga ro'yxatdan o'tmagan.** `app/main.py:210-218` (`_runtime_secrets`) faqat core `Settings`; `GmailSettings.client_secret` va `client_file` dagi secret yo'q. Naqsh `GOCSPX-` ni ushlaydi, lekin eski formatdagi secret'lar ushlanmaydi. Tuzatish: `attach_gmail` da `register_secrets([client_secret])`. Egasi: integrations-engineer-gmail.
- **P34-L6. Log redaction OAuth `code=` ni maskalamaydi.** `app/core/logging.py` naqshlari: `?code=4/0A...&state=...` o'zgarishsiz qoladi. Hozir hech bir log chaqiruvi manzilni yozmaydi (WIP handler ham), lekin defense-in-depth: `([?&](code|state)=)[^&\s]+` -> `\1[REDACTED]`. Egasi: backend-core-engineer.
- **P34-L7. Qayta ulashda eski refresh token bekor qilinmaydi.** `app/modules/gmail/service.py:209-227` (`prompt=consent` har safar yangi token beradi). Eski token Google'da tirik qoladi (100 limitgacha). Tuzatish: `save_connected` dan oldin eski blob'dan refresh token olib `revoke` (best-effort). Egasi: integrations-engineer-gmail.
- **P34-L8. `/wipe` Gmail ma'lumotini to'liq qamramaydi.** (a) `app/wiring.py:76-77`: `gmail` wipe faqat `GMAIL_ENABLED=true` bo'lsa ro'yxatga olinadi -> Gmail o'chirilgach `/wipe all` `email_items` va shifrlangan tokenni qoldiradi, retention ham ishlamaydi. (b) `app/modules/gmail/service.py:453-457`: `/wipe gmail` `llm_cache(task='email_classify_summarize')` dagi xulosalarni (30 kun) o'chirmaydi (P2-L1 analogi; finance buni qiladi). Tuzatish: repository darajasidagi gmail wipe'ni har doim ro'yxatga olish; `llm_cache` vazifa keshini o'chirish; test. Egasi: integrations-engineer-gmail + backend-core.
- **P34-L9. Hujjatlar mos emas.** (a) `docs/SECURITY.md` hali "Faza 2": Gmail/finance `reja`, 3.1 jadvalda LLM'ga faqat `reminder_parse` deyilgan; email (sender, subject, <=500 snippet), `finance_parse`, Google API, Telegram (email sender-nomi/subject/xulosa, moliya alert/hisobot/diagramma/CSV) qatorlari, 5.7 (I-2), 11 (N-5/I-4 yopildi, P34-*) yangilanishi kerak. (b) `docs/GMAIL_SETUP.md:21`: Personal - rasmiy matn "faqat ilovani **yaratgan** Google akkaunti": Cloud project'ni o'qiladigan Gmail akkauntining O'ZI bilan yaratish kerakligini aniq yozish. (c) `GMAIL_SETUP.md:14` va `filters.py` docstring "HECH QACHON" deydi - evristik filtr ekanini va P34-H1 ni hisobga olib "kalit so'z/naqsh asosida, kafolat emas" deb yumshatish. Egalar: solution-architect (SECURITY.md), integrations-engineer-gmail (GMAIL_SETUP).

### Info
- **P34-I1.** `oauth.py:187`: refresh'da har qanday 400/401 (masalan `invalid_client` - secret o'chirilgan) `ReauthRequired` -> egasi "qayta ulang" ko'radi, lekin muammo client'da. Xavfsiz tomon; xabarda `error` kodini ham ko'rsatish mumkin.
- **P34-I2.** `exchange_code` `send_with_retry` orqali 5xx/timeout'da qayta yuboriladi; kod bir martalik, ikkinchi urinish `invalid_grant` beradi (birinchisi muvaffaqiyatli bo'lgan bo'lsa token yetim qoladi). Ta'sir yo'q darajada.
- **P34-I3.** `cli.py:216-221`: loopback serverga birinchi kelgan `GET` natija sifatida olinadi; lokal jarayon oldinroq ulansa oqim `state` xatosi bilan tugaydi (faqat DoS, PKCE+state tufayli kod o'g'irlanmaydi).
- **P34-I4.** Telegram oqimi: kod+state Telegram bulutidan o'tadi; PKCE verifier va client secret faqat serverda, kod ~10 daqiqa va bir martalik -> xavf past. WIP `app/bot/handlers/gmail.py` xabarni servisdan oldin o'chiradi va o'chira olmasa ogohlantiradi (commit qilingach bot-ux sharhida tekshiriladi).
- **P34-I5.** `export.py:18` `_STRIP` U+3000, U+2028, U+2060 ni o'z ichiga olmaydi (`'　=1'` prefikssiz). Excel/LibreOffice bunday hujayrani formula deb o'qishi tasdiqlanmagan (# VERIFY); ma'lumot faqat egasining o'zi kiritgan matni. Ixtiyoriy: `unicodedata.category in ("Zs","Zl","Zp","Cf")` bo'yicha lstrip.
- **P34-I6.** Docker: `secrets/` mount yo'q, `GMAIL_CLIENT_FILE` nisbiy yo'l (`/app/secrets/...`); hozir faqat `GMAIL_CLIENT_ID/SECRET` env (`env_file: .env`) yo'li konteynerda ishlaydi. Fayl yo'li tanlansa: `./secrets:/app/secrets:ro` va `.dockerignore` ga `secrets` (Dockerfile faqat aniq papkalarni COPY qiladi, image'ga tushmaydi). Egasi: devops.
- **P34-I7.** `APP_ENCRYPTION_KEY` bevosita Fernet kaliti va HMAC hosilalari (kesh tuzi, log hash, `gmail-content-hash-v1`) uchun manba; hosilalar label bilan ajratilgan -> amaliy xavf yo'q.
- **P34-I8.** Working tree'da commit qilinmagan bot-ux o'zgarishlari bor va 3 ta test qizil (`tests/test_bot_handlers.py`). Bu sharh HEAD (`a5565ac`) bo'yicha; bot-ux commit'i alohida sharhlanadi.

### Uchinchi tomonlar (Faza 3-4 holati)
| Tomon | Nima ketadi | Nima ketmaydi |
|---|---|---|
| LLM provayder | `reminder_parse` (avvalgidek); `finance_parse`: qoidaviy ishonch < 0.8 va raqam bo'lsa, maskalangan moliya matni <=500 (summa ataylab ketadi); `email_classify_summarize` (`GMAIL_LLM_ENABLED=true`): xom `From` (ism+manzil) <=200, URL'siz subject <=300, URL'siz snippet <=500, batch <=10, `mask_value` | Sezgir deb topilgan xatlar (P34-H1 FN'lari bundan mustasno!), email tanasi, token, user/telegram ID |
| Google (OAuth, Gmail API) | OAuth: client_id/secret, code, verifier, refresh token (refresh/revoke); Gmail: `profile`, `messages.list q=newer_than:Nd`, `history.list`, `messages.get format=metadata` (+`full` faqat `read_body`), `User-Agent: yordamchim-bot/1.0` | Bizning DB ma'lumotlari |
| Telegram | Muhim xat bildirishnomalari (display-name, subject <=150, xulosa <=200), 08:00 digest, holat (maskalangan email `na***@`), reauth alerti; moliya alert/hisobot matni (summalar), diagramma PNG, CSV eksport (egasiga) | Sezgir xat mazmuni (faqat soni), tokenlar |
| Backup (age) | `gmail_accounts.token_encrypted` (Fernet), `email_items` (metadata+xulosa), moliya jadvallari | Ochiq token |

### # VERIFY
- Real o'zbek bank xatlari (Kapitalbank, Uzum, Anor, Hamkor, Humo/Uzcard xabarnomalari) jo'natuvchi domenlari va matn shakllari: egasidan anonimlashtirilgan namuna -> P34-H1 golden set.
- Telegram Bot API avtomatik URL/mention entity aniqlashi plain text'da (P34-M2) - rasmiy hujjat bo'yicha tekshirilsin.
- Excel/LibreOffice'da U+3000/U+2028 bilan boshlangan `=` hujayra (P34-I5).
- Gmail `format=metadata` da `Authentication-Results` tartibi (birinchisi `mx.google.com` mi) (P34-L3).
- Integrations handoff'idagi # VERIFY 1-6 o'z kuchida (haqiqiy Google bilan sinalmagan).

### Egalar
- P34-H1, P34-M1, P34-M2, P34-L1, L2, L3, L5, L7: integrations-engineer-gmail. P34-M3: integrations-engineer-gmail + bot-ux-engineer.
- P34-L4: integrations-engineer-gmail + backend-core + devops (RUNBOOK). P34-L6: backend-core-engineer. P34-L8: integrations-engineer-gmail + backend-core.
- P34-L9(a): solution-architect; (b)(c): integrations-engineer-gmail. P34-I6: devops-engineer.
- Qayta sharh: P34-H1 tuzatilgach (golden set bilan) - Faza 3-4 shundan keyin tasdiqlanadi.
