# Gmail ulash: egasi uchun qadamlar (faqat o'qish: `gmail.readonly`)

> Muallif: integrations-engineer-gmail. Sana: 2026-11-30. Manbalar (rasmiy, 2026-11-30 tekshirilgan):
> - Refresh token muddati: https://developers.google.com/identity/protocols/oauth2 ("Refresh token expiration")
> - Desktop (loopback) oqim, OOB bekor: https://developers.google.com/identity/protocols/oauth2/native-app
> - Qurilma oqimi scope'lari: https://developers.google.com/identity/protocols/oauth2/limited-input-device
> - Audience / Personal / Testing / In production: https://support.google.com/cloud/answer/15549945
> - Unverified ilova: https://support.google.com/cloud/answer/7454865
>
> Konsol menyu nomlari Google tomonidan o'zgarishi mumkin (# VERIFY): qadamlar mazmuni muhim.

## 0. Nima ulanadi va nima ulanmaydi
- Faqat `https://www.googleapis.com/auth/gmail.readonly`. Kodda boshqa scope so'rash/qabul qilish rad etiladi (`ScopeNotAllowed`); Google ortiqcha scope bersa, token darhol bekor qilinadi.
- Xat TANASI saqlanmaydi. Bot DBga faqat: message id, sender, subject, tasnif, qisqa xulosa, vaqt yozadi (90 kun). Bank/OTP/parol-tiklash/2FA/karta xatlari kalit so'z/naqsh asosida lokal filtrlanadi va LLM'ga ketmaydi, DBga ham mazmunsiz (faqat `sensitive` belgisi) yoziladi. Bu evristik filtr (kafolat EMAS): ishonchli ro'yxatda bo'lmagan jo'natuvchining xatida pul miqdori, yakka 4-8 raqamli kod yoki karta oxiri bo'lsa ham sezgir hisoblanadi (fail-closed; yolg'on musbat mumkin).
- LLM'ga faqat: sender, subject, ~500 belgi snippet (URL'siz), batch <= 10. LLM o'chiq/byudjet tugagan bo'lsa qoidaviy tasnif ishlaydi.

## 1. Google Cloud (bir martalik, faqat siz qila olasiz)
1. https://console.cloud.google.com -> yangi project (masalan `yordamchim`).
2. APIs & Services -> Library -> **Gmail API** -> Enable.
3. **Google Auth Platform** (OAuth consent screen) -> Get started. Audience tanlovi:
   - **Personal** (agar taklif qilinsa) - TAVSIYA. Faqat sizning Google akkauntingiz foydalana oladi; verifikatsiya, 100 foydalanuvchi cheklovi, 7 kunlik token muddati va "unverified app" ekrani yo'q. Tanlov DOIMIY (keyin External'ga o'zgartirib bo'lmaydi). Bitta egasi uchun aynan shu kerak. **MUHIM:** Personal rejimda ilovadan faqat uni YARATGAN Google akkaunti foydalana oladi, shuning uchun Cloud project'ni xatlari o'qiladigan Gmail akkauntining O'ZI bilan yarating (boshqa akkauntda yaratilgan project bilan boshqa Gmail'ni ulab bo'lmaydi; External + Test user varianti bundan mustasno).
   - Personal yo'q bo'lsa: **External** + app nomi + support email + o'z emailingizni **Test user** qo'shing. Sinovdan keyin darhol 6-bandga qarang (**In production**).
4. Data Access (Scopes) -> Add scope -> faqat `.../auth/gmail.readonly`. (`gmail.readonly` - "restricted" scope; Personal rejimida verifikatsiya talab qilinmaydi.)
5. Clients -> Create client -> Application type **Desktop app** -> JSON'ni yuklab oling.
6. JSON'ni serverga `secrets/google_client.json` (chmod 600; `secrets/` `.gitignore`'da) qo'ying. Yoki `.env` ga `GMAIL_CLIENT_ID` + `GMAIL_CLIENT_SECRET`. Repoga yoki chatga YOZMANG.

## 2. `.env`
```
GMAIL_ENABLED=true
GMAIL_CLIENT_FILE=secrets/google_client.json
```
Qolgan sozlamalar: `.env.example` (Gmail bo'limi). Ro'yxatlar (bank domenlari, hh.uz, deny/allow/muhim jo'natuvchilar, muhim kalit so'zlar) `GMAIL_*` orqali sozlanadi. Botni qayta ishga tushiring: `gmail.sync` har 10 daqiqada ishlaydi, 08:00 hisobotga "Muhim xatlar" bo'limi qo'shiladi.

## 3. Hisobni ulash (ikki yo'l)

### A) Telegram orqali (`/gmail connect`; bot-ux buyruqni ulaganda)
Servis: `GmailService.begin_connect()` havola beradi; siz brauzerda ruxsat berasiz; brauzer `http://127.0.0.1:8765/?code=...&state=...` ga yo'naltiradi va "sayt ochilmadi" deydi (NORMAL: u yerda hech narsa tinglamaydi). Manzil qatoridagi TO'LIQ manzilni nusxalab `/gmail code <manzil>` deb yuborasiz (`finish_connect`). Xabarni keyin chatdan o'chiring. Himoya: PKCE (S256) + tasodifiy `state`, 10 daqiqa TTL, kod bir martalik; kod yolg'iz foydasiz (verifier faqat bot xotirasida).
> Google OOB (kodni qo'lda nusxalash) oqimini bekor qilgan; loopback manzilni "qo'lda yuborish" esa loopback oqimining sahifasiz varianti. # VERIFY: haqiqiy Google client bilan sinalmagan.

### B) CLI (tavsiya: birinchi marta shu bilan sinang)
Brauzer bor mashinada (`.env` da `DATABASE_URL`, `APP_ENCRYPTION_KEY`, `GMAIL_*`):
```
python -m app.modules.gmail.cli auth        # loopback server + brauzer
python -m app.modules.gmail.cli status
python -m app.modules.gmail.cli disconnect  # Google'da bekor qiladi + lokal tokenni o'chiradi
```
Serverda (brauzersiz): `ssh -L 8765:127.0.0.1:8765 server`, serverda `... cli auth --port 8765 --no-browser`, havolani o'z brauzeringizda oching.
Birinchi kirishda (External, unverified) "Google hasn't verified this app" -> Advanced -> Go to ... : bu sizning ilovangiz.

## 4. Token muddati: nima bo'lganda "qayta ulang" kerak
| Sabab | Izoh (rasmiy hujjat) |
|---|---|
| Publishing status **Testing** + External | refresh token **7 kunda** tugaydi (faqat name/email/profile scope'lar mustasno) -> **Testing'da qolmang** |
| **Personal** | 7 kunlik cheklov yo'q |
| **In production** (External, unverified) | 7 kunlik cheklov yo'q; lekin restricted scope + verifikatsiyasiz: 100 yangi foydalanuvchi cheklovi (siz 1 kishisiz) va "unverified app" ekrani. # VERIFY: 7 kunsiz ishlashi hujjatdan kelib chiqadi, amalda sinalmagan |
| Parolni o'zgartirdingiz | Gmail scope'li refresh token yaroqsiz bo'ladi |
| 6 oy ishlatilmadi | yaroqsiz |
| Ruxsatni bekor qildingiz (myaccount.google.com/permissions) yoki admin cheklovi | yaroqsiz |
| Bitta akkaunt + bitta client uchun 100 token | eng eskisi jimgina bekor |

Bot `invalid_grant` ni ushlaydi: akkaunt `reauth_required` holatiga o'tadi, sizga **bir marta** "Gmail qayta ulang" xabari keladi, sinx to'xtaydi (Google'ga bekor so'rov yuborilmaydi), 08:00 hisobotda eslatma qatori chiqadi. Qayta ulash (3-bo'lim) holatni tiklaydi.

## 5. Uzish va o'chirish
- `/gmail disconnect` (yoki CLI): Google'da tokenni bekor qiladi va DBdagi shifrlangan tokenni o'chiradi. Bu `/wipe` dan ALOHIDA va alohida tasdiq talab qiladi (tasodifan uzilmasin).
- `/wipe gmail`: `email_items` + sinx metama'lumotlari. `history_id` kursori qoladi (raqam; aks holda keyingi sinx oxirgi 2 kun xatlarini qayta yuklab, wipe'ni bekor qilardi). Ulanish saqlanadi.
- Retention: `email_items` 90 kun (`GMAIL_RETENTION_DAYS`), kunlik maintenance.
- Shifrlangan backup'larda o'chirilgan ma'lumot 8 haftagacha qoladi (SECURITY 7.3).

## 6. External + Testing'dan "In production"ga o'tish (Personal bo'lmasa)
Google Auth Platform -> Audience -> **Publish app** (verifikatsiyaga yubormang). Keyin eski (Testing) tokenlar 7 kunda tugaydi: ilovani production'ga o'tkazgach **qayta ulang** (3-bo'lim) va yangi tokenni oling.

## 7. Nosozliklarni topish
| Belgi | Sabab |
|---|---|
| `redirect_uri_mismatch` | Client turi Desktop emas yoki OOB; Desktop app yarating |
| `client_user_mismatch` | Personal ilova boshqa akkaunt bilan ulanmoqda |
| `access_denied` / test user emas | External+Testing: emailingizni Test user qiling |
| `gmail_oauth_no_refresh` | Google refresh token bermadi: https://myaccount.google.com/permissions da ilovani olib tashlab, qayta ulang (`prompt=consent` ishlatiladi) |
| `gmail_scope_not_allowed` | Faqat `gmail.readonly` ruxsat etiladi; Data Access'dan ortiqcha scope'larni olib tashlang |
| Sinx "history_reset" | Gmail history ID eskirgan (404): bot avtomatik to'liq sinx qiladi (dublikatsiz) |
| `gmail_transient` | Gmail 429/5xx: backoff bilan qayta urinadi, scheduler 3 urinishdan keyin alert beradi |
