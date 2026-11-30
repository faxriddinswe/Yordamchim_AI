# Tadqiqot: Humo kartasi tranzaksiyalarini avtomatik olish (F3, ixtiyoriy keyingi faza)

> Sana: 2026-11-30. Muallif: finance-engineer. Holat: **faqat taqqoslash. Hech narsa qurilmagan; egasi variantni tanlamaguncha qurilmaydi.**
> Qat'iy cheklov (BRIEF, SECURITY): karta raqami / CVV / PIN / OTP **hech qachon** saqlanmaydi, logga va LLM'ga ketmaydi. Faqat summa, vaqt, savdo nuqtasi nomi, kirim/chiqim yozuvga o'tadi.

## 0. Hozirgi holat (variant (c) allaqachon bor)
Qo'lda kiritish tayyor: "taksi 25000", "maosh 5 mln" -> qoidaviy parser (LLM'siz), ishonch past bo'lsa [Confirm]/[Edit]. Ya'ni (c) qo'shimcha qurilish talab qilmaydi. Quyidagi (a) va (b) faqat "to'lov bo'lgach yozuv o'zi paydo bo'lsin" qulayligi uchun.

## 1. Tekshirilgan manbalar (2026-11-30) va tasdiqlanmaganlar
| Fakt | Holat |
|---|---|
| Telegram: "barcha API klient kutubxonalari qattiq kuzatiladi; flood/spam/soxta ko'rsatkich uchun umrbod ban"; "norasmiy API klientlar orqali kirgan hamma akkauntlar avtomatik kuzatuv ostiga olinadi"; ban bo'lsa recover@telegram.org (core.telegram.org/api/obtaining_api_id) | **Tekshirildi** (sahifa matni) |
| Telegram API ToS 1.4: foydalanuvchining xabarisiz/roziligisiz uning nomidan harakat qilish taqiqlangan; 1.5: Telegram'dan olingan ma'lumotni AI/ML modelini o'qitish/yaxshilash uchun ishlatish taqiqlangan; 2.1: o'z `api_id` shart (core.telegram.org/api/terms) | **Tekshirildi.** Shaxsiy xabarlarni faqat o'qish va summani ajratish bu bandlarni buzmaydi, lekin LLM'ga **fine-tune/o'qitish uchun** emas, faqat bir martalik parse uchun beriladi (hozirgi arxitektura shunday). Yuridik talqin egasiga tegishli |
| Android `NotificationListenerService`: manifestda `BIND_NOTIFICATION_LISTENER_SERVICE` ruxsati bilan e'lon qilinadi; foydalanuvchi tizim sozlamalarida qo'lda ruxsat beradi (developer.android.com/reference/android/service/notification/NotificationListenerService) | **Tekshirildi** (sinf tavsifi); ruxsat berish ekrani nomi # VERIFY |
| Google Play SMS/Call Log siyosati: `READ_SMS`/`RECEIVE_SMS` faqat standart (default) SMS/Phone/Assistant handler ilovalariga ruxsat (support.google.com/googleplay/android-developer/answer/10208820) | **Tekshirildi.** Play Store'ga chiqarilmaydigan shaxsiy (sideload) APK uchun amal qilmaydi, lekin Play Protect ogohlantirishi mumkin # VERIFY |
| Bot API: bot boshqa botning xabarlarini ko'rmaydi; "HUMOcard" kabi rasmiy bot xabarlarini faqat foydalanuvchi akkaunti (MTProto) o'qiy oladi | Umumiy Telegram qoidasi; # VERIFY: Bot FAQ'da qayta tekshirish |
| Humo tranzaksiya SMS/push matn formati, "HUMOcard" bot mavjudligi va xabar shabloni, banklar (Humo emitentlari) bo'yicha farqlar | **TEKSHIRILMAGAN.** Rasmiy hujjat yo'q; egasining haqiqiy namunalari (summa/karta oxirgi raqamlari maskalangan holda) kerak. Hech qanday format o'ylab topilmaydi |
| Tasker / MacroDroid narxlari va "bildirishnoma triggeri + HTTP so'rov" imkoniyati | **TEKSHIRILMAGAN** (# VERIFY, narx o'zgaruvchan) |

## 2. Variantlar

### (a) MTProto userbot (Telethon/Pyrogram) — egasining shaxsiy akkaunti orqali Humo bot/bank xabarlarini o'qish
- Qanday: serverda userbot sessiyasi; Humo/bank botidan kelgan xabarlarni tinglaydi, parse qiladi, `finance.record(source="auto")`.
- Narx: $0 (api_id bepul; kutubxona ochiq manba), qo'shimcha VPS kerak emas; qo'shimcha bog'liqlik + ~1-2 kun ish.
- Xavfsizlik:
  - **Sessiya fayli/string = akkauntga to'liq kirish** (barcha chatlar, 2FA parol bo'lmasa to'liq egallash). Serverdan sizib chiqsa — eng og'ir oqibat. Fernet bilan shifrlash va faqat shu jarayonda ochish shart; baribir xavf yuqori.
  - Userbot boshqa chatlarni ham ko'radi: filtr "faqat bitta chat id" bo'lishi shart (fail-closed).
  - Karta oxirgi 4 raqami/balans xabarda bo'ladi: parse'dan keyin xom matn tashlanadi.
- ToS/ban xavfi: yuqoridagi tekshirilgan matnga ko'ra norasmiy klient akkaunti "kuzatuv ostiga olinadi"; faqat o'qish (flood/spam yo'q) holatida ban ehtimoli past, lekin **nolga teng emas** va asosiy akkaunt yo'qolishi ta'siri katta. Ikkinchi telefon raqami/akkaunt (Humo xabari uchun alohida) xavfni kamaytiradi, lekin banklar xabarni boshqa akkauntga yubormaydi.
- Ishonchlilik: Humo bot formati o'zgarsa buziladi; sessiya `AUTH_KEY_*` xatosi bilan o'chishi mumkin (qayta kirish SMS kodi talab qiladi, ya'ni egasi aralashadi).
- Texnik: yangi uzoq yashovchi MTProto ulanishi, qo'shimcha xotira, `api_id/api_hash` sirlari (`.env`), restartda qayta ulanish.

### (b) Android bildirishnoma / SMS -> webhook
Ikki ko'rinish:
- **b1: SMS yoki bank-ilova bildirishnomasini telefon ilovasi (Tasker/MacroDroid yoki o'zimiz yozgan kichik APK, `NotificationListenerService`) ushlab, serverga HTTPS POST qiladi.**
- **b2 (inbound portsiz): telefon ilovasi Telegram Bot API `sendMessage` bilan shaxsiy yopiq kanalga yozadi, bot kanal admini sifatida `channel_post` oladi** (# VERIFY: kanal postlari botga yetib kelishi).
- Narx: $0-$ (Tasker bir martalik to'lov, MacroDroid bepul chegarali # VERIFY); o'z APK: 2-3 kun ish + o'zi imzolash/yangilash.
- Xavfsizlik:
  - b1: serverga **yangi kiruvchi endpoint** kerak (hozir faqat `127.0.0.1:8080/health`, long polling). Talab: TLS (reverse proxy), umumiy sir + HMAC imzo + vaqt tamg'asi (replay himoyasi), rate limit, IP cheklash imkoni bo'lsa; bu hujum yuzasini kengaytiradi.
  - b2: yangi endpoint kerak emas, lekin telefonda **ikkinchi bot tokeni** saqlanadi (yo'qolsa BotFather'da bekor qilinadi, zarar cheklangan: faqat kanalga yozish).
  - Bildirishnoma ruxsati telefonda BARCHA ilovalar bildirishnomalarini ko'rishga ruxsat: ilova qat'iy filtrlashi shart (faqat bank paketi/SMS jo'natuvchisi), ochiq manbali yoki o'zimiz yozgan kod tavsiya, noma'lum "forwarder" ilovalar emas.
  - SMS'da OTP bo'ladi: ilova OTP/parol xabarlarini **yubormasligi** kerak (kalit so'z filtri telefonda), server tomonda ham `app.llm.sanitize` bilan ikkinchi qatlam.
- ToS: Telegram uchun alohida ToS xavfi yo'q (oddiy Bot API); Android tomonida shaxsiy qurilmada ruxsat egasi beradi; Play Store'ga chiqarilmasa SMS siyosati amal qilmaydi.
- Ishonchlilik: telefon o'chiq/batareya tejash rejimi (Doze/OEM) xizmatni to'xtatadi -> yozuv kechikadi/yo'qoladi; iOS'da imkonsiz. Dedup shart (bir tranzaksiya SMS va push'da ikki marta kelishi mumkin).

### (c) Qo'lda kiritish (hozirgi holat)
- Narx: $0; xavfsizlik: yangi yuza yo'q; ToS xavfi yo'q.
- Kamchilik: egasi har safar yozishi kerak; unutilgan xarajatlar. Yumshatish: kechki hisobotda "bugun N ta yozuv" eslatmasi, ovozli kiritish (STT, keyingi faza), tezkor shablonlar.

## 3. Taqqoslash jadvali
| Mezon | (a) MTProto userbot | (b1) Android -> webhook | (b2) Android -> kanal -> bot | (c) Qo'lda |
|---|---|---|---|---|
| Narx (pul) | $0 | $0 / Tasker bir martalik # VERIFY | $0 | $0 |
| Ish hajmi | o'rta (1-2 kun) | katta (APK/Tasker + endpoint + TLS) | o'rta (APK/Tasker + kanal) | 0 (tayyor) |
| Akkaunt/ban xavfi | **Yuqori ta'sir** (asosiy Telegram akkaunt) | yo'q | yo'q | yo'q |
| Sir oqish ta'siri | **Sessiya = to'liq akkaunt** | umumiy sir (cheklangan) | bot tokeni (cheklangan) | yo'q |
| Yangi hujum yuzasi | MTProto ulanish | **ochiq HTTPS endpoint** | yo'q (long polling) | yo'q |
| Maxfiylik (xom SMS/balans) | server ko'radi | server ko'radi | Telegram + server ko'radi | faqat egasi yozgan |
| Ishonchlilik | sessiya uzilishi, format o'zgarishi | telefon Doze/OEM | telefon Doze/OEM | egasiga bog'liq |
| Texnik qarz | uzoq yashovchi klient | endpoint, imzo, rate limit | kanal + ikkinchi bot | yo'q |

## 4. Tavsiya
1. **Hozir (c) da qoling** — tayyor, xavfsiz, $0, F3 maqsadlariga (hisobot, limit, alert) yetarli.
2. Avtomatlashtirish **baribir** xohlansa: **(b2)**, ya'ni telefon -> yopiq kanal -> bot, **faqat egasi bank/Humo bildirishnomalarining 3-5 ta namunasini (karta raqami/balans maskalangan) bersa** va ilova o'zimiz yozgan yoki ochiq manbali bo'lsa. Sabab: yangi kiruvchi port yo'q, akkaunt sessiyasi saqlanmaydi, eng yomon holat (token o'g'irlansa) kanalga yozish bilan cheklangan.
3. **(a) tavsiya etilmaydi** (akkauntga to'liq kirish sessiyasini VPS'da saqlash va "kuzatuv ostidagi norasmiy klient" xavfi foydaga arzimaydi).
4. Qurilsa umumiy talablar (har qanday variant): `source="auto"`, `idempotency_key = sha256(user, summa, vaqt oynasi, savdo nomi)` dublikatdan himoya, birinchi ~20 yozuv doim [Confirm], xom matn DB/logga YOZILMAYDI, karta oxirgi raqamlari ham saqlanmaydi, faqat bitta jo'natuvchi/kanal ID qabul qilinadi (fail-closed), parser qoidaviy (LLM yo'q), yangi ADR + security-reviewer ko'rigi.

## 5. Egasidan nima kerak bo'ladi (variant tanlansa)
- Variant tanlovi (shu hujjat bo'yicha).
- (b2) uchun: Android telefon modeli, bildirishnomalar manbai (SMS yoki qaysi bank ilovasi), 3-5 maskalangan namuna matn, ikkinchi bot tokenini o'zi yaratishi (BotFather).
- Hech qanday karta raqami/CVV/PIN so'ralmaydi va yuborilmasligi kerak.
