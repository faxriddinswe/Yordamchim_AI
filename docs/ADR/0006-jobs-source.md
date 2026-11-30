# ADR-0006: Ish qidirish manbasi va ariza yuborish (hh.uz)

- Holat: **Qabul qilindi** (2026-11-30). Tadqiqot: `docs/research/hh.md`.

## Kontekst
BRIEF F2: hh.uz dan vakansiyalarni olish, baholash, cover letter, [Send/Skip]. Rasmiy API/ToS tekshirilishi shart; ariza API'si bo'lmasa "topish + baholash + qoralama + havola".

## Topilmalar (qisqa, batafsil `research/hh.md`)
- Joriy rasmiy OpenAPI spetsifikatsiyasida (https://api.hh.ru/openapi/specification/public, 2026-11-30 yuklab olindi) **soiskatel (applicant) nomidan vakansiyaga otklik yuborish metodi yo'q** (`POST /negotiations` yo'q; `/negotiations` da faqat GET). Resume metodlari (`/resumes/mine`) ham yo'q.
- `GET /vacancies` tokensiz so'rovga **403 forbidden** qaytardi (2026-11-30, `host=hh.uz`). Spetsifikatsiya: tokensiz "birinchi so'rovdan keyin captcha" va "natija avtorizatsiya turiga bog'liq".
- Uchinchi tomon manbalari (Habr) applicant API 2025-12-15 dan yopilganini aytadi — rasmiy e'lon topilmadi (# VERIFY).
- Scraping (sayt HTMLni avtomatik yig'ish) ToS bilan zid bo'lishi ehtimoli yuqori va captcha/IP bloklash bilan himoyalangan — rad etiladi.

## Qaror
1. **Asosiy manba: hh.uz saqlangan qidiruv (avtoqidiruv) email-xabarnomalari**, owner'ning Gmail'iga keladi, bot uni `gmail` moduli orqali o'qiydi (read-only, allaqachon bor ruxsat). Xatdan vakansiya havolasi, nomi, kompaniya, maosh ajratiladi (HTML parser, qoidaviy). # VERIFY: hh.uz'da email xabarnoma funksiyasi va xat formati — owner bitta namuna xat bilan tasdiqlaydi.
2. **Ikkinchi manba: qo'lda** — owner bot'ga vakansiya matnini yoki havolasini yuboradi. Havola bo'lsa, bot sahifani **avtomatik yuklamaydi**; owner matnni nusxalaydi (ToS xavfisiz). # VERIFY: keyinroq bitta sahifani owner so'rovi bilan yuklash ToS bo'yicha ruxsat etilganmi.
3. **Uchinchi manba (ixtiyoriy, kelajak):** `HHApiClient` adapteri faqat owner dev.hh.ru'da ilova ro'yxatdan o'tkazib, `GET /vacancies` uchun token olsa yoqiladi (`HH_API_ENABLED=false` standart).
4. **Ariza yuborish: faqat qo'lda.** Bot cover letter qoralamasi + [Havolani ochish] + [Ariza qildim] + [Skip] tugmalarini beradi. [Ariza qildim] `applications.status=applied_manual`. `AUTO_APPLY` flag bor, lekin hech qanday adapter yo'q; brauzer avtomatlashtirish (Playwright) bilan avto-ariza **qurilmaydi** (ToS, akkaunt bloklanish xavfi).
5. Status kuzatish: hh'dan keladigan xatlar (taklif/rad/ko'rildi) Gmail orqali, `application_events` ga.

## Oqibatlar
- F2 "Send" tugmasi semantikasi "Ariza qildim (qo'lda)" ga o'zgaradi — BRIEF ruhiga mos ("ariza API'si yo'q bo'lsa ... havola").
- jobs moduli Gmail moduliga bog'liq (Faza 4 dan keyin Faza 5 — BRIEF tartibiga mos).
- Owner vazifasi: hh.uz'da saqlangan qidiruv(lar) va email xabarnomani yoqish (`OPEN_QUESTIONS.md` Q2).
