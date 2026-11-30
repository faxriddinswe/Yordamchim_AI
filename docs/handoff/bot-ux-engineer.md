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
