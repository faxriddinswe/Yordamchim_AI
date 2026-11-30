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
    # /start, /help
    "start.text": (
        "Salom! Men Yordamchim: shaxsiy yordamchi botingizman.\n"
        "Buyruqlar ro'yxati uchun /help ni bosing."
    ),
    "help.title": "Mavjud buyruqlar:",
    "help.line": "/{name}: {description}",
    "help.footer": "Boshqa imkoniyatlar (xarajat, eslatma, qayd) keyingi bosqichlarda qo'shiladi.",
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
