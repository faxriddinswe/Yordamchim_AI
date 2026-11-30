"""Standart kategoriyalar (ARCHITECTURE S5) va qoidaviy parser uchun kalit so'zlar xaritasi.

Kalit so'zlar: kichik harf, bitta so'z. Uzunligi <= 3 bo'lsa aniq moslik, aks holda prefiks
("taksi" -> "taksida"). Egasi kategoriya nomini o'zgartirsa ham `code` bo'yicha xarita ishlaydi.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DefaultCategory:
    code: str
    name: str
    kind: str  # income | expense
    keywords: tuple[str, ...]


def _kw(words: str) -> tuple[str, ...]:
    return tuple(words.split())


OTHER_EXPENSE = "other"
OTHER_INCOME = "other_income"

DEFAULT_CATEGORIES: tuple[DefaultCategory, ...] = (
    DefaultCategory(
        "food",
        "Oziq-ovqat",
        "expense",
        _kw(
            "non ovqat obed tushlik nonushta kechki restoran kafe cafe choy kofe coffee bozor "
            "bozorlik market supermarket korzinka lavash shashlik pizza burger osh somsa go'sht "
            "gosht meva sabzavot ichimlik pepsi cola fastfood продукты еда обед ужин завтрак кофе "
            "ресторан кафе магазин супермаркет food lunch dinner breakfast groceries grocery "
            "snack restaurant"
        ),
    ),
    DefaultCategory(
        "transport",
        "Transport/Taksi",
        "expense",
        _kw(
            "taksi taxi yandex bolt indrive metro avtobus benzin yoqilg'i metan propan mashina "
            "parkovka такси метро автобус бензин заправка парковка транспорт bus fuel uber "
            "transport yo'l marshrutka"
        ),
    ),
    DefaultCategory(
        "home",
        "Uy/Kommunal",
        "expense",
        _kw(
            "kommunal svet elektr elektrichestvo gaz ijara arenda kvartira uy remont kvartplata "
            "коммуналка аренда квартира свет газ электричество ремонт rent utilities electricity "
            "tok"
        ),
    ),
    DefaultCategory(
        "comms",
        "Aloqa/Internet",
        "expense",
        _kw(
            "internet wifi telefon beeline ucell uzmobile mobiuz humans aloqa tarif sms связь "
            "интернет телефон мтс mobile phone"
        ),
    ),
    DefaultCategory(
        "health",
        "Sog'liq",
        "expense",
        _kw(
            "dori apteka shifokor doktor klinika kasalxona tish analiz vrach лекарство аптека "
            "врач больница стоматолог pharmacy doctor medicine hospital dentist sog'liq"
        ),
    ),
    DefaultCategory(
        "clothes",
        "Kiyim",
        "expense",
        _kw(
            "kiyim ko'ylak krossovka kurtka shim poyabzal одежда обувь куртка джинсы кроссовки "
            "clothes shoes jacket sneakers"
        ),
    ),
    DefaultCategory(
        "fun",
        "Ko'ngilochar",
        "expense",
        _kw(
            "kino konsert o'yin game netflix spotify youtube bar klub karaoke кино игра кальян "
            "подписка cinema movie subscription bilyard ko'ngilochar концерт"
        ),
    ),
    DefaultCategory(
        "edu",
        "Ta'lim",
        "expense",
        _kw(
            "kurs kitob maktab universitet kontrakt repetitor dars darslik курс учеба книга "
            "обучение tuition course book school"
        ),
    ),
    DefaultCategory(
        "gift",
        "Sovg'a",
        "expense",
        _kw("sovg'a sovga hadya to'y подарок свадьба gift present birthday"),
    ),
    DefaultCategory(
        "other",
        "Boshqa",
        "expense",
        _kw(""),
    ),
    DefaultCategory(
        "salary",
        "Maosh",
        "income",
        _kw(
            "maosh oylik avans stipendiya premiya зарплата зп аванс стипендия премия salary "
            "paycheck wage bonus"
        ),
    ),
    DefaultCategory(
        "freelance",
        "Freelance",
        "income",
        _kw("freelance frilans fiverr upwork фриланс buyurtma заказ"),
    ),
    DefaultCategory(
        "other_income",
        "Boshqa kirim",
        "income",
        _kw(
            "kirim tushum daromad tushdi доход поступление получил income received refund "
            "qaytardi возврат"
        ),
    ),
)

BY_CODE: dict[str, DefaultCategory] = {c.code: c for c in DEFAULT_CATEGORIES}
