# Tadqiqot: HeadHunter (hh.uz) API — ariza, auth, limitlar

> Sana: 2026-11-30. Muallif: solution-architect. Xulosa qarori: `docs/ADR/0006-jobs-source.md`.

## Tekshirilgan manbalar
1. Rasmiy OpenAPI spetsifikatsiyasi: https://api.hh.ru/openapi/specification/public (YAML, ~1.35 MB, 2026-11-30 yuklab olindi va tahlil qilindi). Redoc: https://api.hh.ru/openapi/redoc (JS bilan render bo'ladi, WebFetch matnni ololmadi).
2. Rasmiy GitHub repo: https://github.com/hhru/api (README + `docs/`).
3. Bevosita so'rov: `GET https://api.hh.ru/vacancies?text=python&host=hh.uz&per_page=1` (tokensiz, `User-Agent` bilan).
4. Ikkilamchi (rasmiy emas): Habr maqolalari (https://habr.com/en/articles/976476, https://habr.com/en/articles/981764), Anti-Malware.ru yangiligi (https://www.anti-malware.ru/news/2026-08-12-111332/51002).
5. API foydalanish shartlari: https://dev.hh.ru/admin/developer_agreement — sahifa avtorizatsiyasiz/JS sababli **o'qib bo'lmadi** (# VERIFY qo'lda).

## Topilmalar

### 1. Ariza (otklik) yuborish API orqali ruxsat etiladimi?
- **Joriy rasmiy spetsifikatsiyada applicant nomidan vakansiyaga otklik yuborish metodi yo'q.** Tahlil: `/negotiations` yo'lida faqat `GET` (ro'yxat); `POST /negotiations` mavjud emas. `negotiation` so'zi bor yo'llar: `/negotiations`, `/negotiations/{id}` (GET/PUT), `/negotiations/{nid}/messages` (GET/POST), `/negotiations/response`, `/negotiations/read`, `/negotiations/phone_interview`, `/negotiations/{collection_name}/{nid}` (PUT — ish beruvchi kolleksiyasi), statistikalar — hammasi asosan **ish beruvchi** (employer) tomoni.
- `/resumes/mine` (applicant o'z rezyumelari) spetsifikatsiyada **yo'q**.
- "Соискатель" teglari bilan qolgan metodlar: `GET /me`, `POST/DELETE /token` (applicant avtorizatsiya), `GET /vacancies` (+ similar/related), `/negotiations` GET va xabarlar (teg "Переписка ... для соискателя").
- Uchinchi tomon manbalari: hh **2025-12-15 dan applicant (soiskatel) API'ni yopgan**, avto-otkliklar to'xtagan (Habr). Rasmiy e'lon matni topilmadi — # VERIFY. Spetsifikatsiyadagi holat bu da'voga mos keladi.
- **Xulosa: hh.uz uchun API orqali ariza yuborish mumkin emas (rasmiy yo'l yo'q).** Brauzer avtomatlashtirish (Playwright) bilan avto-ariza ToS va akkaunt bloklanish xavfi tufayli rad etiladi.

### 2. Autentifikatsiya
- OAuth 2.0 (`securitySchemes.OauthToken`): `authorizationCode` flow (`https://hh.ru/oauth/authorize`, token `https://api.hh.ru/token`, refresh bor) va `clientCredentials` (ilova tokeni).
- Ilova tokeni: "bir marta generatsiya qilinadi", **muddati cheklanmagan**, qayta so'ralsa eskisi bekor bo'ladi, **5 daqiqada bir martadan ko'p so'rab bo'lmaydi** (spec, "Авторизация приложения").
- Ilova ro'yxatdan o'tkazish: https://dev.hh.ru (ilovalar moderatsiyadan o'tadi). Ikkilamchi manba (Anti-Malware, 2026-08): API uchun asosan tasdiqlangan **ish beruvchi akkaunti** talab qilinadi — # VERIFY. Shuning uchun shaxsiy (applicant) foydalanuvchi ilova olishi noaniq.
- Employer-level token ("Авторизация на уровне работодателя") faqat Главное Контактное Лицо uchun; mavjud metodlar ichida `GET /vacancies` bor.

### 3. Vakansiya qidirish (`GET /vacancies`)
- Spetsifikatsiya: "Agar avtorizatsiya tokeni berilmasa, birinchi so'rovdan keyin captcha taklif qilinadi"; "vakansiyalar ro'yxati avtorizatsiya turiga bog'liq"; `host` parametri sayt tanlaydi (masalan `hh.uz`), lekin hududni cheklash uchun `area` kerak; chuqurlik limiti 2000 natija (`page`*`per_page`).
- **Amaliy tekshiruv (2026-11-30): tokensiz `GET /vacancies?host=hh.uz` -> HTTP 403 `{"errors":[{"type":"forbidden"}]}`.** Ya'ni anonim qidiruv ishlamaydi.
- Ikkilamchi manba: 2026 aprelidan tokensiz `GET /vacancies` 403 qaytaradi (Anti-Malware.ru) — bizning tekshiruvga mos.

### 4. So'rov talablari va limitlar
- `User-Agent` (yoki `HH-User-Agent`) header **majburiy**, yo'q bo'lsa `400 Bad Request`; ilova nomi va kontakt email ko'rsatish tavsiya etiladi (spec, "Требования к запросам"). Ikkalasi bo'lsa `HH-User-Agent` ishlatiladi.
- Aniq rate limit raqamlari spetsifikatsiyada **yo'q** (`429`/`too_many_requests` qidirildi — topilmadi). Captcha va 403 asosiy himoya. # VERIFY: dev.hh.ru shartlarida limitlar.
- Ilova tokeni so'rash: 5 daqiqada 1 marta.
- Natija chuqurligi: max 2000 vakansiya bir qidiruvda.

## Loyiha uchun qaror (ADR-0006 qisqacha)
1. Asosiy manba: hh.uz saqlangan qidiruv **email xabarnomalari** Gmail orqali (# VERIFY: hh.uz bu funksiyani beradi va xat formati parse qilinadigan).
2. Qo'lda manba: owner vakansiya matnini botga yuboradi.
3. `HHApiClient` faqat owner rasmiy ilova/token olsa (standart o'chiq); `User-Agent: Yordamchim/1.0 (<owner kontakt email>)`.
4. Ariza: faqat qo'lda; bot qoralama + havola + [Ariza qildim]. `AUTO_APPLY` amalda ishlatilmaydi.

## Ochiq # VERIFY
- hh'ning applicant API yopilishi haqida rasmiy e'lon (dev.hh.ru yoki hh.ru/article).
- dev.hh.ru developer agreement: shaxsiy foydalanish, avtomatik yig'ish, limitlar.
- Applicant (jismoniy shaxs) dev.hh.ru'da ilova ro'yxatdan o'tkazib `GET /vacancies` token ola oladimi.
- hh.uz email avtoqidiruv xabarnomalari: mavjudligi, chastotasi, sender manzili, HTML tuzilishi.
