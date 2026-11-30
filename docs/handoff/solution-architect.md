# Handoff: solution-architect (Faza 0)

Sana: 2026-11-30. Feature kodi yozilmadi (faqat hujjatlar).

## Nima qilindi
| Fayl | Mazmun |
|---|---|
| `docs/ARCHITECTURE.md` | Kontekst, qatlamlar (handler -> service -> repository + adapterlar), modullar/chegaralar/egasi agentlar, ma'lumot oqimlari (xabar, eslatma, Gmail, jobs, moliya, monitoring, hisobot), kesishuvchi masalalar, multi-user tayyorlik joylari, qabul qilingan standartlar S1-S24 |
| `docs/DB_SCHEMA.md` | Mermaid ERD + har jadval izohlari, UNIQUE/indekslar, FTS5, pul/vaqt konvensiyalari |
| `docs/ADR/0001-scheduler.md` | DB-driven due-checker (APScheduler rad: pickle jobstore, ikki haqiqat manbai, 4.x alpha) |
| `docs/ADR/0002-stt.md` | Provayder API (OpenAI gpt-4o-mini-transcribe yoki Gemini), lokal model yo'q |
| `docs/ADR/0003-hosting.md` | Hetzner CPX02 HEL1 €5.49 + Docker + swap |
| `docs/ADR/0004-llm-provider.md` | O'z wrapper, task->tier, standart modellar 3 provayder uchun, byudjet siyosati |
| `docs/ADR/0005-sqlite-to-postgres.md` | Postgres-mos qoidalar va migratsiya rejasi |
| `docs/ADR/0006-jobs-source.md` | hh: applicant ariza API yo'q -> email alert manba + qo'lda ariza |
| `docs/SECURITY.md` | STRIDE, aktivlar, uchinchi tomon ma'lumot oqimi jadvali, prompt-injection, Google OAuth Testing/Production nuansi |
| `docs/COSTS.md` | Oylik ≈ $8-8.5 (VPS $6.37 + LLM ~$1.4 + STT ~$0.23), farazlar, muqobillar, manbalar |
| `docs/research/hh.md` | OpenAPI spec tahlili + 403 amaliy tekshiruv |
| `docs/OPEN_QUESTIONS.md` | Faqat owner bajaradigan ishlar (Q1-Q13) + ichki VERIFY egalari + standartlar |

## Boshqa agentlar uchun asosiy ko'rsatmalar
- **backend-core-engineer:** `ARCHITECTURE.md` 3, 4, 8-bo'limlar; `DB_SCHEMA.md` konvensiyalari (UTC TypeDecorator, BigInteger pul, naming_convention, `render_as_batch`); `Clock` protokoli; owner guard; redaction filter.
- **scheduler-reminders-engineer:** `ADR/0001` claim/lease/misfire qoidalari; `reminder_fires` UNIQUE.
- **llm-engineer:** `ADR/0004` (tools yo'q, Pydantic validatsiya, kesh kaliti, byudjet tier'lari; Claude 5.x da effort=low), `ADR/0002`.
- **integrations-engineer-gmail:** `SECURITY.md` 6-bo'lim (invalid_grant -> reauth holati), lokal filtr fail-closed, body saqlanmaydi.
- **integrations-engineer-jobs:** `ADR/0006`, `research/hh.md`; `applications` UNIQUE(user_id, vacancy_id); hech qanday avto-submit/scraping.
- **finance-engineer:** qoidaviy parser birinchi, `idempotency_key`, karta maskalash, matplotlib executor'da.
- **monitoring-engineer:** threshold/cooldown/recovery, ETag.
- **devops-engineer:** `ADR/0003`, backup (`age`, private key serverda emas), memory limit 700 MB, non-root konteyner.

## # VERIFY ro'yxati
1. Google "Personal mode" mavjudligi; unverified "In production" + restricted scope bilan 7 kunlik cheklov qo'llanmasligi.
2. Gmail metadata'da `Authentication-Results` header.
3. hh applicant API yopilishining rasmiy e'loni; dev.hh.ru developer agreement; jismoniy shaxs token olishi; hh.uz email xabarnoma formati.
4. Anthropic audio input qabul qilmasligi; STT o'zbek sifati; Gemini audio token/sek.
5. Claude 5.x thinking tokenlari effort=low da; provayderlar data retention/training siyosati.
6. `croniter` holati; SQLite FTS5 `remove_diacritics 2`; `aiosqlite` pin.
7. Telegram `callback_data` 64 bayt.
8. Hetzner QQS; EUR/USD kursi; Gmail API kvota; UZS minor unit (ISO 4217); GitHub fine-grained token max muddati; healthchecks.io bepul tarifi.
9. Model nomlari/narxlar implementatsiya kunida qayta tekshirilsin.

## Faza 2: SECURITY.md yangilandi (2026-11-30)
- `docs/SECURITY.md` "Faza 0" dan "Faza 2" haqiqiy holatiga qayta yozildi (faqat hujjat, kod yo'q). Manba: security-reviewer Faza 1/2 sharhlari ("SECURITY.md muvofiqligi" jadvali), boshqa handofflar, RUNBOOK 7, kod grep bilan tekshirildi.
- Har band holat bilan belgilandi: `amalda` / `talab` / `reja`.
- Yangi bo'limlar: 3.1 ma'lumot oqimi (Telegram; LLM faqat `reminder_parse`, qoidaviy ishonch < 0.8 bo'lganda, maskalangan <=1000 belgi; qaydlar LLM'ga ketmaydi; Open-Meteo lat/lon 2 xona + `timezone` + umumiy UA), 3.2 backup va tashqi saqlash (egasi tanlovi), 7 `/wipe` oqimi, 7.2 oxirgi backup yangiligi talabi (fail-closed, > 26 soat -> rad), 7.3 backuplarda 8 haftagacha qolish, 7.4 FTS5 qoldiqlari, 8 log redaction va `exc_frames`, 9 owner-only + private chat, 10 byudjet qo'riqchisi, 11 ochiq xavflar (M-4 qoldig'i Gmail fazasigacha).
- Muhim: 7.2 **talab**, kodda hali ulanmagan (`WipeFlow(backup=None)`, P2-M2). Variant (c) minimal talab sifatida yozildi; (a)/(b) egasi tanlasa ADR bilan.
- ARCHITECTURE.md:198, :200, S18 hali eski (7 kun lokal + haftalik Telegram, "oldin avtomatik backup"); haqiqat: 14 kunlik + 8 haftalik, Telegram document qilinmagan, wipe oldidan yangilik tekshiruvi. Keyingi ARCHITECTURE yangilanishida moslash kerak.

## Ochiq xavflar
- **P2-M2 / P2-M1** (SECURITY.md 11): prod'da `/wipe` ishlatilishidan oldin yopilishi shart.
- **hh integratsiyasi asosiy qiymatining bir qismini yo'qotdi**: avto-ariza imkonsiz; email-alert manbasi hh.uz funksiyasiga bog'liq (tasdiqlanmagan). Agar xabarnoma bo'lmasa — faqat qo'lda manba qoladi.
- **Google OAuth token muddati**: noto'g'ri publishing status bilan Gmail har 7 kunda uziladi; kod reauth oqimini albatta qo'llashi kerak.
- **1 GB RAM**: matplotlib + Python OOM xavfi; kuzatish va kerak bo'lsa CPX12 (byudjetdan oshadi).
- **LLM narxi/model nomlari tez o'zgaradi** (masalan Gemini 3.8 Flash narxi 2027-01-01 dan 2x).
- **STT o'zbek sifati** noma'lum: ovozdan moliya yozuvlari har doim [Confirm] bilan.
- At-least-once yuborish: juda kam holatda dublikat eslatma mumkin (qabul qilingan).
