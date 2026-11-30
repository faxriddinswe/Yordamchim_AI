# COSTS: oylik xarajat modeli

> Narxlar rasmiy sahifalardan 2026-11-30 da tekshirildi (havolalar pastda). Tekshirilmagan qiymat `# VERIFY` bilan belgilangan. Maqsad: **<= $10/oy**.
> Valyuta kursi farazi: 1 EUR = 1.16 USD (# VERIFY, faqat taxmin uchun).

## 1. Xulosa

| Qator | Baza ssenariy (Anthropic) | Izoh |
|---|---|---|
| VPS Hetzner CPX02 (HEL1) | €5.49 ≈ **$6.37** (+QQS bo'lsa, # VERIFY) | `ADR/0003` |
| LLM (cheap + strong) | **~$1.4** (buffer bilan ~$1.8) | 3-bo'lim |
| STT | **~$0.23** | 75 daq/oy |
| Telegram Bot API | $0 | |
| Gmail API | $0 | kvota ichida (# VERIFY kunlik kvota) |
| GitHub REST | $0 | |
| Open-Meteo | $0 | non-commercial, <10k so'rov/kun |
| Backup (o'zimizniki, Telegram'ga) | $0 | Hetzner backup yoqilmaydi |
| Domen / TLS | $0 | kerak emas (long polling) |
| **Jami** | **≈ $8.0 – 8.5 / oy** | byudjet cap bilan LLM max $5 -> eng yomon holat ≈ $11.6 |

Muqobil ssenariylar:

| Ssenariy | Oylik |
|---|---|
| OpenAI kaliti (gpt-5-nano + gpt-5-mini) + VPS | ≈ $7.0 |
| Gemini paid (3.1-flash-lite + 3.8-flash) + VPS | ≈ $7.7 (2027-01 dan 3.8 flash narxi 2x: ≈ $8.0) |
| Owner kompyuteri (VPS'siz), Anthropic | ≈ $1.6 – 2.1 (+ elektr), lekin uptime kafolatsiz |
| RAM yetmasa CPX12 (€9.99 ≈ $11.6) + Anthropic | ≈ $13.4 — byudjetdan oshadi, faqat zarurat bo'lsa |

## 2. Foydalanish farazlari (owner bilan tasdiqlanmagan, standart)

| Faraz | Qiymat |
|---|---|
| Yangi email/kun | 40; 25% lokal filtrda to'xtaydi (sezgir/reklama) -> 30 LLM'ga, 10 tadan batch -> 3 chaqiruv/kun |
| Vakansiya/kun (email alertlardan) | 50 xom -> qoidaviy filtrdan 15 o'tadi -> LLM score (5 tadan batch) |
| Cover letter/kun | 2 (limit 5) |
| Moliya + eslatma xabarlari/kun | 15, ~50% qoidaviy parser bilan LLM'siz (hisobda 100% deb olindi — konservativ) |
| Ovozli xabar/kun | 10 x 15s = 2.5 daq/kun = 75 daq/oy |
| Intent LLM chaqiruvlari | ~7/kun |
| Kesh hit | 0% deb olindi (konservativ); haqiqatda email qayta yuborishlar va vakansiya dublikatlari kesh beradi |
| Thinking tokenlari | Claude 5.x modellarida adaptive thinking standart yoqilgan; effort `low` bilan har chiqaruvga +~300 token deb olindi (# VERIFY o'lchash bilan) |
| Tokenizer | Claude 4.7+ tokenizer ~30% ko'proq token beradi (rasmiy pricing sahifasi) — quyidagi token sonlari shuni hisobga olgan holda yaxlitlangan |

## 3. LLM hisob-kitobi (Anthropic: cheap = Claude Haiku 5.5 $0.10/$0.50; strong = Claude Sonnet 5.5 $2/$10 per 1M token)

| Task | Chaqiruv/oy | Input token/chaqiruv | Output token/chaqiruv (thinking bilan) | Input/oy | Output/oy | Model | $/oy |
|---|---|---|---|---|---|---|---|
| email_classify (batch 10) | 90 | 3 100 | 900 | 279k | 81k | Haiku 5.5 | 0.07 |
| vacancy_score (batch 5) | 90 | 6 000 | 1 050 | 540k | 95k | Haiku 5.5 | 0.10 |
| cover_letter | 60 | 3 000 | 1 200 | 180k | 72k | Sonnet 5.5 | 1.08 |
| finance/reminder parse | 450 | 600 | 200 | 270k | 90k | Haiku 5.5 | 0.07 |
| intent_classify | 200 | 400 | 60 | 80k | 12k | Haiku 5.5 | 0.01 |
| application_reply_classify | 30 | 800 | 100 | 24k | 3k | Haiku 5.5 | <0.01 |
| day_summary (ixtiyoriy) | 30 | 2 000 | 400 | 60k | 12k | Haiku 5.5 | 0.01 |
| **Jami** | | | | ~1.43M | ~0.37M | | **≈ $1.35** |

Xulosa: xarajatning ~80% i cover letter (strong model). Agar byudjet tor bo'lsa, birinchi dastak — cover letter'ni ham cheap tier'da yozish yoki kunlik limitni kamaytirish.

Boshqa provayderlarda xuddi shu hajm (taxminiy):
- OpenAI: cheap `gpt-5-nano` ($0.05/$0.40) ≈ $0.17; strong `gpt-5-mini` ($0.25/$2.00) ≈ $0.19 -> **≈ $0.4**.
- Gemini paid: cheap `gemini-3.1-flash-lite` ($0.25/$1.50) ≈ $0.73; strong `gemini-3.8-flash` ($0.75/$3.75) ≈ $0.41 -> **≈ $1.1** (2027-01-01 dan strong $1.50/$7.50 -> ≈ $1.5).
- Eslatma: model sifati farq qiladi; narx yagona mezon emas (`ADR/0004` afzallik tartibi).

## 4. STT
- 75 daq/oy x $0.003 (OpenAI `gpt-4o-mini-transcribe`) = **$0.23**.
- Gemini flash-lite audio $0.50/1M audio token: audio token/sekund nisbati # VERIFY; taxminan ~$0.01-0.05.

## 5. Byudjet himoyasi
- `LLM_MONTHLY_BUDGET_USD=3` (80% = $2.4 da ogohlantirish), `LLM_HARD_CAP_USD=5`. STT ham shu hisobga kiradi.
- Eng yomon holat: VPS $6.37 + $5 = **$11.37** (QQS'siz). Kutilgan holat ~$8.
- `/cost` buyrug'i haqiqiy sarfni `llm_usage` dan ko'rsatadi; 1-oy oxirida farazlar haqiqiy ma'lumot bilan qayta hisoblanadi (llm-engineer + solution-architect).

- Thinking headroom (max_tokens shifti, narx emas): cheap +300, strong +600 token, batchda bir marta (ADR-0004 3a). Haqiqiy sarf `llm_usage` da; shift faqat kesilishdan saqlaydi.
- Kesh keshlangan javobni byudjet tekshiruvidan OLDIN beradi: 100% byudjetda ham bepul keshdan javob qaytadi.

## 6. Manbalar (tekshirilgan 2026-11-30)
- Anthropic: https://platform.claude.com/docs/en/about-claude/pricing — Haiku 5.5 $0.10 / $0.50 (<=100k prompt; >100k: $0.50 / $2.50), Sonnet 5.5 $2 / $10, Batch -50%.
- OpenAI: https://developers.openai.com/api/docs/pricing — gpt-5-nano $0.05 / $0.40, gpt-5-mini $0.25 / $2.00, gpt-4o-mini-transcribe $0.003/daq, whisper $0.006/daq.
- Google: https://aistudio.google.com/docs/pricing — gemini-3.1-flash-lite $0.25 (audio $0.50) / $1.50; gemini-3.8-flash $0.75 / $3.75 2026-12-31 gacha, keyin $1.50 / $7.50; free tier kontentni mahsulotni yaxshilashga ishlatadi.
- Hetzner: https://www.hetzner.com/cloud/regular-performance/ — CPX02 1 vCPU / 1 GB / 20 GB NVMe, HEL1 €5.49/oy excl. VAT, IPv4 kiritilgan.
- Open-Meteo: https://open-meteo.com/en/terms — non-commercial bepul, <10 000 so'rov/kun, CC BY 4.0 attribution.

## 7. # VERIFY
- EUR/USD kursi; Hetzner QQS O'zbekiston jismoniy shaxsi uchun.
- Claude 5.x thinking tokenlari effort=low da haqiqiy hajmi.
- Gemini audio token/sekund.
- Gmail API kunlik kvota (shaxsiy foydalanish uchun yetarliligi deyarli aniq, lekin raqam tekshirilmagan).
- Narxlar implementatsiya kunida qayta tekshiriladi (`app/llm/pricing.py` dagi `# source` izohlari).
