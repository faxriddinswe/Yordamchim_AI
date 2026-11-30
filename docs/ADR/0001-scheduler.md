# ADR-0001: Scheduler — DB-driven due-checker

- Holat: **Qabul qilindi** (2026-11-30)
- Qaror qabul qiluvchi: solution-architect (BRIEF operatsion qarori bo'yicha owner'dan so'ralmadi)

## Kontekst
Eslatmalar (bir martalik va takroriy, 3 offset), ertalabki/kechki hisobotlar (vaqti buyruq bilan o'zgaradi), Gmail sync, vakansiya ingest, URL monitoring (har target o'z intervali), GitHub polling, retention/backup. Talablar: restart-safe (o'chib-yonganda yo'qolmaydi va ikki marta yubormaydi), timezone to'g'ri, testlanadigan, bitta process.

## Variantlar

### A. APScheduler 3.x + SQLAlchemyJobStore (persistent)
- + Tayyor cron/interval trigger, misfire_grace_time, coalesce.
- − Joblar job store'da **pickle** qilinadi (callable yo'li + args); kod refaktori (funksiya nomi o'zgarsa) eski joblarni sindiradi.
- − Biznes holat (reminder status) va scheduler holati ikki joyda: `reminders` jadvali va `apscheduler_jobs`. Sinxron saqlash qiyin, "yuborildi" ni atomik belgilash yo'q.
- − 3.x asyncio uchun `AsyncIOScheduler`, lekin jobstore sync SQLAlchemy ishlatadi (async engine bilan aralash).
- − PyPI'da oxirgi stable `3.11.3`; 4.x hali alpha (`4.0.0a6`) — tekshirildi: https://pypi.org/pypi/APScheduler/json (2026-11-30). 4.x API 3.x bilan mos emas, ya'ni migratsiya xavfi.

### B. DB-driven due-checker (o'z kodi)
- Bitta asyncio loop har 30s: `SELECT ... WHERE status='pending' AND fire_at<=now` (reminder_fires) va `WHERE enabled AND next_run_at<=now` (scheduled_jobs); atomik claim (`locked_until` lease) -> handler -> natija yozish -> `next_run_at` qayta hisoblash.
- + Yagona haqiqat manbai: biznes jadvalining o'zi. "Yuborildi" va "keyingi vaqt" bitta transaction'da.
- + Restart: holat DBda, hech narsa xotirada emas. Lease (`locked_until`) muddati o'tgan claim qayta olinadi (crash o'rtasida).
- + Test: `Clock` fake bilan deterministik; `tick()` funksiyasini to'g'ridan-to'g'ri chaqirish mumkin.
- + Postgres'ga o'tganda `SELECT ... FOR UPDATE SKIP LOCKED` bilan ko'p workerga kengayadi.
- − Cron hisoblash o'zimizda: `croniter` (# VERIFY: paket hozir faol qo'llab-quvvatlanadimi; muqobil — oddiy "HH:MM daily/weekly" parser, chunki bizga faqat kunlik/haftalik/interval kerak).
- − Aniqlik ±tick (30s). Eslatma uchun yetarli.

### C. Har biri uchun `asyncio.sleep` / in-memory heap
- Restart-safe emas. Rad etildi.

## Qaror
**B: DB-driven due-checker.**

Tafsilotlar:
1. `SCHEDULER_TICK_SECONDS=30`. Tick boshida heartbeat yangilanadi.
2. Claim: `UPDATE t SET locked_until=:now+:lease WHERE id=:id AND (locked_until IS NULL OR locked_until<:now)`; `rowcount==1` bo'lsa bajariladi. Lease standart 120s (uzoq joblar uchun job turi bo'yicha).
3. Yuborish semantikasi: **at-least-once, idempotent handler**. Telegram yuborishdan keyin darhol `status='sent', tg_message_id` yoziladi. Crash aynan yuborish va yozish orasida bo'lsa, bitta dublikat mumkin (qabul qilingan xavf; ehtimoli juda past). Hisobotlar uchun `(kind, local_date)` bo'yicha "allaqachon yuborilgan" tekshiruvi.
4. Misfire: `now - fire_at > misfire_grace` bo'lsa: eslatma `offset=0` uchun baribir yuboriladi ("kechikkan" belgisi bilan, 24 soatgacha), oldingi offsetlar (-1 kun, -1 soat) `skipped`; hisobot 3 soatgacha kechikib yuboriladi, keyin skip; polling joblar coalesce (bir marta bajariladi).
5. Vaqt: cron Asia/Tashkent'da talqin qilinadi (`zoneinfo`), `next_run_at` UTC'da saqlanadi. Toshkentda DST yo'q, lekin kod `zoneinfo` orqali umumiy bo'ladi (multi-user tayyorligi); DST testlari boshqa tz (masalan `Europe/Berlin`) bilan yoziladi.
6. Bir vaqtda bajarish: har job turi uchun `asyncio.Semaphore` (monitoring 5, LLM ishlatuvchi joblar 1).

## Oqibatlar
- `app/scheduler/` ~200-300 qator kod + testlar (scheduler-reminders-engineer).
- APScheduler bog'liqligi yo'q.
- Kelajak: Postgres + ko'p worker — `SKIP LOCKED` (`ADR/0005`).

## Qo'shimcha (Faza 2, scheduler-reminders-engineer)
- `croniter` ISHLATILMADI (VERIFY yopildi): faqat `HH:MM[@mon,thu]` va interval kerak; `app/scheduler/schedule.py` o'z parseri (DST: `app.core.tz.local_to_utc`).
- `reminder_fires` ham tick'da `register_poller` orqali claim qilinadi (scheduler `reminders` modulini import qilmaydi).
- Job xatosi: retry 60s/120s/... `max_attempts` (3) gacha, keyin keyingi davr + `alerts.notify_owner`. Handler timeout = lease - 5s.
- Misfire: `misfire_grace_seconds` NULL = coalesce; son = SKIP (hisobotlar 3 soat). Reminder fire: pre-offset 15 daq, vaqtida 24 soat (ADR 4-band bilan mos).
- Yakunlash compare-and-set (`locked_until` o'zgarmagan): lease o'tib qayta olingan job'ning "zombie" natijasi yangisini buzmaydi.
