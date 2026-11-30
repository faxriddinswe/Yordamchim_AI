"""Barcha foydalanuvchi matnlari (o'zbekcha, lotin) bir joyda. Handlerlarda matn qattiq yozilmaydi.

Yangi til qo'shish: `CATALOGS` ga yangi lug'at. Hozir faqat "uz".
Matnlarda sir, summa yoki xabar tanasi bo'lmaydi.
"""

from __future__ import annotations

from typing import Final

DEFAULT_LOCALE: Final = "uz"

UZ: Final[dict[str, str]] = {
    # Buyruqlar tavsifi (/help va Telegram buyruqlar menyusi)
    "cmd.start": "Botni ishga tushirish",
    "cmd.help": "Mavjud buyruqlar ro'yxati",
    "cmd.health": "Tizim holatini tekshirish",
    "cmd.cost": "Oylik LLM xarajati",
    "cmd.remind": "Eslatma qo'shish: /remind ertaga 10da dars",
    "cmd.reminders": "Faol eslatmalar ro'yxati",
    "cmd.offsets": "Eslatma oldindan xabarlarini sozlash",
    "cmd.note": "Qayd saqlash: /note matn",
    "cmd.notes": "So'nggi qaydlar (/notes #teg)",
    "cmd.find": "Qaydlardan qidirish: /find so'z",
    "cmd.delnote": "Qaydni o'chirish: /delnote raqam",
    "cmd.reports": "Hisobotlar holati",
    "cmd.morning": "Ertalabki hisobot: /morning 08:00 | on | off",
    "cmd.evening": "Kechki hisobot: /evening 20:00 | on | off",
    "cmd.wipe": "Ma'lumotlarni o'chirish: /wipe modul | all",
    "cmd.fin": "Oxirgi kirim-chiqimlar: /fin [week|month]",
    "cmd.expenses": "Chiqimlar ro'yxati: /expenses [week|month]",
    "cmd.income": "Kirimlar ro'yxati: /income [week|month]",
    "cmd.editentry": "Yozuvni tahrirlash: /editentry id summa|kategoriya|izoh qiymat",
    "cmd.delentry": "Yozuvni o'chirish: /delentry id",
    "cmd.categories": "Kategoriyalar: /categories [add|rename|archive|restore]",
    "cmd.budget": "Oylik limit: /budget kategoriya summa",
    "cmd.budgets": "Byudjetlar holati",
    "cmd.report": "Moliya hisoboti: /report week|month",
    "cmd.export": "Moliya yozuvlarini CSV qilib yuborish",
    "cmd.gmail": "Gmail: /gmail connect|status|digest|sync|disconnect",
    # /start, /help
    "start.text": (
        "Salom! Men Yordamchim: shaxsiy yordamchi botingizman.\n"
        "Buyruqlar ro'yxati uchun /help ni bosing."
    ),
    "help.title": "Mavjud buyruqlar:",
    "help.line": "/{name}: {description}",
    "help.footer": (
        'Oddiy matn yozsangiz ham bo\'ladi: "ertaga 10da dars" (eslatma), '
        '"taksi 25000" yoki "maosh 5 mln" (moliya), "Saqla: matn" (qayd).'
    ),
    # /health
    "health.ok": "Hammasi joyida.",
    "health.fail": "Muammo bor.",
    "health.line_ok": "OK: {name}",
    "health.line_fail": "XATO: {name}",
    # /cost
    "cost.unavailable": "Xarajat hisoboti hali ulanmagan.",
    "cost.title": "LLM xarajati, {month}",
    "cost.spent": "Sarf: ${spent} / ${budget} ({percent}%)",
    "cost.hard_cap": "Qattiq limit: ${hard_cap}",
    "cost.projected": "Oy oxirigacha prognoz: ${projected}",
    "cost.cache": "Kesh: {hits} ta hit, {calls} ta haqiqiy chaqiruv ({percent}% hit)",
    "cost.by_task_header": "Task bo'yicha:",
    "cost.task_line": "- {task}: ${cost} ({calls} chaqiruv)",
    "cost.no_usage": "Bu oy hali LLM sarfi yo'q.",
    "cost.llm_disabled": "LLM sozlanmagan (LLM_PROVIDER yo'q): qoidaviy rejim.",
    # Byudjet bildirishnomalari (egasiga)
    "budget.warn": (
        "LLM byudjeti ogohlantirishi ({month}): ${spent} sarflandi, "
        "byudjet ${limit} ning 80% dan oshdi."
    ),
    "budget.soft_cap": (
        "LLM oylik byudjeti ({month}) tugadi: ${spent} / ${limit}. "
        "Nomuhim LLM vazifalari o'chirildi, qoidaviy rejimga o'tildi."
    ),
    "budget.hard_cap": (
        "LLM qattiq limiti ({month}) tugadi: ${spent} / ${limit}. "
        "Barcha LLM chaqiruvlari (ovozli xabar ham) to'xtatildi."
    ),
    # Tasdiqlash tugmalari
    "btn.confirm": "Tasdiqlash",
    "btn.edit": "Tahrirlash",
    "btn.cancel": "Bekor qilish",
    "confirm.done": "Tasdiqlandi.",
    "confirm.cancelled": "Bekor qilindi.",
    "confirm.edit": "Tahrirlash uchun yangi qiymatni yuboring.",
    "confirm.not_yours": "Bu tugma sizga tegishli emas.",
    "confirm.stale": "Bu so'rov eskirgan yoki allaqachon bajarilgan.",
    # Eslatmalar
    "btn.done": "Bajarildi",
    "btn.snooze_10m": "10 daq",
    "btn.snooze_1h": "1 soat",
    "btn.snooze_tomorrow": "Ertaga",
    "btn.delete": "O'chirish",
    "reminder.created": "Eslatma qo'shildi (#{id}): {line}",
    "reminder.confirm_ask": "Eslatma: {when} - {text}\nTo'g'rimi?",
    "reminder.edit_prompt": "Eslatmani to'liq qayta yozing, masalan: ertaga 10:00 dars.",
    "reminder.needs_time": "Vaqtni aniqlay olmadim. Masalan: ertaga 10:00 dars.",
    "reminder.not_understood": (
        "Tushunmadim. Eslatma uchun vaqt yozing (ertaga 10da dars), qayd uchun: Saqla: matn."
    ),
    "reminder.invalid": "Eslatma vaqti o'tmishda yoki noto'g'ri. Qayta yozing.",
    "reminder.not_found": "Eslatma topilmadi.",
    "reminder.done": "Bajarildi.",
    "reminder.done_next": "Bajarildi. Keyingisi rejalashtirildi.",
    "reminder.deleted": "O'chirildi.",
    "reminder.snoozed": "Kechiktirildi.",
    "reminder.remind_usage": "Foydalanish: /remind ertaga 10da dars",
    "reminder.list_empty": "Faol eslatma yo'q.",
    "reminder.list_title": "Faol eslatmalar:",
    "reminder.list_hint": "Oldindan xabarlarni sozlash: /offsets 12 1kun 1soat 0",
    "reminder.offsets_usage": (
        "Foydalanish: /offsets <raqam> <1kun 1soat 30daq 0>. 0 = vaqtida. Eng ko'pi 5 ta."
    ),
    "reminder.offsets_set": "Eslatma #{id}: {count} ta xabar vaqti saqlandi.",
    # Qaydlar
    "note.saved": "Qayd saqlandi (#{id}).",
    "note.empty": "Qayd matni bo'sh. Foydalanish: /note matn",
    "note.too_long": "Qayd juda uzun (4000 belgigacha).",
    "note.list_empty": "Qaydlar yo'q.",
    "note.list_title": "So'nggi qaydlar:",
    "note.find_usage": "Foydalanish: /find so'z",
    "note.find_empty": "Hech narsa topilmadi.",
    "note.find_title": "Topilgan qaydlar:",
    "note.delete_usage": "Foydalanish: /delnote raqam",
    "note.deleted": "Qayd o'chirildi.",
    "note.not_found": "Bunday qayd yo'q.",
    # Hisobotlar
    "reports.title": "Hisobotlar:",
    "reports.line_morning": "Ertalabki: {time} ({state})",
    "reports.line_evening": "Kechki: {time} ({state})",
    "reports.on": "yoqilgan",
    "reports.off": "o'chirilgan",
    "reports.hint": "O'zgartirish: /morning 07:30, /evening off",
    "reports.kind_morning": "Ertalabki hisobot",
    "reports.kind_evening": "Kechki hisobot",
    "reports.enabled": "{kind} yoqildi.",
    "reports.disabled": "{kind} o'chirildi.",
    "reports.time_set": "{kind} vaqti: {time}.",
    "reports.usage": "Foydalanish: /{cmd} 08:00 | on | off",
    "reports.bad_time": "Vaqt formati noto'g'ri. Masalan: /{cmd} 07:30",
    # /wipe
    "wipe.usage": "Foydalanish: /wipe <modul> yoki /wipe all. Modullar: {modules}",
    "wipe.unknown": "Noma'lum modul. Mavjud: {modules}",
    "wipe.warn": (
        "DIQQAT: {modules} ma'lumotlari QAYTARIB BO'LMAS tarzda o'chiriladi. "
        "Oxirgi backup: {last}. Undan keyingi (eng ko'pi {hours} soatgacha) ma'lumot "
        "backupda yo'q bo'lishi mumkin; wipe qilingan ma'lumot shifrlangan backuplarda "
        "8 haftagacha qoladi. Davom etasizmi?"
    ),
    "wipe.last_unknown": "noma'lum",
    "wipe.code_ask": "Tasdiqlash uchun 5 daqiqa ichida shu xabarni yuboring:\nWIPE {code}",
    "wipe.code_invalid": "Kod noto'g'ri yoki eskirgan. Hech narsa o'chirilmadi.",
    "wipe.backup_failed": (
        "Yangi backup tasdiqlanmadi (oxirgi 26 soat ichida muvaffaqiyatli backup kerak), "
        "shuning uchun hech narsa o'chirilmadi. Backup servisini tekshiring."
    ),
    "wipe.done": "O'chirish yakunlandi:",
    "wipe.line_ok": "- {name}: {count} ta",
    "wipe.line_fail": "- {name}: XATO (o'chirilmadi)",
    # Moliya
    "fin.not_understood": "Summani aniqlay olmadim. Masalan: taksi 25000 yoki maosh 5 mln.",
    "fin.recorded": "Yozildi: {line}",
    "fin.duplicate": "Bu xabar allaqachon yozilgan: {line}",
    "fin.confirm_ask": "{kind}: {amount} - {category}\nTo'g'rimi?",
    "fin.kind_expense": "Chiqim",
    "fin.kind_income": "Kirim",
    "fin.uncategorized": "kategoriyasiz",
    "fin.edit_prompt": "Yozuvni to'liq qayta yozing, masalan: taksi 25000.",
    "fin.list_empty": "Yozuvlar yo'q.",
    "fin.list_title": "Oxirgi yozuvlar ({shown}/{total}):",
    "fin.list_hint": "Tahrirlash: /editentry id summa 30k. O'chirish: /delentry id.",
    "fin.usage_list": "Foydalanish: {cmd} [week|month]",
    "fin.edit_usage": ("Foydalanish: /editentry <id> summa 30k | kategoriya <nom> | izoh <matn>"),
    "fin.edited": "Yangilandi: {line}",
    "fin.not_found": "Yozuv topilmadi.",
    "fin.bad_amount": "Summa noto'g'ri. Masalan: 30k, 5 mln, 45 ming.",
    "fin.del_usage": "Foydalanish: /delentry <id>",
    "fin.del_ask": "Yozuv #{id} o'chirilsinmi?",
    "fin.deleted": "Yozuv o'chirildi.",
    "fin.cat_not_found": "Kategoriya topilmadi. Ro'yxat: /categories",
    "fin.cat_title": "Kategoriyalar:",
    "fin.cat_line": "#{id} {name} ({kind}){state}",
    "fin.cat_archived": " [arxiv]",
    "fin.cat_hint": (
        "/categories add <nom> [kirim] | rename <id> <nom> | archive <id> | restore <id>"
    ),
    "fin.cat_added": "Kategoriya qo'shildi: #{id} {name}.",
    "fin.cat_renamed": "Kategoriya nomi o'zgardi: #{id} {name}.",
    "fin.cat_archived_ok": "Kategoriya arxivlandi: {name}.",
    "fin.cat_restored": "Kategoriya tiklandi: {name}.",
    "fin.cat_exists": "Bunday kategoriya allaqachon bor.",
    "fin.cat_protected": "Bu kategoriyani arxivlab bo'lmaydi.",
    "fin.budget_usage": (
        "Foydalanish: /budget <kategoriya|umumiy> <summa> yoki /budget remove <kategoriya|umumiy>"
    ),
    "fin.budget_set": "Oylik limit: {line}",
    "fin.budget_removed": "Limit o'chirildi.",
    "fin.budget_none": "Limit yo'q. Qo'yish: /budget <kategoriya|umumiy> <summa>",
    "fin.budgets_title": "Oylik limitlar:",
    "fin.report_usage": "Foydalanish: /report week yoki /report month",
    "fin.report_empty": "Bu davrda yozuvlar yo'q.",
    "fin.export_empty": "Eksport qilish uchun yozuvlar yo'q.",
    "fin.export_caption": "Moliya yozuvlari (CSV).",
    "fin.invalid": "Qiymat noto'g'ri. Tekshirib, qayta yuboring.",
    # Matn yo'naltirish (moliya yoki eslatma)
    "route.ask": "Bu xarajatmi yoki eslatma?",
    "route.btn_finance": "Xarajat",
    "route.btn_reminder": "Eslatma",
    # Gmail
    "gmail.not_configured": (
        "Gmail sozlanmagan (GMAIL_ENABLED=false). Sozlash: docs/GMAIL_SETUP.md."
    ),
    "gmail.usage": (
        "Foydalanish: /gmail connect | code <manzil> | status | digest | sync | disconnect"
    ),
    "gmail.code_usage": "Foydalanish: /gmail code <brauzerdagi to'liq manzil>",
    "gmail.code_deleted": "Kod xabari chatdan o'chirildi.",
    "gmail.code_delete_failed": (
        "OGOHLANTIRISH: kod xabarini o'chira olmadim. Uni o'zingiz chatdan darhol o'chiring."
    ),
    "gmail.connected": "Gmail ulandi.",
    "gmail.oauth_failed": "Ulash muvaffaqiyatsiz ({code}). /gmail connect bilan qayta urining.",
    "gmail.digest_title": "Oxirgi 24 soat (Gmail):",
    "gmail.digest_important": "Muhim:",
    "gmail.digest_other": "Boshqa:",
    "gmail.digest_empty": "Yangi muhim xat yo'q.",
    "gmail.digest_hidden": "({count} ta bank/xavfsizlik xati ko'rsatilmadi)",
    "gmail.digest_reauth": "Gmail qayta ulanishi kerak: /gmail connect",
    "gmail.sync_none": "Sinxronlash mumkin emas: Gmail ulanmagan yoki qayta ulash kerak.",
    "gmail.sync_done": (
        "Sinxronlandi: yangi {new}, muhim {important}, "
        "bank/xavfsizlik (ko'rsatilmaydi) {sensitive}."
    ),
    "gmail.disconnect_ask": (
        "Gmail ulanishi uziladi: token o'chadi va Google'da bekor qilinadi. Davom etasizmi?"
    ),
    "gmail.disconnected": "Gmail uzildi.",
    "gmail.not_connected": "Gmail ulanmagan.",
    # Xatolar
    "error.generic": "Kutilmagan xatolik yuz berdi. Keyinroq qayta urinib ko'ring.",
    "error.validation": "Kiritilgan ma'lumot noto'g'ri. Tekshirib, qayta yuboring.",
    "error.external": "Tashqi xizmat hozir javob bermayapti. Birozdan keyin urinib ko'ring.",
    "error.database": "Ma'lumotlar bazasida muammo bor. Keyinroq urinib ko'ring.",
    "error.unknown_command": "Bu buyruqni tushunmadim. /help ni ko'ring.",
    "error.unsupported": "Hozircha faqat matnli buyruqlar qo'llab-quvvatlanadi.",
}

CATALOGS: Final[dict[str, dict[str, str]]] = {"uz": UZ}


def t(key: str, locale: str = DEFAULT_LOCALE, **params: object) -> str:
    """Matnni kalit bo'yicha oladi. Noma'lum kalit KeyError beradi (testlar ushlaydi)."""
    catalog = CATALOGS.get(locale, UZ)
    return catalog[key].format(**params)
