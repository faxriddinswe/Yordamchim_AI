# Handoff: bot-ux-engineer (Faza 1: bot asoslari)

Sana: 2026-11-30. 53 test (13 yangi `tests/test_bot.py`), ruff, ruff format, mypy strict yashil.

## Nima qilindi
| Fayl | Mazmun |
|---|---|
| `app/bot/i18n.py` | Barcha o'zbekcha matnlar (`UZ` lug'ati) + `t(key, locale, **params)`; noma'lum kalit KeyError |
| `app/bot/commands.py` | `CommandRegistry` (/help va Telegram buyruqlar menyusi shu yerdan) |
| `app/bot/router.py` | `build_registry()`, `build_root_router(extra)`: errors, basic, extra (feature routerlar), fallback |
| `app/bot/handlers/basic.py` | /start, /help, /health (`HealthService.run()`); faqat chaqirish + formatlash |
| `app/bot/handlers/errors.py` | Global xato handler: AppError turiga qarab o'zbekcha xabar; logda faqat tur, kod, update_id |
| `app/bot/handlers/fallback.py` | Noma'lum `/buyruq` uchun javob (oxirgi router) |
| `app/bot/handlers/cost.py` | /cost ulanish joyi: `CostReporter` Protocol + `build_cost_router(reporter, registry)`. main.py'da ULANMAGAN |
| `app/bot/keyboards/confirm.py` | `ConfirmCb` (`cf:<ok|edit|no>:<pending_id>:<owner_id>`, <=64 bayt), `confirm_keyboard()`, `OwnerBoundFilter` |
| `app/main.py` | `build_dispatcher(owner_mw, health, registry)`; `Dispatcher(health=..., commands=...)` workflow_data; `set_my_commands` |

## Qanday ishlatish
- Yangi buyruq: handler yoz, `registry.register("nom", "cmd.nom")`, `i18n.UZ` ga `cmd.nom` qo'sh, routerni `build_root_router(extra=[...])` ga ber.
- Routerlar FABRIKA funksiyalar (`build_router()`): aiogram router'ni ikki marta ulashga ruxsat bermaydi.
- Tasdiqlash: `confirm_keyboard(pending_id, user_ctx.user_id)`; handlerda `@router.callback_query(ConfirmCb.filter(), OwnerBoundFilter())`, `callback_data: ConfirmCb` olinadi; pending_actions bilan ishlash servisda.
- /cost ulash: llm-engineer `render_summary(user_ctx) -> str` beradigan obyekt (yoki adapter) yozsa, main.py'da `build_root_router([build_cost_router(reporter, registry)])`. Hozir `build_dispatcher` bu uchun `extra` parametri qabul qilmaydi; ulashda qo'shiladi (1 qator).

## # VERIFY / ochiq xavflar
1. Aiogram 3.34.0 manbasidan tekshirildi: `CallbackData` `aiogram.filters.callback_data` da (mypy `aiogram.filters` dan import qilishga ruxsat bermaydi), `pack()` 64 dan oshsa ValueError, `Router.errors`, `ErrorEvent`. Real Telegram bilan end-to-end sinalmadi.
2. `set_my_commands` real tokenda ishlashi sinalmadi (Telegram xato bersa startup yiqiladi; kerak bo'lsa try/except qo'shish).
3. `/cost` protokoli (`CostReporter`) llm-engineer interfeysi bilan kelishilmagan.
4. Xato handler traceback'ni log qilmaydi (maxfiylik); disk debugging uchun faqat tur va kod. Kerak bo'lsa egasi bilan qayta ko'rib chiqish.
5. Ovozli xabar qabuli, [Edit] oqimi (FSM), callback handlerlari keyingi qadamlarda; hozir faqat klaviatura/callback tuzilmasi tayyor.
6. `owner_id` callback'da ichki `users.id`; Telegram chat ID emas.

## Yangilanish: LLM ulandi (2026-11-30)
- `app/bot/cost_reporter.py`: `LLMCostReporter` (`CostReporter` adapteri) + `format_cost_report`; `cost_report()` dan oy sarfi, % byudjet, qattiq limit, prognoz, kesh hit %, task bo'yicha taqsimot. DisabledLLM bo'lsa ham ishlaydi (sarf 0 + "LLM sozlanmagan" qatori).
- `app/bot/notifications.py`: `make_budget_hook(bot, owner_chat_id)`; warn/soft_cap/hard_cap uchun o'zbekcha xabar (`budget.*` i18n). Hook xatoni ko'taradi: `BudgetGuard` ushlaydi va keyingi safar qayta urinadi (xabar yuborilmagan hisoblanadi). Summalar logga yozilmaydi.
- `app/main.py`: `Bot` LLM'dan oldin yaratiladi; `build_llm(..., notify=hook)`; `build_dispatcher(owner_mw, health, registry, *, extra=(), llm=None, usage_recorder=None, budget_guard=None)`. `llm`, `usage_recorder`, `budget_guard` `dp.workflow_data` orqali handlerga nomi bilan inject bo'ladi (hozircha ishlatuvchi handler yo'q). /cost endi /help va buyruqlar menyusida.
- Testlar: `tests/test_bot_llm_wiring.py` (89 test yashil; ruff, format, mypy strict).
- Chegara: owner chat id = `OWNER_TELEGRAM_ID` (private chat); egasi botga kamida bir marta /start yozmagan bo'lsa Telegram xabarni rad etadi, hook xato ko'taradi va qayta uriniladi.
- # VERIFY: real Telegram'da hook xabari va /cost sinalmadi.


# Faza 2: bot handlerlari (2026-11-30)

ruff, ruff format, mypy strict toza; 426 test yashil (21 yangi: `tests/test_bot_handlers.py`, `tests/test_main_shutdown.py`, harness `tests/bot_helpers.py`).

## Nima qilindi
| Joy | Mazmun |
|---|---|
| `app/bot/handlers/reminders.py` | `/remind`, `/reminders` (tugmali ro'yxat), `/offsets <id> 1kun 1soat 30daq 0`, eslatma tugmalari (`ReminderCb`), [Edit] holati (FSM `ReminderEdit`), erkin matn fallback |
| `app/bot/handlers/notes.py` | `/note`, `/notes [#teg]`, `/find`, `/delnote`, "Saqla: ..." (mos kelmasa `SkipHandler`) |
| `app/bot/handlers/reports.py` | `/reports`, `/morning`, `/evening` (`HH:MM`, `on`, `off`; vaqt qo'yilsa avtomatik yoqiladi) |
| `app/bot/handlers/wipe.py`, `services/wipe_flow.py` | `/wipe <modul\|all>` |
| `app/bot/handlers/confirm.py` | Umumiy `ConfirmCb` handleri (OwnerBoundFilter) + begona owner tugmasi -> "sizga tegishli emas" |
| `app/bot/services/` | `PendingStore`, `ConfirmationService` (kind bo'yicha yo'naltirish), `ReminderFlow`, `WipeFlow`, `Reply` DTO |
| `app/bot/keyboards/reminders.py` | `reminder_keyboard`, `list_keyboard`, `reminder_markup(FireMessage)` hook (`app/wiring.py` da `TelegramNotifier(bot, reminder_markup=...)`) |
| `app/bot/parsing.py` | `parse_offsets`, `looks_like_reminder` |
| `app/bot/router.py` | `build_registry` yangi buyruqlar bilan (/help va menyu shundan), `build_feature_routers()` (tartib muhim) |
| `app/main.py` | servislar ulandi; `WipeRegistry` (notes, reminders, reports, llm_cache); signal bilan toza to'xtatish |

workflow_data nomlari: `reminders`, `report_settings`, `alerts`, `notes`, `confirmations`, `reminder_flow`, `wipe_flow`.

## Oqimlar
- **Tasdiq**: `PendingStore.create` -> `confirm_keyboard(pid, user_id)`; `ConfirmCb` handleri `claim` (atomik, bir martalik) qiladi; ikkinchi bosish/eskirgan -> `confirm.stale`; boshqa `owner_id` -> `OwnerBoundFilter` o'tkazmaydi, claim sarflanmaydi. [Edit]: foydalanuvchi eslatmani to'liq qayta yozadi (FSM MemoryStorage, restartda yo'qoladi).
- **/wipe**: (1) `/wipe notes` -> ogohlantirish + [Tasdiqlash]; (2) tugma -> bir martalik kod (5 daq), foydalanuvchi `WIPE <12 belgi>` yozadi; noto'g'ri/eskirgan/ikkinchi marta -> hech narsa o'chmaydi. So'ng ixtiyoriy `backup` hook (xato bersa o'chirilmaydi), `WipeRegistry.wipe(only=...)`, `audit_log("wipe", entity=modullar)`.
- **Fallback qoidasi (erkin matn)**: boshqa handlerga mos kelmagan matn (buyruq emas, "Saqla:" emas): (1) `looks_like_reminder` (raqam yoki vaqt so'zi) bo'lmasa -> "Tushunmadim", LLM CHAQIRILMAYDI; (2) bo'lsa `ReminderService.create_from_text`: qoidaviy parser ishonchi >= 0.8 bo'lsa LLM yo'q; past bo'lsa parser LLM'ni BIR marta chaqiradi (qayta urinish yo'q); (3) ishonch past -> [Confirm]/[Edit]; vaqt yo'q -> "vaqtni aniqlay olmadim"; `ReminderParseFailed` -> "tushunmadim". Idempotency: `tg:<message_id>`, tasdiqda `pend:<pending_id>`. `/remind <matn>` filtrni chetlab o'tadi.
- **Toza to'xtatish**: aiogram `start_polling(handle_signals=True)` SIGTERM/SIGINT'ni o'zi ushlaydi (aiogram 3.34 manbasida tekshirildi); qo'shimcha `install_shutdown_signals` startup davridagi signalni ham `task.cancel()` ga aylantiradi; `finally` -> `scheduler_rt.stop()` -> `heartbeat.mark_clean_shutdown()` -> restartda yolg'on "crash" xabari yo'q. `allowed_updates=["message","callback_query"]` (`ALLOWED_UPDATES`). Scheduler handoff'dagi "SIGTERM toza to'xtatmaydi" VERIFY bandi shu bilan yopildi (real `docker stop` bilan sinash qoldi).

## # VERIFY / ochiq xavflar
1. Real Telegram bilan sinalmadi (barcha test aiogram `feed_update` + `Message.answer` monkeypatch).
2. Real `docker stop` SIGTERM -> "clean" belgisi sinalmadi (faqat birlik test: signal -> cancel -> finally).
3. `looks_like_reminder` evristik (uz/ru/en so'zlar); vaqt so'zi/raqamsiz eslatma ("onamga qo'ng'iroq qil" + vaqt yo'q) baribir vaqt so'raydi/"tushunmadim" deydi. `/remind` bilan chetlab o'tish mumkin.
4. [Edit] holati xotirada; restartdan keyin keyingi matn oddiy matn sifatida talqin qilinadi. Edit holatida buyruq yuborilsa holat saqlanadi (keyingi oddiy matn tahrir hisoblanadi).
5. Wipe `backup` hook'i `WipeFlow(backup=...)` parametri; devops backup funksiyasi ulanmagan (main.py'da `None`). `llm_cache` wipe user-scoped emas.
6. `/wipe` kodi xabar matnida ko'rinadi (plain text, parse_mode yo'q); begona kirishdan OwnerOnly middleware himoya qiladi.
7. Ovozli xabar qabuli hali yo'q (STT keyingi qadam); matn bo'lmagan kontent `error.unsupported`.
8. `tests/test_owner_only.py`: asyncio `Task-N` nomi "-100"/"999" tekshiruvlarini buzgani uchun tuzatildi (regex bilan olib tashlanadi).


# Faza 3-4 integratsiyasi: Moliya + Gmail + wiring (2026-11-30)

ruff, ruff format, mypy strict (219 fayl) toza; 725 test yashil (23 yangi: `tests/test_bot_finance_gmail.py`); umumiy coverage 96%.

## Nima qilindi
| Joy | Mazmun |
|---|---|
| `app/wiring.py` | `FinanceService` (LLM o'chiq bo'lsa `None`; sender = `TelegramNotifier`), `YesterdaySpendSection` + `TodayBudgetSection` -> `ReportBuilder`, `register_finance_jobs` + `ensure_finance_jobs`, `maintenance.register("finance_deleted", finance.purge_deleted)`, `build_wipe_registry` ichida `register_finance_wipe` (nom `finance`; endi nomlar: finance, llm_cache, notes, pending_actions, reminders, reports, scheduled_jobs, + gmail). `SchedulerRuntime.finance` |
| `app/main.py` | `FinanceFlow`, `GmailFlow`, `TextRouter` servislari; `build_wipe_registry(..., clock=clock)` (audit); `WipeFlow(last_backup=, backup_max_age_hours=)`; workflow_data: `finance`, `finance_flow`, `gmail_flow`, `text_router`, `gmail` (None bo'lishi mumkin) |
| `app/bot/scheduler_notifier.py` | `TelegramNotifier.send_photo(telegram_user_id, photo, caption) -> message_id` (`BufferedInputFile`, caption <= 1000 belgi). Matn/caption/rasm logga yozilmaydi. Haftalik/oylik hisobot job'i `getattr(sender, "send_photo")` orqali diagramma yuboradi |
| `app/bot/handlers/finance.py`, `services/finance_flow.py` | /fin, /expenses, /income (`[week\|month]`, oxirgi 10 ta), /editentry `<id> summa\|kategoriya\|izoh <qiymat>`, /delentry `<id>` (Confirm/Cancel), /categories (`add <nom> [kirim]`, `rename <id> <nom>`, `archive <id>`, `restore <id>`), /budget `<kategoriya\|umumiy> <summa>` va `/budget remove <kat>`, /budgets, /report `week\|month` (rasm + matn), /export (CSV hujjat). Alert xabarlari `FinanceService` ichida notifier orqali yuboriladi (bot ularni takrorlamaydi) |
| `app/bot/handlers/routing.py`, `services/text_router.py`, `keyboards/route.py` | Erkin matn yo'naltirish (pastda) |
| `app/bot/handlers/gmail.py`, `services/gmail_flow.py` | /gmail connect, code, status, digest, sync, disconnect |
| `app/bot/services/wipe_flow.py`, `i18n.py` | `wipe.warn`: haqiqiy chegara (`settings.backup_max_age_hours`, 26) + "Oxirgi backup: <mahalliy vaqt>" (`BackupStatus.last_backup_at`; noma'lum bo'lsa "noma'lum"); `wipe.backup_failed` endi `audit_log` ga `wipe.backup_failed` (entity = modullar) yoziladi |
| `app/core/config.py` | `APP_ENV=prod` va `BACKUP_REQUIRED_FOR_WIPE=false` -> fail-fast xato (`_check_prod_backup`) |
| `app/modules/finance/routing.py` (+ `api.py` eksport) | Yangi, kichik: `looks_like_expense(text)` (qoidaviy parser: summa > 0 VA kategoriya kalit so'zi) va `parse_amount(text)` ("30k" -> (3000000, "UZS")), LLM/DB'siz. Finance ichki mantiqi o'zgarmadi |
| `tests/` | `bot_helpers.build_harness(gmail=, **wipe_kw)` finance/gmail servislari bilan; `test_wipe_modules` nomlari `finance` bilan; `test_alerts_heartbeat_maintenance` finance job kindlari |

## Yo'naltirish qoidasi (erkin matn: moliya yoki eslatma; LLM ISHLATILMAYDI)
`app/bot/parsing.py::route_text` (+ `TextRouter`). Tartib: boshqa buyruq/"Saqla:"/wipe kodi -> **moliya/yo'naltirish** -> eslatma fallback. [Edit] holatidagi (FSM) matn yo'naltirilmaydi.
1. `E` = soat belgilari ("10:30", "5da") olib tashlangan matnda `looks_like_expense` (qoidaviy summa + kategoriya kalit so'zi). `T` = eslatma ishorasi (ertaga, indin, eslat, remind, завтра, hafta kunlari, soat/daqiqa, soat belgisi). "bugun/kecha" ishora EMAS (xarajat sanasi).
2. `E` va not `T` -> moliya ("taksi 25000", "maosh 5 mln", "kecha taksi 30k").
3. `E` va `T` -> so'raladi: [Xarajat] [Eslatma] [Bekor] (pending `route.choice`, TTL 15 daq, ikki marta bosish "eskirgan"; "taksi ertaga 25000").
4. Aks holda -> eski eslatma oqimi (`looks_like_reminder` darvozasi): "ertaga 10:00 taksi chaqirish", "ertaga 5da dars" (summa emas, soat).
Moliya oqimi: ishonch >= 0.8 -> darhol yoziladi; past -> `stash` + [Confirm]/[Edit]/[Cancel]; Edit -> foydalanuvchi matnni qayta yozadi -> `add_from_text(trusted=True)`. Idempotency `tg:<message_id>`; tasdiqda `pending:<id>`.

## Qarorlar / chetlanishlar
- Tasdiqda `FinanceService.confirm_pending` EMAS, `add_parsed(ParsedEntry.from_payload(payload), key=f"pending:{id}")` chaqiriladi: `ConfirmationService.handle` pending'ni o'zi claim qiladi, `confirm_pending` esa yana claim qilardi (ikkinchisi doim None). Natija bir xil (bir xil idempotency kaliti), qo'shimcha `ValidationFailed` -> "summa noto'g'ri".
- `/delentry` va `/gmail disconnect` alohida [Tasdiqlash]/[Bekor] bilan (pending `finance.delete`, `gmail.disconnect`).
- `/gmail code <manzil>`: xabar servisdan OLDIN `message.delete()` bilan o'chiriladi; o'chmasa javobda "OGOHLANTIRISH: o'zingiz o'chiring". Xato xabarlarida faqat `e.code` (sir yo'q). Kod/manzil logga yozilmaydi. `gmail=None` -> har kichik buyruq "Gmail sozlanmagan" (kod xabari baribir o'chiriladi).
- `/gmail digest`: jo'natuvchi FAQAT ismi (manzil ko'rsatilmaydi), sezgir xatlar faqat soni.
- Ovozli xabar qabuli (STT) hali yo'q: `FinanceFlow.add_text(source="voice")` tayyor, lekin handler yo'q (matn bo'lmagan kontent `error.unsupported`).

## # VERIFY
1. Real Telegram bilan hech narsa sinalmadi (feed_update + `Message.*` monkeypatch). `message.delete()` private chatda foydalanuvchi xabarini o'chira olishi (Bot API: private chatlarda ruxsat) real bot bilan tasdiqlanmagan.
2. `answer_photo`/`answer_document` real chaqiruvi (BufferedInputFile) sinalmadi; `send_photo` fake bot bilan.
3. Qoidaviy `looks_like_expense` kalit so'zlari evristik (finance defaults). "dars" (Ta'lim) kabi so'zlar vaqt ishorasi bilan kelsa so'raladi; ishorasiz "dars 50000" -> xarajat.
4. Diagramma birinchi chaqiruvda ~1-2 s (matplotlib shrift keshi), handler bu vaqtda bloklanmaydi (executor), lekin foydalanuvchi kutadi.
5. Docker: matplotlib image hajmi (devops).

## Ochiq xavflar
- Eslatma matni xarajat kalit so'zi + summa + vaqt ishorasisiz bo'lsa ("dars 50000 to'lash" kabi) moliyaga ketadi; `/remind` bilan chetlab o'tiladi.
- `/export` CSV Telegram orqali yuboriladi (izohlar bilan; egasi chatida qoladi). Maxfiylik: `/wipe finance` Telegram'dagi faylni o'chirmaydi.
- `ConfirmationService` claim-then-handle: handler xatosida pending allaqachon sarflangan (foydalanuvchi qayta yozadi).
- Kutilmagan test beqarorligi: bitta to'liq `pytest` yurishida `tests/test_bot.py::test_error_handler_replies_and_logs_no_content` bir marta yiqildi, qayta yurishlarda (3 marta) o'tdi (log capture tartibi; paralel agent yuki bilan bog'liq bo'lishi mumkin). Sababi tekshirilmadi.
