# OPEN QUESTIONS

> Bu ro'yxatda **faqat egasi (owner) bilishi yoki qilishi SHART** bo'lgan narsalar bor. Boshqa barcha qarorlar standart sifatida qabul qilingan (pastdagi "Qabul qilingan standartlar" va `ARCHITECTURE.md` 10-bo'lim). Owner javob bermaguncha jamoa standartlar bilan ishlayveradi; har savolda "javob yo'q bo'lsa nima bo'ladi" yozilgan.
> Sirlarni (token/kalit) chatga YOZMANG — faqat serverdagi `.env` ga qo'ying.

## A. Owner'dan ma'lumot kerak

| # | Savol | Qachon kerak | Javob bo'lmasa |
|---|---|---|---|
| Q1 | **Resume** (matn yoki PDF): tajriba, ko'nikmalar, til, maqsadli lavozim | Faza 5 | Jobs moduli faqat qoidaviy filtr bilan ishlaydi, score/cover letter o'chiq |
| Q2 | **Ish filtrlari**: kalit so'zlar, istisno so'zlar, shahar/remote, minimal maosh (UZS yoki USD), tajriba darajasi, bandlik turi. Hamda hh.uz'da saqlangan qidiruv + email xabarnoma yoqish va bitta namuna xatni ko'rsatish (`ADR/0006`) | Faza 5 | Jobs moduli ingest qilmaydi |
| Q3 | **Moliya kategoriyalari va limitlari**: standart ro'yxat (`ARCHITECTURE.md` S5) mosmi; qaysi kategoriyaga oylik limit (UZS) | Faza 3 | Standart kategoriyalar, limitsiz (budget alert yo'q); keyin `/budget` buyrug'i bilan qo'shiladi |
| Q4 | **Qaysi LLM provayder kalitingiz bor/ochasiz**: Anthropic, OpenAI, Google Gemini (faqat paid/billing yoqilgan). Ovoz uchun OpenAI yoki Gemini kaliti kerak (Anthropic audio qabul qilmaydi, # VERIFY). Tavsiya: Anthropic (LLM) + OpenAI (STT) yoki bitta OpenAI kaliti (ikkalasi uchun, eng arzon) | Faza 1 oxiri | LLM o'chiq: faqat qoidaviy parserlar, ovoz o'chiq |
| Q5 | **Hisobot vaqtlari**: 08:00 / 20:00 mosmi | ixtiyoriy | 08:00 / 20:00; keyin `/report_time` bilan o'zgartirasiz |
| Q6 | Monitoring qilinadigan **URL'lar** ro'yxati va kuzatiladigan **GitHub repo'lar** | Faza 6 | Monitoring bo'sh; bot orqali `/monitor_add` bilan qo'shasiz |

## B. Faqat owner bajara oladigan ishlar

| # | Vazifa | Qadamlar (qisqa) | Qachon |
|---|---|---|---|
| Q7 | **Telegram bot token** | Telegram'da @BotFather -> `/newbot` -> nom va username -> tokenni serverdagi `.env` ga `TELEGRAM_BOT_TOKEN=` sifatida. Tavsiya: `/setjoingroups` -> Disable | Faza 1 |
| Q8 | **Owner Telegram numeric ID** | Masalan @userinfobot'ga yozing yoki bot ishga tushgach `/whoami` (log'da ham ko'rinadi). `.env`: `OWNER_TELEGRAM_ID=` | Faza 1 |
| Q9 | **Google OAuth client yaratish** (Gmail read-only) | 1) https://console.cloud.google.com -> yangi project. 2) "APIs & Services -> Library" -> **Gmail API** -> Enable. 3) "OAuth consent screen" (Google Auth Platform): agar **Personal mode** taklif qilinsa — uni tanlang; aks holda User type **External**, app nomi, support email, o'z emailingizni test user qilib qo'shing. 4) Scopes: faqat `https://www.googleapis.com/auth/gmail.readonly`. 5) "Credentials -> Create credentials -> OAuth client ID" -> Application type **Desktop app** -> JSON'ni yuklab oling (serverga `secrets/google_client.json`, repoga EMAS). 6) Sinovdan keyin "Publishing status" ni **In production** ga o'tkazing (verifikatsiyaga yubormang) — aks holda token har 7 kunda tugaydi (`SECURITY.md` 6-bo'lim). 7) Birinchi ulanishda "Google hasn't verified this app" ekranida "Advanced -> Go to ... (unsafe)" — bu sizning o'z ilovangiz. # VERIFY: konsol menyu nomlari o'zgargan bo'lishi mumkin | Faza 4 |
| Q10 | **Hetzner akkaunt** (yoki boshqa hosting rozilik) | hetzner.com -> akkaunt, to'lov kartasi; SSH public key'ni berasiz. Server yaratishni devops qiladi, lekin **production deploy faqat sizning ruxsatingiz bilan** | Faza 8 (dev sizning kompyuteringizda) |
| Q11 | **GitHub fine-grained token** (read-only) | GitHub -> Settings -> Developer settings -> Fine-grained tokens -> Generate: Repository access = faqat kerakli repo'lar; Permissions: Issues: Read, Pull requests: Read, Actions: Read, Metadata: Read. Muddat: maksimal ruxsat etilgan (eslatma qo'yamiz). `.env`: `GITHUB_TOKEN=` | Faza 6 |
| Q12 | **LLM/STT API kalitlari** (Q4 javobiga qarab) | Provayder konsolida kalit yarating, **oylik spend limit** qo'ying (masalan $5), `.env` ga qo'ying | Faza 1 oxiri |
| Q13 | **Backup shifrlash kaliti** | `age-keygen` bilan kalit juftligi; **private key'ni parol menejerida saqlang** (serverda emas), public key `.env`: `BACKUP_AGE_RECIPIENT=`. Devops buyruqni tayyorlab beradi | Faza 1 |

## C. Owner ruxsati kerak (BRIEF bo'yicha, kelajakda)
- Production deploy (Faza 8).
- `AUTO_APPLY` yoqish (hozir hh uchun texnik imkoni yo'q, `ADR/0006`).
- Ma'lumotni qaytarmas o'chirish (`/wipe` dan tashqari har qanday migratsiya bilan o'chirish).

## D. Jamoa ichki # VERIFY (owner javobi shart emas, mas'ul agent tekshiradi)
| Mavzu | Mas'ul |
|---|---|
| Google "Personal mode" va unverified production + restricted scope token muddati | integrations-engineer-gmail |
| Gmail metadata'da `Authentication-Results` header | integrations-engineer-gmail |
| hh applicant API yopilishining rasmiy e'loni; dev.hh.ru shartlari; jismoniy shaxsga token | integrations-engineer-jobs |
| hh.uz email avtoqidiruv xat formati | integrations-engineer-jobs (owner namunasi bilan) |
| STT o'zbek sifati (5-10 namuna), Gemini audio token/sek | llm-engineer |
| Claude 5.x thinking tokenlari effort=low da; provayder data retention siyosatlari | llm-engineer, security-reviewer |
| ~~`croniter` qo'llab-quvvatlanishi yoki o'z oddiy parserimiz~~ YOPILDI: o'z parseri (`app/scheduler/schedule.py`), croniter ishlatilmaydi | scheduler-reminders-engineer |
| SQLite FTS5 `remove_diacritics 2` versiyasi Docker image'da | backend-core-engineer |
| Telegram `callback_data` 64 bayt | bot-ux-engineer |
| Hetzner QQS, EUR/USD | devops-engineer |
| GitHub fine-grained token max muddati | monitoring-engineer |
| Gmail API kvota; UZS minor unit | integrations-engineer-gmail, finance-engineer |

## E. Qabul qilingan standartlar (owner'dan so'ralmagan)
To'liq jadval: `ARCHITECTURE.md` 10-bo'lim (S1-S24). Qisqacha:
- Scheduler: DB-driven due-checker (`ADR/0001`). STT: provayder API (`ADR/0002`). Hosting: Hetzner CPX02 (`ADR/0003`). LLM: wrapper, cheap/strong tier, byudjet $3 / hard cap $5 (`ADR/0004`). DB: SQLite -> Postgres yo'li (`ADR/0005`). Jobs: email-alert manba, faqat qo'lda ariza (`ADR/0006`).
- Eslatma offsetlari -1 kun / -1 soat / 0; hisobotlar 08:00 / 20:00; valyuta UZS (minor units); budget alert 80/100%; moliya confirm chegarasi 0.8; Gmail har 10 daq; jobs score >= 70, kuniga 5 qoralama; monitoring 5 daq / 3 xato / 30 daq cooldown; retention: email 90 kun, LLM kesh 30 kun, vakansiyalar 60 kun; backup kunlik shifrlangan; bot tili o'zbek (lotin).

## E. llm-engineer # VERIFY (2026-11-30, mas'ul: llm-engineer)
| Mavzu | Holat |
|---|---|
| Real API bilan adapterlar (reasoning_effort/thinking_level/output_config qiymatlari) | birinchi kalit kelganda tekshiriladi (Q4/Q12) |
| Model nomlari/narxlar/cached-input narxlari | `app/llm/pricing.py`, `router.py` — provayder sahifasidan qayta tekshirish |
| Thinking token headroom (500) | 1-oy loglari bilan |
| `application_reply_classify` kritikmi | hozir nomuhim (ADR'da ko'rsatilmagan) — solution-architect tasdiqlasin |
| LLM kesh retention (TTL 30 kun) email xulosalari uchun | egasi/security: siyosat qiymati; `purge_expired_llm_cache` scheduler'ga ulanishi kerak |
| `maybe_billed` (4xx bepul, timeout/5xx haq olinishi mumkin) | provayder shartlaridan tasdiqlanmagan (L-2) |
| Parser promptlari (reminder_parse/finance_parse v2) real modelda sinalmagan | `python -m tests.eval.run --live` bilan aniqlik o'lchanishi kerak (kalit kerak, ~$0.02 taxmin); natija bo'yicha prompt/model tuzatiladi (llm-engineer) |
| Sxema v2 (strict JSON Schema) real providerlarda rad etilmasligi: `list[enum]`, `tz` satr, `multiplier` enum | birinchi live eval chaqiruvida tekshiriladi (# VERIFY) |

## F. scheduler-reminders-engineer # VERIFY (2026-11-30)
| Mavzu | Holat |
|---|---|
| Open-Meteo shartlari (non-commercial <10k/kun, CC BY 4.0) | Tekshirildi (open-meteo.com/en/terms) va jonli so'rov bilan javob shakli tasdiqlandi; "shaxsiy loyiha = non-commercial" talqini egasiga tegishli (hisobotda attribution bor) |
| SIGTERM (Docker stop) `asyncio.run` da toza to'xtatishni ishga tushirmaydi => keyingi startda "crash heartbeat" xabari keladi | backend-core/devops: `loop.add_signal_handler(SIGTERM, ...)` qo'shish tavsiya (main.py) |
| `send_message` egasi botga hech yozmagan bo'lsa rad etiladi (eslatma/hisobot/alert) | Real Telegram bilan sinalmadi |
| Eslatma xabari tugmalari (Snooze/Done/Delete) | bot-ux: `TelegramNotifier(reminder_markup=...)` |
| LLM `ReminderOutput.tz` maydoni e'tiborsiz (user tz ishlatiladi) | llm-engineer bilan kelishilgan farazga qarang handoff |
| Report/maintenance retention: `llm_usage` 400 kun, tugagan eslatmalar 90 kun, bajarilgan bir martalik joblar 7 kun | qiymatlar kodda; `settings` orqali sozlash keyingi qadam |

## G. finance-engineer # VERIFY (2026-11-30)
| Mavzu | Holat |
|---|---|
| UZS minor unit = 2 | YOPILDI: SIX ISO 4217 `list-one.xml` (`CcyMnrUnts=2`) va Wikipedia ISO 4217 jadvali. Amalda tiyin muomalada yo'q, shuning uchun UI faqat tiyin nolga teng bo'lmasa ko'rsatadi |
| Qoidaviy parser kalit so'zlari (`app/modules/finance/defaults.py`) uz/ru/en subset, real foydalanishda to'ldiriladi; "5k" kabi kategoriyasiz xabar doim tasdiq so'raydi | Egasi 1-2 haftalik haqiqiy xabarlar bilan sinaydi (OPEN: qaysi so'zlar kategoriyasiz qolyapti) |
| LLM `finance_parse` v2 real modelda sinalmagan (kalit yo'q); qoidaviy parser birinchi qatlam, LLM faqat summa bor, lekin ishonch < 0.8 bo'lganda | `python -m tests.eval.run --live` (llm-engineer) |
| Q3 (kategoriya/limit): javob yo'q — standart 13 kategoriya, limit YO'Q (alert yo'q); `/budget` orqali qo'shiladi | Q3 javobi kelganda `set_budget` bilan o'rnatiladi |
| `send_photo` (hisobot diagrammasi) `TelegramNotifier`da yo'q: haftalik/oylik hisobot hozir faqat matn yuboradi | bot-ux/scheduler: `TelegramNotifier.send_photo(telegram_user_id, photo: bytes, caption) -> int | None` qo'shsin (handoff/finance-engineer.md) |
| matplotlib 3.11.2 + numpy 2.5.5 + pillow 13.0.0 (image +~80 MB), read-only konteynerda `MPLCONFIGDIR=/tmp/mplconfig` (tmpfs `/tmp` noexec — shrift keshi uchun yetarli) | docker image'da real build bilan sinalmadi (# VERIFY, devops) |
| Humo avtomatlashtirish variantlari | `docs/research/humo-options.md` (faqat taqqoslash; egasi tanlamaguncha qurilmaydi). Humo SMS/push/bot xabar formatlari TEKSHIRILMAGAN (egasi namunasi kerak) |

## G. integrations-engineer-gmail # VERIFY (2026-11-30, Faza 4)
Haqiqiy Google client yo'q: hammasi fake Gmail klienti bilan sinalgan; haqiqiy chaqiruv sinalmagan.
| Mavzu | Holat |
|---|---|
| Google **Personal** audience mavjudligi | RASMIY hujjatda bor (support.google.com/cloud/answer/15549945: verifikatsiya/100 cheklov/7 kunlik token yo'q; tanlov doimiy). Egasining konsolida taklif qilinishi (# VERIFY, Q9) |
| Telegram orqali ulash (havola + loopback manzilni yuborish) | OOB bekor (rasmiy); device flow `gmail.readonly` ni QO'LLAMAYDI (rasmiy ro'yxat: email/openid/profile/drive.appdata/drive.file/youtube). Loopback manzilni qo'lda yuborish texnik jihatdan loopback oqimining varianti, haqiqiy client bilan sinalmagan; CLI `auth` zaxira |
| `access_type=offline` + `prompt=consent` desktop client'da | Hujjatda installed app uchun refresh token "doim" qaytariladi; parametrlar zararsiz deb qo'shilgan, sinalmagan |
| `In production` unverified + restricted scope token muddati | Hujjat: faqat Testing+External 7 kun. Production'da 7 kunsiz ishlashi hujjatdan kelib chiqadi; amalda kuzatilmagan |
| Gmail `q=newer_than:Nd` (messages.list) | Gmail qidiruv sintaksisi; `messages.list` sahifasi `q`ni "Gmail search box bilan bir xil" deydi, `newer_than` nomi alohida tasdiqlanmagan |
| `format=metadata` javobida `snippet` | Hujjat aniq aytmaydi; amalda qaytadi deb faraz (Gmail API'da snippet har formatda). Real chaqiruvda tekshirish |
| `Authentication-Results` metadata header | `metadataHeaders` bilan so'raladi; Gmail har doim qo'shishi/formati tasdiqlanmagan. Faqat `auth_pass` belgisi (dkim/spf pass) hodisaga beriladi, jobs qaroriga ishonmaslik kerak |
| `CATEGORY_PURCHASES` label | Yangi Gmail "Purchases" kategoriyasi; nomi tasdiqlanmagan. Yumshoq sezgir belgi sifatida |
| yarl/aiohttp `params` ro'yxat qiymati (`labelIds=[INBOX]`) | yarl bilan sinalgan; haqiqiy Gmail bilan emas |
| Kvota | rasmiy: messages.get 20 birlik (metadata), list 5, history 2, profile 1; 6000 birlik/daq (user/loyiha). Limiter 4500/daq |
| LLM kesh retention (30 kun) email xulosalari uchun | o'zgarmadi; `llm_cache` kirishi maskalangan snippet'ni xesh sifatida saqlaydi (matn emas), `response` xulosa. Egasi qarori |

## H. bot-ux: moliya/Gmail handlerlari (2026-11-30)
- # VERIFY: `message.delete()` private chatda `/gmail code` xabarini real Telegram'da o'chirishi.
- # VERIFY: `answer_photo` (BufferedInputFile) va `answer_document` real Telegram'da; birinchi diagramma 1-2 s.
- Savol (egasi): erkin matn "summa + kalit so'z" avtomatik moliyaga yoziladi (ishonch >= 0.8). Vaqt ishorasi bo'lsa so'raladi. Qoida: docs/handoff/bot-ux-engineer.md "Yo'naltirish qoidasi".

## I. integrations-engineer-gmail: Faza 3-4 xavfsizlik tuzatishlari (2026-11-30)
- # VERIFY: `Authentication-Results` shakli va authserv-id `mx.google.com` (jo'natuvchi autentifikatsiyasi `auth_pass`, P34-L3/M3). Noto'g'ri bo'lsa hamma muhim xat push'siz.
- # VERIFY: `POST /revoke` eski refresh token yangi tokenni ham bekor qiladimi (P34-L7; `GMAIL_REVOKE_OLD_ON_RECONNECT` standart o'chiq).
- # VERIFY: yangi qo'shilgan standart bank domenlari (octobank.uz va h.k.) egasining real xatlaridan tasdiqlansin.
- Savol (backend-core): `app/wiring.py` da `register_repository_wipe` har doim chaqirilsinmi (P34-L8a)? Tavsiya: ha.
