# ADR-0004: LLM provayder strategiyasi — wrapper + task->tier routing

- Holat: **Qabul qilindi** (2026-11-30). Aniq provayder owner qaysi kalitga ega ekaniga bog'liq (`OPEN_QUESTIONS.md` Q4); arxitektura bunga bog'liq emas.

## Kontekst
LLM tasklari: intent klassifikatsiya, eslatma parse, moliya parse, email klassifikatsiya+xulosa (batch), vakansiya match score, cover letter, ixtiyoriy kun xulosasi. Talablar: provayderga bog'liq emas (env), Pydantic JSON, token/narx logi, oylik byudjet, kesh, prompt-injection himoyasi (asbobsiz, faqat sxema).

## Qaror

### 1. Wrapper
```
llm.run(task: TaskName, payload: BaseModel) -> OutputModel
  -> budget.check(task)                 # 100% da nomuhim task -> BudgetExceeded
  -> cache.get(key)                     # sha256(task|prompt_version|model|canonical_input)
  -> router.model_for(task)             # tier -> (provider, model, max_tokens)
  -> provider.complete_json(system, user, schema, max_tokens)   # tools YO'Q
  -> OutputModel.model_validate_json()  # xato -> 1 marta "repair" retry, keyin InvalidLLMOutput
  -> usage.log(...) ; cache.put(...)
```
- Provider adapterlari: `anthropic`, `openai`, `gemini` (rasmiy SDK'lar, versiya pinlangan). Har biri structured output / JSON rejimini ishlatadi, lekin **natija har doim Pydantic bilan qayta validatsiya qilinadi** (provayder kafolatiga ishonilmaydi).
- Hech qanday tool/function calling, web search, code execution yoqilmaydi.
- Prompts `app/llm/prompts/<task>.v<N>.md`, versiya kesh kalitiga kiradi.
- Narx jadvali `app/llm/pricing.py` da (model -> input/output/cached $/MTok), har yozuvda `# source: <url> (checked YYYY-MM-DD)`.

### 2. Task -> tier

| Task | Tier | max_tokens (chiqish) | Batch |
|---|---|---|---|
| intent_classify | cheap | 100 | yo'q |
| reminder_parse | cheap | 200 | yo'q |
| finance_parse | cheap | 200 | yo'q |
| email_classify_summarize | cheap | 80 x N | 10 ta xat / chaqiruv |
| vacancy_score | cheap | 250 | 5 ta / chaqiruv |
| application_reply_classify | cheap | 100 | yo'q |
| cover_letter | strong | 600 | yo'q |
| day_summary (ixtiyoriy) | cheap | 300 | yo'q |

### 3. Standart modellar (env bilan almashtiriladi: `LLM_PROVIDER`, `LLM_MODEL_CHEAP`, `LLM_MODEL_STRONG`)

| Provayder | cheap | strong | Narx (input/output $ per 1M token) | Manba (2026-11-30) |
|---|---|---|---|---|
| Anthropic | `claude-haiku-5-5` | `claude-sonnet-5-5` | Haiku 5.5: $0.10 / $0.50 (prompt <=100k); Sonnet 5.5: $2 / $10 | https://platform.claude.com/docs/en/about-claude/pricing |
| OpenAI | `gpt-5-nano` | `gpt-5-mini` | nano: $0.05 / $0.40; mini: $0.25 / $2.00 | https://developers.openai.com/api/docs/pricing |
| Google Gemini (faqat **paid tier**) | `gemini-3.1-flash-lite` | `gemini-3.8-flash` | flash-lite: $0.25 / $1.50; 3.8 flash: $0.75 / $3.75 (2027-01-01 dan $1.50 / $7.50) | https://aistudio.google.com/docs/pricing |

Afzallik tartibi (owner'da bir nechta kalit bo'lsa): **Anthropic** (eng arzon cheap tier + ishonchli JSON) -> OpenAI -> Gemini. Model nomlari va narxlar tez o'zgaradi: implementatsiyada llm-engineer qayta tekshiradi (# VERIFY implementatsiya kunida).

Muhim nuanslar (llm-engineer uchun):
- Claude Haiku 5.5 / Sonnet 5.5 da thinking standart yoqilgan (adaptive) va thinking tokenlari output sifatida hisoblanadi; cheap tasklarda `output_config.effort="low"` qo'yish kerak (Haiku 5.5 standart effort `medium`). Sonnet 5.5 da `thinking: {type:"disabled"}` 400 qaytaradi. # VERIFY implementatsiyada claude-api hujjatidan.
- Gemini **free tier** ma'lumotni mahsulotni yaxshilash uchun ishlatadi ("Content used to improve our products") — email/moliya ma'lumoti bilan **taqiqlangan**. Faqat paid tier (billing yoqilgan) kalit.
- Har provayderning ma'lumot saqlash/ta'lim siyosati `SECURITY.md` da.

### 3a. Thinking headroom (max_tokens)
Strict `max_tokens` thinking/reasoning tokenlarini ham o'z ichiga oladi, shuning uchun qisqa JSON chiqishi ham `finish=length` bilan kesilishi mumkin. Barcha qo'llab-quvvatlanadigan modellar thinking ishlatadi (Claude 5.x adaptive, gpt-5 reasoning, Gemini 3), shuning uchun headroom'ni butunlay olib tashlab bo'lmaydi. Qaror (`router.THINKING_HEADROOM_TOKENS`): effort'ga mos tier bo'yicha, cheap (`effort=low`) +300 (COSTS.md ~300 farazi), strong (`medium`) +600; batchda element soniga ko'paytirilmaydi, chaqiruvga BIR marta. Bu faqat shift: to'lov haqiqiy sarfga, shuning uchun narx oshmaydi. # VERIFY: 1-oy `llm_usage` loglari (`invalid_json` + truncated ulushi) bilan to'g'rilanadi.

### 4. Byudjet
- `LLM_MONTHLY_BUDGET_USD` (standart 3), oy = Asia/Tashkent kalendar oyi.
- 80% -> owner'ga bir martalik ogohlantirish.
- 100% -> "nomuhim" tasklar (`email_classify_summarize` LLM qismi, `vacancy_score`, `cover_letter`, `day_summary`) o'chadi va qoidaviy fallback ishlaydi (email: faqat lokal filtr + "tasniflanmagan"; jobs: faqat qoidaviy filtr natijasi). "Kritik" tasklar (`intent_classify`, `reminder_parse`, `finance_parse`, STT) `LLM_HARD_CAP_USD` (standart 5) gacha ishlaydi.
- `/cost` buyrug'i: shu oy sarf, task bo'yicha taqsimot, kesh hit %, prognoz.

### 5. Byudjet poygasi, parallellik va tezlik (security M-7, 2026-11-30)
Muammo: `check()` sarfni o'qiydi, yozuv javobdan keyin; parallel chaqiruvlar hard cap'dan N x narxga oshishi mumkin edi.
Qaror (rad etilgan: faqat semaphore; faqat DB lock - provayder chaqiruvi davomida ushlab bo'lmaydi):
- `BudgetGuard.reserve()` lock ostida `check` + parvozdagi chaqiruvlarning TAXMINIY narxini (kirish ~ belgi/2 token + to'liq `max_output_tokens`, `pricing.estimate_cost_micros`) xotirada rezerv qiladi; `release()` usage yozilgandan keyin `finally` da. Hard cap qoidasi: `spent + reserved + estimate <= hard_cap` (hech qachon oshmaydi); yumshoq byudjet: `spent + reserved >= budget` (bitta chaqiruvgacha oshishi mumkin, nomuhim task uchun qabul qilindi).
- Har urinish (repair retry ham) alohida rezerv: retry oldidan byudjet qayta tekshiriladi.
- `LLMService`: `asyncio.Semaphore(2)` (bir vaqtda <= 2 provayder chaqiruvi) va owner uchun sliding-window limiter 20 chaqiruv/daqiqa (`LLMRateLimited`, `app/llm/limits.py`). Keshdan javob va bloklangan chaqiruv limitga kirmaydi (limit faqat provayder urinishlariga).
- Cheklov: rezerv va limiter jarayon xotirasida (bitta process); restartda nolga tushadi, haqiqiy sarf esa DB'da. Ko'p process bo'lsa DB-darajali rezerv kerak.
- Xatoda narx (L-2): `LLMProviderError.usage` bo'lsa aniq; yo'q va `maybe_billed` (timeout/5xx/tarmoq) bo'lsa taxminiy narx (konservativ) yoziladi; 4xx (408 dan tashqari) bepul.
- Kirish chegarasi: `<input-ID>` delimiter har chaqiruvda tasodifiy (system prompt statik, ID user xabarida; kesh kalitida yo'q); sezgir ma'lumot `app/llm/sanitize.py` da majburiy maskalanadi (M-4); kesh kaliti HMAC (`APP_ENCRYPTION_KEY` dan hosil qilingan tuz, L-6).

## Rad etilgan variantlar
- LiteLLM kabi umumiy proxy kutubxona: katta bog'liqlik yuzasi, narx jadvalini o'zi boshqaradi, supply-chain xavfi; bizga 3 adapter ~150 qator yetarli.
- Bitta kuchli model hamma uchun: cheap tasklar hajmining ~90% ini tashkil qiladi, narx 10-20x oshadi.
- Lokal LLM: VPS resursi yetmaydi.

## Oqibatlar
- `app/llm` modulida 3 adapter + router + budget + cache + usage (llm-engineer).
- Har task uchun golden test to'plami (fake provider bilan unit, real provider bilan qo'lda ishga tushiriladigan eval skripti, CI'da emas).
