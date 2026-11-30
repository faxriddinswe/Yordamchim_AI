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
