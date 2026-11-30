# Handoff: scheduler-reminders-engineer (Faza 2)

Sana: 2026-11-30. Tekshiruv: ruff check/format (kod), mypy strict (134 fayl), pytest 401 yashil; `app/core` coverage 98%, scheduler/reminders/reports ~97%.

## Nima qilindi
| Joy | Mazmun |
|---|---|
| `migrations/versions/20261130_0002_scheduler_reminders.py` | revision `0002` (down `0001`; backend-core'ning `0003` notes shunga ulangan): `scheduled_jobs`, `reminders`, `reminder_fires`. `alembic check` toza, downgrade sinalgan |
| `app/scheduler/` | `loop.Scheduler` (tick, `run/stop`, `register_poller`, `schedule_once`, `health_check`), `registry.JobRegistry.register(kind, handler, lease_seconds, max_attempts, concurrency)`, `repository.JobRepository` (atomik claim, CAS yakunlash), `schedule.py` (cron `HH:MM[@mon,thu]`, DST), `heartbeat.py`, `maintenance.py`, `users.py`, `notifier.TextSender` |
| `app/modules/reminders/` | `service.ReminderService`, `parser.ReminderParser`, `rules.py` (qoidaviy parser), `recurrence.py`, `planning.py`, `lifecycle.py`, `fires.FireProcessor`, `repository.py`, `texts.py`, `api.py` (public) |
| `app/modules/reports/` | `providers.py` (`SectionProvider` + `ReportBuilder`), `sections.py`, `weather.py` (Open-Meteo), `http.py` (retry), `settings.py` (`ReportSettings`), `jobs.py` (`ReportRunner`), `api.py` |
| `app/core/alerts.py` | `Alerter.notify_owner(key, message, force=False)` (kalit bo'yicha 30 daq rate-limit, mazmunsiz), `NullAlerter`, `OwnerNotifier` Protocol |
| `app/wiring.py` | `start_scheduler(...) -> SchedulerRuntime` (kompozitsiya ildizi) |
| `app/bot/scheduler_notifier.py` | `TelegramNotifier` (`send_text`, `send_reminder`, `reminder_markup` hook) |
| `app/main.py` (minimal) | `build_dispatcher(..., services=Mapping)`; `set_my_commands` scheduler'dan OLDIN; `start_scheduler` polling'dan oldin; finally'da `scheduler_rt.stop()` |
| `app/models.py` | `reminder_models`, `scheduler_models` importi |
| docs | `DB_SCHEMA.md` (yangi ustunlar/semantika), `ADR/0001` qo'shimcha, `OPEN_QUESTIONS.md` F-bo'lim |
| testlar | `tests/test_scheduler_*.py`, `test_reminders_*.py`, `test_reports.py`, `test_alerts_heartbeat_maintenance.py`, `sched_helpers.py` |

## Arxitektura qisqacha
- Tick (30s): heartbeat -> pollerlar (`reminders`) -> due `scheduled_jobs` (faqat registrdagi kindlar) -> claim (`UPDATE ... WHERE locked_until IS NULL OR < now`, lease) -> handler (`wait_for`, kind semaforasi) -> CAS yakunlash (`locked_until` o'zgarmagan bo'lsa). Restart-safe: holat to'liq DBda; lease tugagach crash o'rtasidagi job qayta olinadi; zombie natijasi rad etiladi.
- Misfire: `misfire_grace_seconds=NULL` coalesce (bir marta); son = SKIP. Hisobotlar 3 soat. Eslatma: pre-offset >15 daq kechiksa `skipped`; offset 0/snooze 24 soatgacha "kechikib" belgisi bilan, undan keyin `skipped`. Takroriy eslatma restartdan keyin ketma-ket emas, faqat keyingi kelajak occurrence'ga o'tadi.
- Xato: job 60s/120s retry, `max_attempts=3` dan keyin keyingi davr + alert (faqat kind va kod). Eslatma fire: 30s/60s, 3 urinishdan keyin `failed` + alert.
- Idempotentlik: hisobot `(kind, scheduled mahalliy sana)` -> `settings['report.last_sent.<kind>']`; eslatma yaratish `idempotency_key`; fire UNIQUE(reminder, offset, fire_at). Qabul qilingan xavf: yuborish va `sent` yozish orasida crash = 1 dublikat (ADR-0001 3-band).
- LLM: faqat `ReminderParser.parse` ichida, qoida natijasi ishonchi < 0.8 bo'lgandagina, BIR marta. LLM xatosi (`LLMError` ning hammasi) -> qoidaviy natija yoki `ReminderParseFailed`. Fire/snooze/recurrence/hisobot — sof kod.
- Hisobotlar shablon bilan (LLM yo'q). `day_summary` LLM bandi ulanmagan.
- Ob-havo: Open-Meteo kalitsiz; jonli so'rov bilan tekshirildi; kesh 1 soat (`cache_entries`); xato/timeout -> bo'lim tushadi. Timeout connect 5s/read 20s, 3 urinish exponential backoff+jitter (429/5xx/timeout).
- Retention job `maintenance.retention` (03:30 mahalliy, coalesce): `purge_expired_llm_cache`, `pending_actions` purge, `cache_entries`, `llm_usage` >400 kun, eski eslatma/fire (>90 kun), tugagan bir martalik joblar. Boshqa modullar `Maintenance.register(name, async fn() -> int)` bilan qo'shadi (`SchedulerRuntime.maintenance`).
- M2: crash heartbeat (`settings['app.heartbeat']`, har tick), restartda toza to'xtamagan bo'lsa egasiga xabar; `/health` da `scheduler` tekshiruvi (oxirgi tick < 120s); `Alerter` (`SchedulerRuntime.alerts`, handlerga `alerts` nomi bilan inject).

## Handlerlar uchun xizmat interfeyslari (bot-ux)
`dp.workflow_data` da nomi bilan: `reminders: ReminderService`, `report_settings: ReportSettings`, `alerts: Alerter`. Hammasi `UserContext` (`user_ctx`) oladi. Xatolar: `app.modules.reminders.api` (`ReminderNotFound`, `InvalidReminder`, `ReminderParseFailed(.reason: empty|unparseable|needs_time)`), `ValidationFailed` (hisobot vaqti).

```python
# yaratish
out = await reminders.create_from_text(user_ctx, text, idempotency_key=f"tg:{message.message_id}")
# out.reminder is not None -> yaratildi. None -> out.parsed (ParsedReminder: text, due_local (naive, mahalliy) | None,
#   recurrence (rrule), confidence, source) ni pending_actions'ga yozib [Confirm]/[Edit] ko'rsating;
#   [Confirm] da:
view = await reminders.create(
    user_ctx,
    text=p.text,
    due_local=p.due_local,
    recurrence=p.recurrence,
    offsets=None,
    idempotency_key=...,
)
# faqat parse (DBsiz): await reminders.parse(user_ctx, text)
await reminders.list_active(
    user_ctx, limit=50
)  # list[ReminderView]: id, text, due_at(UTC), due_local, rrule, status, offsets
await reminders.get(user_ctx, rid)
await reminders.done(
    user_ctx, rid
)  # DoneResult(reminder, next_due_at); takroriy: keyingisiga o'tadi
await reminders.delete(user_ctx, rid)  # bool (hard delete)
await reminders.snooze(
    user_ctx, rid, minutes=10
)  # yoki until_local=naive mahalliy datetime; -> yangi fire (UTC)
await reminders.snooze_preset(
    user_ctx, rid, "10m" | "1h" | "tomorrow"
)  # S2 tugmalari; ertaga 09:00
await reminders.set_offsets(
    user_ctx, rid, [-30, 0]
)  # reminder bo'yicha sozlash (<=5 ta, 0..-14 kun)
await reminders.due_today(user_ctx) / due_on(user_ctx, date) / unfinished(user_ctx)

# hisobot vaqti: /report_time morning 07:30
await report_settings.set_time(user_ctx, "morning", "07:30")  # ValidationFailed formatda xato
await report_settings.get_time(user_ctx, "evening")
await report_settings.set_enabled(user_ctx, "evening", False)
```
- Eslatma xabari tugmalari: `TelegramNotifier(bot, reminder_markup=fn)` (`app/wiring.py` da `TelegramNotifier(bot)` yaratiladi; bot-ux hook'ni shu yerga ulaydi). `FireMessage` da `reminder_id`, `offset_minutes`, `recurring`, `late`. `callback_data` ichida faqat `reminder_id` + amal (<=64 bayt), matn yo'q. Callback handlerlari yuqoridagi servis metodlarini chaqiradi.
- Matnlar: eslatma/hisobot matnlari `app/modules/reminders/texts.py`, `app/modules/reports/texts.py` da (o'zbekcha, oddiy matn, `parse_mode` yo'q); bot-ux xohlasa `i18n.py` ga ko'chiradi. `/reminders`, `/report_time` buyruqlari va ularning `registry` yozuvlari bot-ux'da.
- Yangi hisobot bo'limi: `class X: key/kinds/order ClassVar; async def build(ctx: ReportContext) -> Section | None`; `SchedulerRuntime.report_builder.register(X(...))` (finance/gmail/jobs/monitoring keyin). Provayder xatosi/timeout (30s) faqat o'sha bo'limni tushiradi.
- Yangi job turi: `scheduler.registry.register("gmail.sync", handler, lease_seconds=..., concurrency=...)` + `scheduler.repo.ensure(user_id=..., kind=..., interval_seconds=600, next_run_at=...)` (idempotent, mavjudini o'zgartirmaydi).

## llm-engineer uchun izoh (ReminderOutput v2)
Parser `ReminderInput.from_local` va v2 `ReminderOutput` (`time_specified`, `recurrence_interval`, `recurrence_weekdays`) bilan moslashtirilgan; sxemaga tegmadim. Farazlar: (1) `due_local` foydalanuvchi tz'sida talqin qilinadi, `ReminderOutput.tz` e'tiborsiz; (2) `time_specified=false` -> ishonch 0.6 ga tushiriladi (tasdiq so'raladi); (3) recurrence+weekdays -> `FREQ=WEEKLY;INTERVAL=n;BYDAY=..` ga o'tkaziladi; (4) `due_local` o'tmishda bo'lsa servis `InvalidReminder` beradi (qayta LLM chaqiruvi YO'Q). Sxema o'zgarsa `TaskSpec.prompt_version` oshirilsin.

## # VERIFY ro'yxati
1. Real Telegram/LLM bilan end-to-end sinalmadi (fake bot/notifier). Egasi botga hech yozmagan bo'lsa `send_message` rad etadi.
2. SIGTERM (`docker stop`) toza to'xtatishni ishga tushirmaydi -> har deploydan keyin "crash" xabari. Tavsiya: `main.py` da `loop.add_signal_handler(SIGTERM, ...)` (backend-core/devops).
3. Open-Meteo: shartlar va javob shakli tekshirildi (2026-11-30); "shaxsiy = non-commercial" talqini va CC BY attribution (hisobotda "Open-Meteo.com") egasi tomonidan qabul qilinishi.
4. Qoidaviy parser evristik (uz/ru/en subset): "ertaga 5da" noaniq (05:00/17:00) deb tasdiq so'raydi; kunlar/oylar ro'yxati to'liq emas. Real foydalanishda to'ldirib boriladi.
5. aiohttp `ClientTimeout(sock_connect=5, sock_read=20, total=30)` real tarmoq timeoutlarida sinalmadi (faqat 5xx/429/ulanish xatosi).
6. SQLite'da `ON CONFLICT DO UPDATE ... WHERE` (snooze qayta tiriltirish) sinalgan; Postgres'da sinalmadi (Faza 8).
7. `on_conflict_do_nothing` + `RETURNING` SQLite >= 3.35 talab qiladi (Docker image versiyasi: notes bilan umumiy VERIFY).

## Ochiq xavflar
- Bir process faraz: `Alerter` cooldown va `JobKind` semaforalari xotirada.
- Scheduler tick ichida handlerlar `gather` bilan kutiladi: uzoq job (<=lease-5s) heartbeat'ni kechiktirishi mumkin (health chegarasi 120s, lease 120s).
- `llm_usage` 400 kun retention ARCHITECTURE 8 bo'yicha avtomatik o'chiradi; `llm_cache` TTL (30 kun) email xulosalari siyosati egasi qarori.
- `email_items`, `vacancies` va h.k. retention: tegishli modullar `Maintenance.register` bilan ulaydi.
- CI coverage hozir faqat `app/core`; scheduler/modules ham >95% (CI'ga qo'shish devops/backend-core qarori).
- Eslatma matni DBda ochiq saqlanadi (foydalanuvchi mazmuni; `/wipe` reminders'ni qamrab olishi kerak: `reminders` CASCADE bilan `reminder_fires` ni ham o'chiradi). `app/core/wipe.py` (backend-core) ga `reminders` qo'shilishi kerak — tegilmadi.
- Faqat bitta owner/user faraz bilan `ensure_jobs` startda; multi-user'da har user uchun chaqiriladi.

## Phase 2 code-review tuzatishlari (reminders)
- **MAJOR 1 (done keyingi occurrence'ni yo'qotardi)**: `ReminderService.done(ctx, id, *, occurrence_due=None)`. Takroriyda `occurrence_due < r.due_at` bo'lsa (seriya allaqachon o'tgan) qayta o'tkazilmaydi va keyingi occurrence fire'lari tegilmaydi; faqat snooze fire'lari bekor, `next_due_at = r.due_at`. `None` (ro'yxat tugmasi) yoki teng/katta bo'lsa eski xulq (joriy occurrence yopiladi, keyingisiga o'tadi).
  **Bot qatlamiga minimal o'zgarish** (bot-ux xabardor bo'lsin): `ReminderCb.due: int = 0` (epoch soniya, callback <=64 bayt, testda tekshirilgan), `reminder_markup` `msg.due_at` ni uzatadi, `on_reminder_button` -> `ReminderFlow.act(..., due_ts=)` -> `done(occurrence_due=)`. Eski (due'siz) tugmalar ham ishlaydi. Cheklov: snooze fire'ining xabarida `due_at` = fire paytidagi joriy occurrence; seriya o'tgandan keyin snooze xabari [Bajarildi] bosilsa keyingi occurrence o'tkazib yuboriladi (kam uchraydigan holat, qabul qilingan).
- **MAJOR 2 (tun soatlari)**: `kechasi/tunda/tungi/ночи/ночью/night` alohida (`_NIGHT`): 1..5 -> AM, 6..11 -> PM, 12 -> 00:00. Sana berilmagan bo'lsa keyingi shu soat (ishonch 0.85/0.9). Sana/kun ("ertaga/bugun/hafta kuni/15-dekabr") berilgan bo'lsa tun o'sha kunga tegishli deb sana +1 ("ertaga kechasi 2da" = 2-dekabr 02:00) va ishonch 0.6 (tasdiq/LLM).
- **MINOR**: `plan_fires` due_at o'tgan bo'lsa bo'sh ro'yxat; `_TIME_COLON` faqat ":" ("3.50", "15.12" vaqt emas; nuqta faqat "soat/в/at" dan keyin: "soat 14.30"); `_TIME_DA` "ga" ni olmaydi ("5 ga" vaqt emas; "soat 5 ga" `_TIME_SOAT` orqali ishlaydi). "14.30 uchrashuv" (prefikssiz nuqta) endi qoidada vaqt emas -> LLM/tasdiq.
- **"Ertaga" 00:00-04:59 oralig'ida**: "ertaga" doim TAQVIM bo'yicha ertangi kun (now_local.date()+1) deb olinadi. 00:30 da "ertaga 10da" = bugungi kalendar kunning ertasi (ya'ni 24 soatdan ko'p keyin), "bugun kechqurun" emas. Tungi odam "ertaga" deganda hali uxlamagan kunni nazarda tutishi mumkin; hozircha qoida o'zgartirilmadi (egasi qarori; OPEN: 00:00-04:00 da "ertaga" -> bugun deb olishmi?).
- **Missed alert**: `FireProcessor.process_due` tick'ida 24 soatdan ko'p kechikib `skipped` bo'lgan offset-0 fire'lar soni bo'yicha BITTA `Alerter` xabari (`reminders.missed`, "O'tkazib yuborilgan eslatmalar: N", eslatma matni yo'q).
- Testlar: `tests/test_reminders_review_fixes.py` (done: fire->done, fire'dan oldin, snooze'dan keyin, bir martalik; tun uz/ru/en; nuqta/ga; plan_fires; missed alert; callback 64 bayt). ruff, mypy strict, pytest (446) yashil.
