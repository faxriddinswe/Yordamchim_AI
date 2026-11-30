# Handoff: finance-engineer (Faza 3: F3 Moliya, servis qatlami)

Sana: 2026-11-30. Handlerlar (bot-ux) va wiring hali yozilmagan. Tekshiruv: ruff check/format (finance fayllari), mypy strict (finance toza; butun repo'dagi yagona xato `tests/gmail_helpers.py:178` boshqa agent hududi), pytest 655 yashil, `app/modules/finance` coverage 99%.

## Nima qilindi
| Joy | Mazmun |
|---|---|
| `migrations/versions/20261130_0004_finance.py` | revision `0004` (down `0003`): `finance_categories`, `finance_entries`, `budgets`, `budget_alerts`. `alembic check` toza, downgrade `0003` ga sinalgan. Karta/CVV ustuni YO'Q (testda tekshiriladi) |
| `app/modules/finance/` | `models`, `repository` (har metod `user_id`), `service.FinanceService`, `parser` (qoida + LLM), `rules` (qoidaviy parser), `defaults` (13 standart kategoriya + kalit so'zlar), `reporting`, `charts` (PNG), `export` (CSV), `sections` (SectionProvider'lar), `jobs` (haftalik/oylik), `wipe`, `texts`, `money`, `schemas`, `errors`, `api` (public import nuqtasi) |
| `app/models.py` | `finance_models` importi (Alembic/testlar uchun; boshqa o'zgarish yo'q) |
| `pyproject.toml`, `uv.lock` | `matplotlib==3.11.2` (PyPI 2026-11-30; tranzitiv: numpy 2.5.5, pillow 13.0.0, fonttools 4.69.1, kiwisolver 1.5.1, contourpy 1.4.0, cycler 0.12.1, pyparsing 3.3.3, python-dateutil 4.0.0). `uv lock --check` yashil |
| `docs/research/humo-options.md` | Humo (a)/(b)/(c) taqqoslash, risklar, narx, ToS, tavsiya. **Hech narsa qurilmagan** |
| `docs/OPEN_QUESTIONS.md` | G bo'limi (# VERIFY ro'yxati) |
| testlar | `tests/test_finance_parser.py`, `test_finance_service.py`, `test_finance_reports.py`, `finance_helpers.py` (100 test) |

Image hajmi ta'siri: o'rnatilgan `matplotlib` ~25 MB, `numpy` ~30 MB, `PIL` ~6 MB, `kiwisolver` ~6 MB, qolganlari ~5 MB: jami taxminan +75-85 MB (wheel'lar: matplotlib 9.9 MB). Real `docker build` bilan o'lchanmadi (# VERIFY, devops).

## Sxema qarorlari (DB_SCHEMA.md dan farq; solution-architect hujjatni yangilasin)
- `category_aliases` jadvali YO'Q (YAGNI): alias/kalit so'z xaritasi kodda (`defaults.py`), standart kategoriya `finance_categories.code` bilan belgilanadi (nomi o'zgarsa ham xarita ishlaydi). Foydalanuvchi qo'shgan kategoriya nomi matnda uchrasa mos keladi.
- `finance_categories.created_at`, `code` ustunlari qo'shildi. `budgets`: `effective_from` o'rniga `updated_at`; `period` hozir faqat `month` (CHECK); UNIQUE(user, category, period) (umumiy limit `category_id NULL`: bittaligi servisda ta'minlanadi, SQLite NULL'lari UNIQUE'da farqli). `finance_entries.amount_minor > 0` CHECK; `status` ustuni bor, lekin kutilayotgan tasdiqlar `pending_actions`da saqlanadi (jadvalda doim `confirmed`).
- Pul: `amount_minor` BIGINT, UZS minor=2 (SIX ISO 4217 `CcyMnrUnts=2` bilan tasdiqlandi). Maks. summa 100 mlrd asosiy birlik.

## Qanday ishlatish (bot-ux)
Servis `app.modules.finance.api` dan: `FinanceService(session_factory, clock, llm|None, sender: TextSender)`; hamma metod `UserContext` oladi.
```python
out = await finance.add_from_text(
    ctx, text, idempotency_key=f"tg:{message.message_id}", source="text" | "voice"
)
if out.result is not None:  # yozildi
    (
        out.result.entry,
        out.result.duplicate,
        out.result.alerts,
    )  # alertlar ALLAQACHON yuborilgan (sender orqali)
else:  # tasdiq kerak (ishonch < 0.8 yoki summa 0)
    pid = await finance.stash(
        ctx, out.parsed, source=...
    )  # pending_actions, kind "finance.confirm", TTL 24 soat
    # out.parsed: kind, amount_minor, currency, category_name, note, confidence -> [Confirm]/[Edit] tugmalari (callback: faqat pid)
res = await finance.confirm_pending(
    ctx, pid
)  # None = muddati o'tgan/ikkinchi bosish; summa 0 -> ValidationFailed
# [Edit]: foydalanuvchi to'g'rilangan matn yuboradi:
await finance.add_from_text(
    ctx, new_text, trusted=True, idempotency_key=...
)  # summa>0 bo'lsa darhol yoziladi
```
Boshqa metodlar: `record(...)` (qo'lda, minor-unit), `get`, `list_entries(start,end,kind,category_id,limit,offset) -> EntryPage`, `update_entry(entry_id, amount_minor=, category_id=, note=, day=)` (berilmaganlari o'zgarmaydi), `delete_entry` (soft + audit), `list_categories/add_category/rename_category/archive_category/unarchive_category`, `set_budget(category_id|None, limit_minor, currency)`, `remove_budget`, `budget_overview`, `report(ctx, "week"|"month", offset=0|-1)`, `report_chart(report) -> PNG bytes|None`, `export_csv(ctx, start=, end=) -> bytes` (UTF-8 BOM; faylni bot `send_document` bilan yuboradi), `day_summary`. Formatlash: `fmt_report`, `fmt_entry_line`, `fmt_budget_line`, `format_amount`. Xatolar: `EntryNotFound`, `CategoryNotFound`, `ValidationFailed` (kodlar: `finance_amount`, `category_exists`, `category_protected`, ...).
- Birinchi chaqiruvda standart kategoriyalar (S5, 13 ta) o'zi yaratiladi (idempotent, `/wipe`dan keyin qayta yaratiladi). Q3 javobi yo'q: limit YO'Q (alert yo'q), `/budget` bilan qo'yiladi.
- Parser: `"taksi 25000"`, `"maosh 5 mln"`, `"5k"`, `"obed 45 ming"`, `"кофе 15к"`, `"$12.50"`, `"kecha taksi 30k"` (kecha/вчера/yesterday -> kecha sanasi). Kategoriyasiz yoki bir nechta summa/valyuta chalkash bo'lsa ishonch < 0.8 -> (summa bo'lsa) LLM bir marta -> baribir past bo'lsa Confirm/Edit. LLM o'chiq/xato -> qoidaviy natija + tasdiq. Matnda raqam bo'lmasa LLM chaqirilmaydi. LLM summasi faqat `FinanceOutput.total_minor()` orqali; qoida va LLM summalari farq qilsa ishonch 0.6.
- Alert: 80% va 100%, har (budget, oy, chegara) uchun bir marta (`budget_alerts` UNIQUE, claim-then-send, yuborish xatosida claim qaytariladi). Bir sakrashda ikkala chegara o'tilsa bitta (100%) xabar. Limit o'zgarsa joriy oy alertlari qayta ochiladi. Faqat joriy (Asia/Tashkent) oy yozuvlari tekshiriladi; valyuta boshqacha bo'lsa hisobga olinmaydi.

## Ulash talablari (men tegmadim: boshqa agent hududi / parallel tahrir)
1. **`app/wiring.py` (scheduler/core)**: 
   ```python
   finance = FinanceService(
       session_factory, clock, None if isinstance(llm, DisabledLLM) else llm, notifier
   )
   builder.register(YesterdaySpendSection(finance))
   builder.register(TodayBudgetSection(finance))
   register_finance_jobs(registry, FinanceReportRunner(session_factory, clock, finance, notifier))
   await ensure_finance_jobs(scheduler.repo, clock, ctx)
   maintenance.register("finance_deleted", finance.purge_deleted)  # soft-delete 30 kundan keyin
   register_finance_wipe(registry, session_factory)  # build_wipe_registry ichida; nom "finance"
   ```
   `build_wipe_registry` ro'yxatiga `finance` qo'shilsa `tests/test_wipe_modules.py` dagi nomlar ro'yxati yangilanishi kerak. `FinanceService` ni `dp.workflow_data["finance"]` ga qo'ying.
2. **`app/bot/scheduler_notifier.py` (bot-ux/scheduler)**: `TelegramNotifier.send_photo(telegram_user_id: int, photo: bytes, caption: str) -> int | None` (aiogram `send_photo` + `BufferedInputFile`). U bo'lmasa haftalik/oylik hisobot faqat matn yuboradi (job `getattr(sender, "send_photo")` bilan aniqlaydi). `/report week|month` buyrug'i uchun bot: `report -> fmt_report + report_chart -> send_photo`.
3. **`.github/workflows/ci.yml`**: coverage hozir faqat `app/core`; `--cov=app/modules/finance` qo'shish tavsiya (99%).
4. **Docker**: `MPLCONFIGDIR` `/tmp/mplconfig` (kodda `os.environ.setdefault`), compose'da `/tmp` tmpfs bor (noexec — shrift keshi uchun yetarli). Birinchi diagramma ~1-2 s (shrift keshi qurilishi), keyingilari tez; matplotlib kech import qilinadi, `Figure` (pyplot emas) + global lock bilan thread executor'da ishlaydi.
5. **Hisobot jobi**: `finance.report.weekly` (`09:00@mon`, o'tgan to'liq hafta), `finance.report.monthly` (har kuni `09:00`, faqat oyning 1-kuni, o'tgan oy); yozuv yo'q davr uchun hech narsa yuborilmaydi; `settings['finance.last_sent.<weekly|monthly>']` bilan idempotent; misfire grace 3 soat. Yoqish/o'chirish sozlamasi YO'Q (YAGNI; kerak bo'lsa `ReportSettings` uslubida qo'shiladi).

## Xavfsizlik / maxfiylik
- Karta (Luhn yoki 4-4-4-4 guruh) summa sifatida o'qilmaydi, izohda `[karta]` ga almashadi; OTP/parol/kalit `app.llm.sanitize.mask_text` bilan maskalanadi (qoida natijasi, LLM natijasi va qo'lda `note` uchun). LLM'ga faqat maskalangan, 500 belgigacha matn ketadi.
- Log: faqat event, `entry_id`, `budget_id`, `threshold`, `source`, xato turi. Summa/izoh/kategoriya nomi yo'q (test tekshiradi). Audit: `finance.delete` (faqat id).
- user_id izolyatsiyasi: har repository metodi `user_id` oladi; boshqa foydalanuvchi yozuvi/kategoriyasi/idempotency_key'i ko'rinmaydi/to'qnashmaydi (testlar).
- CSV: `=`, `+`, `-`, `@`, TAB, CR (bosh bo'shliq/NBSP/ZWSP dan keyin ham) bilan boshlanuvchi matn hujayralariga `'` qo'shiladi (`category`, `note`); summa nuqtali `25000.00`. Diagramma: faqat kategoriya nomlari va jamilar (izoh/ID yo'q); hisobot matnida ham izoh yo'q.
- `/wipe finance`: `budget_alerts`, `budgets`, `finance_entries`, `finance_categories`, `pending_actions` (`finance.%`), `settings` (`finance.%`) va `llm_cache` dagi BUTUN `finance_parse` keshi (kalit xesh, matn bo'yicha tanlab bo'lmaydi). Idempotent; wipe'dan keyin servis qayta ishlaydi. `soft-delete` qilingan yozuvlar 30 kundan keyin `purge_deleted` bilan o'chadi.

## # VERIFY ro'yxati
1. Qoidaviy parser kalit so'zlari uz/ru/en subset (evristik); real xabarlar bilan to'ldiriladi.
2. `finance_parse` v2 prompti real modelda sinalmagan (llm-engineer eval).
3. matplotlib image hajmi va Docker build (devops); birinchi diagramma vaqti real konteynerda.
4. Humo formatlari/variantlar: `docs/research/humo-options.md` (faqat taqqoslash).
5. UZS minor unit=2 YOPILDI (SIX).

## Ochiq xavflar
- Bir process faraz: alert claim DB'da (restart-safe), lekin sender xatosi bilan yuborish orasida crash = alert yo'qolishi mumkin (claim'dan keyin, yuborishdan oldin; "at-most-once" tanlandi, dublikatdan ko'ra).
- Rasm yuborilib matn yuborilmasa retry rasmni qayta yuboradi (qabul qilingan, ADR-0001 kabi).
- Kategoriya "Boshqa" fallback: kalit so'z topilmasa yozuv "Boshqa"ga tushadi (ishonch 0.7 -> tasdiq so'raladi, shuning uchun jim xato emas; trusted [Edit] yo'lida tasdiqsiz yoziladi).
- Ko'p valyutali hisobotda asosiy valyuta = eng ko'p chiqimli valyuta; qolganlari matnda qisqa qator, diagrammada yo'q.
- Soft-delete qilingan yozuv UNIQUE(user, idempotency_key) ni band qiladi (30 kungacha): o'chirilgan xabarni qayta yuborish "duplicate" bo'lib o'tadi? Yo'q: `entry_by_key` o'chirilganlarni ham topadi va mavjudni qaytaradi (`duplicate=True`), o'chirilgan yozuv qaytarilmaydi. Foydalanuvchi o'chirib qayta yozmoqchi bo'lsa yangi message_id bilan yuboriladi (odatiy holat).
- `ruff format tests` ni butun papkada ishga tushirdim (boshqa agent fayllari ham formatlangan bo'lishi mumkin: faqat format, mantiq emas).
