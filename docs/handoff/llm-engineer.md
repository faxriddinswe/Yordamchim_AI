# Handoff: llm-engineer (Faza 1: app/llm)

Sana: 2026-11-30. Parser eval to'plami (>=30 misol), STT va `/cost` bot handleri hali yozilmadi.

## Nima qilindi
| Fayl | Mazmun |
|---|---|
| `app/llm/client.py` | `LLMClient` Protocol (`run(task, payload, *, output, user_id, batch_size=1) -> T`), `DisabledLLM` |
| `app/llm/service.py` | `LLMService`: budget.check -> kesh -> router -> provayder -> Pydantic validatsiya (1 ta repair retry, keyin `InvalidLLMOutput`) -> usage log -> kesh put |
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
- Batch tasklar (`email_classify_summarize`, `vacancy_score`): `batch_size=len(items)`; max tokens = per-item * N. Chiqishdagi `id`lar kirishga mosligini chaqiruvchi tekshiradi.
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
4. `THINKING_HEADROOM_TOKENS=500` (`router.py`) o'lchanmagan faraz; 1-oy loglari bilan to'g'rilanadi.
5. Anthropic `usage.input_tokens` keshdan o'qilganni o'z ichiga olmaydi deb olindi (alohida `cache_read_input_tokens`); OpenAI/Gemini'da `prompt` jami ichida keshlangan qism bor deb olindi.
6. Gemini paid-tier ekanligini kod tekshira olmaydi: free tier kalit email/moliya ma'lumoti bilan TAQIQLANGAN (egasi javobgar, `.env.example`da yozilgan).
7. SDK'lar ichki retry: Anthropic/OpenAI `max_retries=2`; Gemini adapteri `HttpOptions(timeout=ms)` bilan, retry SDK default'ida (# VERIFY).
8. Sxema strictifikatori (`schema.py`) min/max/pattern'ni olib tashlaydi; real providerlar bilan murakkab sxemalarda (anyOf+null) rad etilmasligi tekshirilmagan.

## Ochiq xavflar
- Task sxemalari (`IntentOutput` intentlar ro'yxati, `FinanceOutput.amount` satr, `ReminderOutput.recurrence` enum) mening taxminim: finance/reminders/gmail/jobs egalari moslashtirishni so'rashi mumkin (o'zgarsa prompt versiyasini oshirish).
- Narx hisobi taxminiy: tokenizer/thinking farqi; haqiqiy hisob-kitob provayder dashboard bilan solishtirilishi kerak.
- Budget tekshiruvi va yozuv orasida poyga bor (parallel chaqiruvlar byudjetdan bir-ikki chaqiruvga oshishi mumkin); bitta egasi uchun qabul qilindi.
- `llm_cache` retention (`purge_expired`) hali maintenance job'ga ulanmagan (core/scheduler egasi).
- Uchinchi tomon bog'liqliklar ko'paydi (anthropic/openai/google-genai ~25 transitiv paket, uv.lock'da pinlangan); supply-chain nuqtai nazaridan `pip-audit` CI'da ko'rib chiqilsin.
