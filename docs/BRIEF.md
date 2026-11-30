# BRIEF (egasi talablari, qisqartirilgan to'liq nusxa)

## Operatsion qaror (egasidan, eng yangi)
Productiongacha egasidan ruxsat SO'RAMA. Faqat zarur narsalarni so'ra (token, API kalit, OAuth yaratish kabi faqat egasi qila oladigan ishlar). Qolgan hamma qarorni o'zing qabul qil va ADR/OPEN_QUESTIONS'ga yoz. Production deploy, haqiqiy ariza yuborish (AUTO_APPLY yoqish) va ma'lumotni qaytarmas o'chirish: oldin so'ra.

## Mahsulot
Bitta egasi uchun Telegram yordamchi bot. Timezone Asia/Tashkent; DBda UTC, foydalanuvchiga Asia/Tashkent. Narx maqsadi: oyiga ~$5-10 yoki kamroq. Multi-user, web dashboard, to'lovlar: qurma, lekin kod keyin kengayishga qulay bo'lsin.

## Funksiyalar
- F1 Gmail digest: read-only; yangi xatlarni muhim/boshqa/ignore ga ajrat; bank/OTP/parol-tiklash xatlari LLM'ga HECH QACHON ketmaydi (lokal filtr).
- F2 Ish qidirish (hh.uz): rasmiy API/ToS'ni tekshir; ariza API'si yo'q bo'lsa "topish+baholash+qoralama+havola". Pipeline: fetch -> qoidaviy filtr -> LLM match score (resume bo'yicha) -> yuqori ballga qisqa cover letter -> Telegram [Send/Skip]. AUTO_APPLY sukut bo'yicha OFF; ball chegarasi sozlanadi. Kunlik limit, dedup, hech qachon ikki marta ariza yo'q. Kunlik arizalar ro'yxati; Gmail orqali javob/taklifni aniqlab darhol xabar.
- F3 Moliya: matn/ovoz ("taksi 25000", "maosh 5 mln") -> summa, valyuta (UZS), kategoriya, kirim/chiqim; ishonch past bo'lsa [Confirm]/[Edit]. Kategoriya limitlari, 80%/100% alert. Haftalik/oylik hisobot + matplotlib diagramma. Ro'yxat/tahrir/o'chirish, CSV. Humo avtomatizatsiyasi keyingi ixtiyoriy faza: (a) MTProto userbot, (b) Android bildirishnoma/SMS webhook, (c) qo'lda. Faqat taqqoslash hujjati; qurma. Karta raqami/CVV saqlama.
- F4 Eslatmalar: tabiiy til (matn+ovoz), LLM FAQAT bir marta parse qiladi, keyin rejalashtirish sof kod. Standart offsetlar: 1 kun oldin, 1 soat oldin, vaqtida. list/snooze/done/delete.
- F5 Qaydlar: "Saqla: ..." + FTS qidiruv (SQLite FTS5), ixtiyoriy teglar.
- F6 Monitoring: URL uptime (5-10 daqiqa), N ketma-ket xato + cooldown, tiklanish alerti. GitHub (REST, fine-grained read-only token): yangi issue/PR, failed workflow.
- F7 Hisobotlar: 08:00 ertalabki (ob-havo, bugungi vazifalar, muhim xatlar, yangi vakansiyalar, kecha xarajati); 20:00 kechki (kun xulosasi, bugungi xarajat vs byudjet, bajarilmagan vazifalar, ertangi eslatmalar, ariza statuslari). Vaqt buyruq bilan sozlanadi. Ob-havo: kalitsiz bepul provayder (shartlarni tekshir).

## Xavfsizlik (qat'iy)
Faqat egasi numeric Telegram ID (env); boshqalar jimgina e'tiborsiz + log (mazmunsiz). Sirlar faqat env, startda validatsiya (pydantic-settings). Gmail faqat read-only, tokenlar shifrlangan. OAuth testing vs production token muddati nuansini hujjatla (VERIFY). INFO darajada xat tanasi/token/summa loglanmasin. Prompt-injection: email/vacancy/veb matn ishonchsiz; LLM asbobsiz, faqat sxema bilan tasdiqlangan JSON. Bog'liqliklar pinlangan, pip-audit CI'da. Shifrlangan jadval backup + restore ko'rsatmasi, bir marta sinalgan.

## Stack
Python 3.12, uv yoki pip-tools; aiogram 3.x long polling; SQLite WAL + SQLAlchemy 2.x + Alembic (Postgres-mos); APScheduler yoki DB-driven due-checker (ADR bilan tanla); httpx async + retry/backoff/timeout; LLM wrapper provayderga bog'liq emas (env), Pydantic JSON, token/narx logi, oylik byudjet cheklovi; STT interfeys ortida; matplotlib; ruff, mypy (core strict), pytest+pytest-asyncio, coverage>=80% core; Docker+compose, GitHub Actions; JSON logging, /health, crash heartbeat, xato alertlari.

Repo tuzilishi: app/{core,bot,llm,modules/{gmail,jobs,finance,reminders,notes,monitoring,reports},scheduler}, tests/, migrations/, docs/{ARCHITECTURE.md,ADR/,RUNBOOK.md,SECURITY.md,OPEN_QUESTIONS.md,COSTS.md,handoff/}, docker/, .github/workflows/.

## LLM xarajat intizomi
Qoidaviy pre-filtr -> kesh (kontent xeshi) -> kesh kirishlar (email: subject+sender+~500 belgi) -> arzon model klassifikatsiya/ekstraksiya, kuchliroq model faqat cover letter -> batch, strict max_tokens -> oylik byudjet cheklovi (80% ogohlantirish, 100% nomuhim LLM o'chadi) -> /cost buyrug'i.

## Maxfiylik
Minimal saqlash. Email: faqat message ID, sender, subject, tasnif, qisqa xulosa. /wipe tasdiq bilan. Retention sozlamalari. docs/SECURITY.md: qaysi ma'lumot qaysi uchinchi tomonga (Telegram, Google, LLM, hh) ketishi.

## Fazalar
0 Dizayn; 1 Poydevor; 2 Eslatma/qayd/hisobot skeleti; 3 Moliya; 4 Gmail; 5 Ish (avval faqat o'qish, keyin yuborish); 6 Monitoring; 7 Humo variantlari (hujjat); 8 Qattiqlashtirish va production (deploy faqat egasi ruxsati bilan).
Har faza oxiri: testlar yashil, lint/type toza, security-reviewer + code-reviewer o'tgan, qisqa hisobot (o'zbekcha).

## Done mezonlari
Talab ssenariy bilan namoyish; unit+integration testlar; chekka holatlar (timezone/DST, restart, dublikat, API xato, bo'sh natija, noto'g'ri LLM chiqishi); repoda sir yo'q; .env.example yangi; tip/lint toza; handoff va VERIFY ro'yxati; reviewer tasdiqlari.
