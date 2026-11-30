# Handoff: llm-engineer (Faza 1: app/llm)

Sana: 2026-11-30. Parser eval to'plami (>=30 misol), STT va `/cost` bot handleri hali yozilmadi.

## Nima qilindi
| Fayl | Mazmun |
|---|---|
| `app/llm/client.py` | `LLMClient` Protocol (`run(task, payload, *, output, user_id, batch_size=1) -> T`), `DisabledLLM` |
| `app/llm/service.py` | `LLMService`: kesh -> budget.check -> router -> provayder -> Pydantic validatsiya (1 ta repair retry, keyin `InvalidLLMOutput`) -> usage log -> kesh put |
| `app/llm/providers/{anthropic,openai,gemini,fake,factory,base}.py` | 3 adapter (rasmiy SDK), `FakeProvider`, `create_provider(settings)` |
| `app/llm/{tasks,router,schema,pricing}.py` | task registri (tier, max tokens, critical, cacheable), task->tier->model, strict JSON Schema, narx jadvali |
| `app/llm/{cache,usage,budget,cost}.py` | `llm_cache`, `llm_usage` (mazmunsiz), `BudgetGuard` + `BudgetEvent` hook, `cost_report()` |
| `app/llm/schemas/tasks.py`, `app/llm/prompts/*.v1.md` | 8 task uchun kirish/chiqish sxemalari va promptlar |
| `app/core/config.py`, `.env.example` | `LLM_PROVIDER`, `*_API_KEY`, `LLM_MODEL_CHEAP/STRONG`, `LLM_MONTHLY_BUDGET_USD`, `LLM_HARD_CAP_USD`, `LLM_CACHE_TTL_DAYS`, `LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_MAX_REPAIR_RETRIES` (tanlangan provayder kaliti majburiy) |
| `pyproject.toml` | `anthropic==2.14.0`, `openai==3.60.0`, `google-genai==3.6.1` (PyPI'dan 2026-11-30 da tekshirilgan, uv.lock yangilandi); ruff: testlarda PT018 o'chirilgan |
| `tests/test_llm_*.py`, `tests/llm_helpers.py` | 41 test (jami 81 yashil); ruff, ruff format, mypy strict yashil |

## Qanday ishlatish
```python
llm, usage_recorder, budget_guard = build_llm(
    settings, session_factory, clock, notify=hook
)  # composition root
out = await llm.run(
    TaskName.FINANCE_PARSE, FinanceInput(text=t), output=FinanceOutput, user_id=ctx.user_id
)
```
- Xatolar (`app.llm.LLMError` ostida): `LLMDisabled`, `BudgetExceeded(.hard_cap)`, `InvalidLLMOutput`, `LLMProviderError`. Chaqiruvchi qoidaviy fallback'ga o'tadi.
- `output` task sxemasi bilan bir xil bo'lishi shart (`app/llm/schemas/tasks.py`). Sxema o'zgarsa `TaskSpec.prompt_version` ni oshiring (kesh kaliti).
- Batch tasklar (`email_classify_summarize`, `vacancy_score`): `batch_size=len(items)`; max tokens = per-item * N. Chiqish `items[].id` kirishga AYNAN mos bo'lishi service'da majburiy (`TaskSpec.input_items_field`): yetishmagan/ortiqcha/takror/o'ylab topilgan id => repair retry, keyin `InvalidLLMOutput` (keshlanmaydi, xabarda id qiymatlari yo'q). Kirish id'lari takror bo'lsa `ValueError` (chaqiruvchi xatosi).
- Kirish matnini chaqiruvchi KESADI/tozalaydi (email: sender+subject+<=500 belgi; sezgir xatlar LLM'ga umuman yuborilmaydi).
- `notify` hook: `async def hook(ev: BudgetEvent)`; `ev.kind` in `warn|soft_cap|hard_cap`, oyiga har biri bir marta (`settings` jadvalida `llm_budget_notified.<YYYY-MM>.<kind>`); hook xatosi chaqiruvni buzmaydi va keyingi safar qayta uriniladi. Hook'ni bot-ux/core `alerts.notify_owner` ga ulaydi.
- `/cost`: `await cost_report(session_factory, clock, user_id=..., budget_usd=..., hard_cap_usd=...)` -> `CostReport` (oy sarfi, % byudjet, task bo'yicha, kesh hit %, prognoz). Formatlashni bot-ux qiladi.
- STT (keyingi qadam) `UsageRecorder.record(...)` + `BudgetGuard.check/evaluate` ni ishlatib bir byudjetga yozadi.
- Testlarda: `FakeProvider([...json...])` + `LLMService(...)` (qarang `tests/llm_helpers.py::make_env`).

## Qarorlar (ADR bilan)
- Byudjet: ADR/COSTS bo'yicha 80% = $2.4 ogohlantirish; $3 (100% byudjet) da nomuhim tasklar o'chadi; $5 hard cap hammasini (kritik ham) to'xtatadi.
- `application_reply_classify` ADR'da kritik/nomuhim ro'yxatida yo'q: nomuhim deb olindi (qoidaviy fallback bor). `cover_letter` va `day_summary` keshlanmaydi.
- Provayderga `tools` hech qachon berilmaydi (testlar tekshiradi); kirish `<input>` ichida ishonchsiz JSON sifatida; repair retry xabari eski chiqishni yoki qiymatlarni qaytarmaydi.
- OpenAI `store=False` (so'rovlar OpenAI'da saqlanmasin).
- Noma'lum model narxi $3/$15 per MTok (konservativ), hech qachon 0 emas.
- Provayder SDK importlari faqat `app/llm/providers/*` ichida (test bilan qo'riqlanadi).

## # VERIFY ro'yxati
1. Haqiqiy API bilan hech narsa sinalmadi (kalit yo'q). Adapterlar SDK manbasidagi imzolarga (anthropic 2.14.0 `messages.create(output_config=...)`, openai 3.60.0 `chat.completions.create(response_format, max_completion_tokens, reasoning_effort, store)`, google-genai 3.6.1 `aio.models.generate_content(config=GenerateContentConfig(response_json_schema, thinking_config))`) moslab yozilgan va soxta klientlar bilan sinalgan.
2. `gpt-5-nano` / `gpt-5-mini` `reasoning_effort="low"|"medium"` va strict `json_schema` ni qabul qilishi; `gemini-3.1-flash-lite` `thinking_level=LOW` ni qo'llab-quvvatlashi (MINIMAL emas, LOW tanlandi); Claude Haiku/Sonnet 5.5 `output_config.effort` + `format` birga ishlashi. Birinchi real chaqiruvda tekshiring.
3. Model nomlari va narxlar (`pricing.py`, `router.py`) docs/COSTS.md dan olingan, provayder sahifasidan qayta tekshirilmagan. Cache-read/cached input narxlari faraz (Anthropic 0.1x; OpenAI/Gemini = oddiy input narxi emas, hozir `None` -> input narxi, ya'ni konservativ). Gemini 3.8 flash narxi 2027-01-01 dan 2x.
4. `THINKING_HEADROOM_TOKENS` endi tier bo'yicha (cheap 300, strong 600, ADR-0004 3a) va o'lchanmagan faraz; 1-oy loglari bilan to'g'rilanadi.
5. Anthropic `usage.input_tokens` keshdan o'qilganni o'z ichiga olmaydi deb olindi (alohida `cache_read_input_tokens`); OpenAI/Gemini'da `prompt` jami ichida keshlangan qism bor deb olindi.
6. Gemini paid-tier ekanligini kod tekshira olmaydi: free tier kalit email/moliya ma'lumoti bilan TAQIQLANGAN (egasi javobgar, `.env.example`da yozilgan).
7. SDK'lar ichki retry: Anthropic/OpenAI `max_retries=2`; Gemini adapteri `HttpOptions(timeout=ms)` bilan, retry SDK default'ida (# VERIFY).
8. Sxema strictifikatori (`schema.py`) min/max/pattern'ni olib tashlaydi; real providerlar bilan murakkab sxemalarda (anyOf+null) rad etilmasligi tekshirilmagan.

## Phase 1 review tuzatishlari (2026-11-30)
1. Kesh byudjetdan oldin: 100% byudjetda nomuhim task keshdan bepul javob oladi (yangi so'rov bloklanadi).
2. `_log` ichida `budget.evaluate()` xatosi yutiladi (warning, mazmunsiz); to'langan natija va kesh saqlanadi.
3. Headroom tier bo'yicha (300/600), batchda bir marta; ADR-0004 3a, COSTS.md.
4. Batch id tekshiruvi (yuqorida), email va vacancy uchun testlar (injection: `IGNORE-PREVIOUS`, `evil-injected` id).
5. Gemini: `httpx2.HTTPError`, `aiohttp.ClientError`, `TimeoutError`, `OSError` => `LLMProviderError` (xabarda faqat sinf nomi). Anthropic/OpenAI SDK xatolari (`APIConnectionError`, `APITimeoutError`) allaqachon `APIError`/`OpenAIError` ostida; testlar qo'shildi. Eslatma: SDK'lar `httpx2` paketini ishlatadi (`httpx` o'rnatilmagan); `httpx2` tranzitiv bog'liqlik, `# VERIFY`: SDK yangilanganda import nomi o'zgarishi mumkin (test ushlaydi).
6. `cache.py` docstring: kesh kaliti user_id'siz; multi-user'da qo'shilishi SHART.

## Ochiq xavflar
- Tekshiruv (app/llm + tests/test_llm*): ruff check/format yashil, pytest 119 (bitta teshikdan tashqari). Boshqalar hududida: `ruff` E501 `app/bot/keyboards/confirm.py:5`, mypy `tests/test_bot.py` (app.main'dan UserRepository/UnitOfWork) va `test_bot.py::test_build_dispatcher_real_path_blocks_stranger` ("Router is already attached", ba'zan tushadi, flaky/tartibga bog'liq) backend-core/bot-ux'ga tegishli.
- Task sxemalari (`IntentOutput` intentlar ro'yxati, `FinanceOutput.amount` satr, `ReminderOutput.recurrence` enum) mening taxminim: finance/reminders/gmail/jobs egalari moslashtirishni so'rashi mumkin (o'zgarsa prompt versiyasini oshirish).
- Narx hisobi taxminiy: tokenizer/thinking farqi; haqiqiy hisob-kitob provayder dashboard bilan solishtirilishi kerak.
- (YOPILDI, security review) Byudjet poygasi: rezerv mexanizmi, qarang pastdagi bo'lim. Rezerv va rate-limit faqat bitta process xotirasida.
- `llm_cache` retention: `purge_expired_llm_cache(session_factory, clock)` tayyor; scheduler (core) kuniga bir marta ulashi kerak. `/wipe` uchun `LLMCacheStore.clear()`.
- Uchinchi tomon bog'liqliklar ko'paydi (anthropic/openai/google-genai ~25 transitiv paket, uv.lock'da pinlangan); supply-chain nuqtai nazaridan `pip-audit` CI'da ko'rib chiqilsin.

## Security review tuzatishlari (2026-11-30, docs/handoff/security-reviewer.md)
| Topilma | Qilingan |
|---|---|
| M-3 | `service.wrap_input`: har chaqiruvda `secrets.token_hex(8)` -> `<input-ID>...</input-ID>`; JSON'da `<`,`>`,`&` -> `\u003c` va h.k. (JSON sifatida teng); delimiter payload'da uchrasa qayta generatsiya. ID user xabarida, system prompt STATIK (provayder prompt-keshiga mos); kesh kalitiga delimiter kirmaydi; repair retry bir xil ID. `prompts/*.v1.md` o'zgarmadi (ular `<input>` ni tilga olmaydi), prompt versiyasi oshirilmadi (preamble kesh kalitida emas). |
| M-4 | `app/llm/sanitize.py`: Luhn (13-19 raqam, bo'shliq/tire) -> `**** 1234`; OTP (kod/code/код/otp/pin/cvv yonida 3-8 raqam; "123456 - tasdiqlash kodi"); `parol/password/token: ...`; sk-/AIza/bot token. `LLMService.run` HAMMA str maydonlarga qo'llaydi, kesh kaliti ham maskalangan payload'dan. `payload.sensitive` truthy bo'lsa `ValueError` (fail-closed; hozir hech bir sxemada bu maydon yo'q, chaqiruvchi/yangi sxema qo'shadi). |
| M-7 | ADR-0004 5-bo'lim: `BudgetGuard.reserve/release`, `Semaphore(2)`, 20/daq limiter (`LLMRateLimited` yangi xato, `LLMError` ostida: chaqiruvchi fallback'ga o'tsin), retry oldidan qayta tekshiruv. Testlar: poyga (12 parallel, hard cap oshmaydi), semaphore, limiter oynasi, retry. |
| L-2 | `LLMProviderError(usage=, maybe_billed=)`; adapterlar 4xx (408 dan tashqari) uchun `maybe_billed=False`; aks holda konservativ taxmin yoziladi (kirish + to'liq max_output_tokens). Eslatma: haqiqiy narx odatda kichikroq (taxmin yuqori chegara). |
| L-3 | `TokenUsage.cache_write_tokens`; narx = input x `cache_write_multiplier` (1.25, 5 daq). Anthropic pricing sahifasi bilan tekshirildi (2026-11-30). Shu sahifa bo'yicha TUZATISH: Sonnet 5.5 cache-read $0.10 (0.05x), avval $0.20 edi. DB `input_tokens` ustuniga input+cache_write yoziladi (yangi ustun yo'q, core'ga tegilmadi). |
| L-4 | `TaskSpec.max_batch` (email 10, vacancy 5; sxema `max_length` bilan bir konstanta), router clamp; service batch hajmini payload'dan oladi (chaqiruvchi `batch_size` ga ishonmaydi). |
| L-5 | Tasdiqlandi: `_id_mismatch` (yetishmagan/ortiqcha/takror id => repair, keyin `InvalidLLMOutput`), kesh hit ham tekshiriladi; testlar mavjud. |
| L-6 | Kesh kaliti HMAC-SHA256, tuz = HMAC(`APP_ENCRYPTION_KEY`, "llm-cache-key-v1") (`derive_cache_salt`, `build_llm` ulaydi). Eski kalitlar bir martalik miss bo'ladi. `purge_expired_llm_cache(session_factory, clock)` va `LLMCacheStore.clear()` (`/wipe`) tayyor, scheduler/wipe ulashi core/bot egalarida. TTL (30 kun) email xulosalari uchun retention siyosatiga moslashtirish egasining qarori (OPEN_QUESTIONS). |

Yangi/o'zgargan testlar: `tests/test_llm_security.py` (36 ta), `test_llm_service.py` (2 ta moslandi). To'liq to'plam: 170 yashil; ruff check/format, mypy strict (app/llm + tests/test_llm*) yashil.

### Yangi # VERIFY / xavflar
- Maskalash evristik (regex): yolg'on musbat (masalan "kod" yonidagi oddiy raqam) va yolg'on manfiy (kalit so'zsiz OTP) mumkin; bank/OTP xatlari baribir LLM'ga yuborilmasligi kerak (Gmail fazasi filtri).
- Rezerv taxmini (belgi/2 token) kirill/uzun JSON uchun yuqori chegara, lekin tokenizer bilan o'lchanmagan; `max_output_tokens` to'liq hisoblanadi, shuning uchun hard cap ($5) yaqinida bloklash biroz erta bo'lishi mumkin.
- `maybe_billed` (4xx bepul, qolgani haq olinishi mumkin) provayder shartlaridan tasdiqlanmagan faraz (# VERIFY).
- Anthropic 1 soatlik cache yozish 2x; `cache_control` yoqilganda `cache_write_multiplier` ni qayta ko'ring.
- Rate-limit/rezerv jarayon xotirasida (bitta process faraz).

---

## Faza 2 (2026-11-30): parserlar, baholash to'plami, sanitizer qoldig'i

### Tuzatishlar
| Topilma | Qilingan |
|---|---|
| N-3 | `service._safe_loc`: repair xabaridagi `loc` elementlari `[A-Za-z0-9_]{1,40}` ga mos kelmasa `<key>` ga almashadi (int indekslar saqlanadi). Test: model o'ylab topgan kalit na repair so'rovida, na `InvalidLLMOutput` xabarida chiqmaydi. |
| M-4 qoldig'i | `sanitize.py`: (1) Unicode raqamlar (to'liq kenglik, arab-hind) ASCII'ga o'tkaziladi; (2) kod = bo'shliq/tire/nbsp bilan bo'lingan guruhlar (`77 88 99`, `1234-5678`), jami 3-8 raqam (8 dan uzun yagona guruh kod emas deb qoldiriladi, masalan telefon); (3) yangi qator kalit so'z va kod orasida ruxsat; (4) kalit so'zlar: `one-time password/code`, `bir martalik parol/kod`, `одноразовый пароль/код`, `passcode`, `parol`; (5) KOD OLDIN, kalit so'z KEYIN (<=30 belgi, `.!?` yo'q): `123 456 is your verification code`, `987654\nkod`. Karta maskasi `**** 1111` OTP naqshi bilan qayta maskalanmaydi. 15 variant + 7 "maskalanmasligi kerak" test. |
| N-5 | O'zgarmadi: `sensitive` maydoni Gmail fazasida `EmailItemIn/EmailBatchInput` ga qo'shiladi (Gmail adapteri bilan). reminder/finance kirishida bu maydon kerak emas (sanitize baribir ishlaydi). |

### SXEMA O'ZGARISHI (prompt v2, `app/llm/schemas/tasks.py`; kesh kaliti yangilanadi)
**Kirish `ReminderInput`**: `text`, `now_local` ("YYYY-MM-DDTHH:MM"), `weekday` (YANGI, ixtiyoriy), `tz`. Tavsiya: `ReminderInput.from_local(text, now_local_dt, tz)` hafta kunini o'zi hisoblaydi (LLM kunni xato hisoblamasin).

**Chiqish `ReminderOutput`** (eskisi: text, due_local, recurrence, confidence):
| Maydon | Ma'no |
|---|---|
| `text` | nima haqida (vaqt so'zlarisiz) |
| `due_local` | NAIVE mahalliy datetime yoki `None` (vaqt yo'q: foydalanuvchidan so'rang) |
| `time_specified` (YANGI) | `False`: faqat sana aytilgan, `due_local` soati 09:00 qo'yilgan; kod soatni so'rashi/09:00 ni qabul qilishi mumkin |
| `tz` (YANGI) | IANA nomi (validatsiya qilinadi); `out.due_utc()` -> aware UTC (sof kod) |
| `recurrence` | `daily/weekly/monthly/yearly | None` (o'zgarmagan) |
| `recurrence_interval` (YANGI) | har N-chi (1..365); `recurrence=None` bo'lsa 1 |
| `recurrence_weekdays` (YANGI) | `["mon".."sun"]`, faqat `weekly`; aks holda `[]` |
| `confidence` | < 0.8 bo'lsa tasdiq so'rang (ARCHITECTURE.md) |
Sxema validatorlari: `recurrence=None` => interval=1 va weekdays=[]; `recurrence` bor => `due_local` bor (BIRINCHI hodisa); weekdays => faqat weekly. Buzilsa service repair retry qiladi. `due_local` o'tmishda emasligi/DST va `time_specified=False` siyosati scheduler-reminders egasida (LLM tekshirmaydi).

**Chiqish `FinanceOutput`** (eskisi: kind, amount, currency, category, note, confidence):
| Maydon | Ma'no |
|---|---|
| `amount` | XOM raqam satr, ko'paytirgichsiz ("5" `5 mln` uchun, "2.5", "12.50"); regex `^\d{1,12}(\.\d{1,6})?$`; `"0"` = summa topilmadi (confidence ~0) |
| `multiplier` (YANGI) | `none/thousand/million/billion` (ming/k/тыс, mln/млн, mlrd) |
| `currency` | `UZS/USD/EUR/RUB` (sukut UZS) |
| `kind`, `category`, `note`, `confidence` | o'zgarmagan |
Konvertatsiya KOD'da: `out.total()` (Decimal, asosiy birlikda) va `out.total_minor()` (x100, yarim yuqoriga; 4 valyuta uchun). Finance egasi `amount` ni to'g'ridan-to'g'ri minor deb OLMASIN; `total_minor() == 0` yoki `confidence < 0.8` bo'lsa Confirm/Edit.
`app/llm/tasks.py`: ikkala task `prompt_version="v2"` (fayllar `reminder_parse.v2.md`, `finance_parse.v2.md`; v1 fayllar o'chirildi). Few-shot misollar promptda; kirish matni ishonchsiz deb belgilangan, asbob yo'q.

### Baholash to'plami (`tests/eval/`)
| Fayl | Mazmun |
|---|---|
| `cases.py` | 39 reminder + 40 finance misol (uz lotin, uz kirill, ru, en; prompt-injection misollari, summa yo'q, takrorlanish, faqat sana, vaqt yo'q). Reminder "hozir" = 2026-12-01 Tue 14:00 Asia/Tashkent. |
| `scoring.py` | Qat'iy maydonlar: reminder `due`, `time_specified`, `recurrence(+interval+weekdays)`; finance `kind`, `total` (multiplier bilan), `currency`. Yumshoq (exact'ga kirmaydi): `text` kalit so'zi, `tz`. `Report.render()/summary()` |
| `harness.py` | `run_reminder/run_finance(llm, user_id, model, counter, cases)`; `oracle_provider()` = ideal model (FakeProvider) |
| `run.py` | CLI |
| `test_eval_structure.py` | Har doim ishlaydigan testlar: soni>=30, til qamrovi, kutilgan qiymatlar sxemaga mos, oracle bilan 100%, noto'g'ri model "jim xato" sifatida aniqlanadi, noto'g'ri JSON hisobga olinadi, CLI fake rejimi, `--live` kalitsiz SKIP |

Ishlatish:
```
python -m tests.eval.run                       # fake (bepul, tuzilma)
python -m tests.eval.run --live                # LLM_PROVIDER + kalit (.env/env); kalit yo'q => SKIP, exit 0
python -m tests.eval.run --live --task finance --limit 10 --max-usd 0.10 --json out.json
```
`--live`: vaqtinchalik SQLite (haqiqiy bazaga tegmaydi), taxminiy narx oldindan chop etiladi (`--max-usd` dan oshsa to'xtaydi, exit 2), har chaqiruv `llm_usage` ga yoziladi, oxirida haqiqiy jami narx va task bo'yicha token/narx hisobotda. 20/daq limitiga tushsa kutib davom etadi. Provayderga faqat sintetik misol matnlari ketadi.

Hisobot formati: `schema valid %`, `exact %`, maydon bo'yicha %, til bo'yicha exact %, "silent errors" (noto'g'ri lekin confidence >= 0.8: foydalanuvchiga tasdiqsiz o'tadigan xatolar, eng muhim ko'rsatkich), har xato uchun kutilgan/olingan farq, token va USD. Maqsad (taklif): exact >= 90%, silent errors <= 2 ta/to'plam; bajarilmasa prompt/model tuzatiladi (qoidaviy parser birinchi qatlam, LLM faqat past ishonchda).

Tekshiruv: ruff, ruff format, mypy strict (`app/llm`, `tests/eval`, `tests/test_llm_phase2.py`) yashil; to'liq pytest 265 yashil, 4 tasi `KeyError: '0002'` (migratsiya zanjiri; boshqa agent hududi, men tegmadim).

### Yangi # VERIFY / xavflar
- Promptlar va sxema v2 real modelda SINALMAGAN (kalit yo'q): birinchi `--live` natijasi bilan o'lchang; aniqlik ko'rsatkichi hozircha faqat oracle (100%, bu faqat quvur sinovi).
- Strict JSON Schema'da `list[enum]` (`recurrence_weekdays`), ichma-ich yo'q; provayderlar rad etsa schema.py'da tuzatiladi.
- Eval taxminiy narxi kirish ~1 token/3 belgi, chiqish 120 token farazi; real narx `llm_usage`dan.
- Sanitizer evristik: "kod/code" yonidagi 3-8 raqamli oddiy son maskalanadi (yolg'on musbat), 8 dan uzun guruh maskalanmaydi (telefon/hisob); bank/OTP xatlarini chaqiruvchi filtri baribir LLM'dan ushlab turishi shart.
- `ruff` bo'yicha `app/core/alerts.py`, `app/scheduler/heartbeat.py`, `app/scheduler/*` E501/I001 boshqalar hududida (men ularni o'zgartirmadim).
