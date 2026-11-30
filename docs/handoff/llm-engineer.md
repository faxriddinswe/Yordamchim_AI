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
