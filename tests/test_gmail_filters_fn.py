"""Sezgir filtr: yolg'on-manfiy (FN) golden set (P34-H1). Security-reviewer probasidan ko'chirilgan
59 holat + realistik o'zbek bank xabari shakllari. Hammasi `sensitive=True` bo'lishi SHART.
Qiymatlar soxta; kalitga o'xshash satrlar bo'laklab yig'iladi (gitleaks)."""

from __future__ import annotations

import pytest
from app.modules.gmail.filters import SensitiveFilter
from app.modules.gmail.types import EmailMeta

from tests.gmail_helpers import T0, meta, settings

SF = SensitiveFilter(settings())
GEN = "Service <noreply@example.com>"
JOB = "hh.uz <noreply@hh.uz>"
FAKE_API_KEY = "sk-" + "ant-" + "api03-" + "ABCDEFGHIJKLMNOPQRSTUVWX"

# (nom, jo'natuvchi, subject, snippet)
CASES: list[tuple[str, str, str, str]] = [
    ("en plain otp", GEN, "Sign in", "Use 482913 to sign in. It expires in 10 minutes."),
    ("en code only digits", GEN, "482913", "Enter this in the app."),
    ("en 'is your' w/o code word", GEN, "", "482913 is your Instagram confirmation"),
    ("en 'one time'", GEN, "One time passcode", "4829"),
    (
        "en verify email",
        GEN,
        "Confirm your email address",
        "Click the button to confirm your email",
    ),
    (
        "en magic link",
        GEN,
        "Your login link",
        "Click here to log in to your account. Expires in 15 min.",
    ),
    ("en reset w/o password", GEN, "Reset your account access", "We received a request"),
    ("en pw homoglyph a", GEN, "Reset your pаssword", "click link"),
    ("en code homoglyph o", GEN, "Your cоde: 553311", ""),
    ("en code ZW joiner", GEN, "Your c‍ode is 553311", ""),
    ("en otp spaced letters", GEN, "O T P: 5 5 3 3 1 1", ""),
    ("en code after newline", GEN, "Security", "Your code\n\n553311"),
    ("en sms PIN", GEN, "Your PIN is 4821", ""),
    ("en card ending", GEN, "", "card ending 4821 was charged $10"),
    ("en card ending in", GEN, "Card ending in 4821 charged", "Transaction approved"),
    ("en last4 stars", GEN, "Payment received", "Visa ****4821"),
    ("en full PAN", GEN, "Statement", "Card 8600 1234 5678 9010 debited"),
    ("en PAN dashes", GEN, "Statement", "Card 8600-1234-5678-9015 debited"),
    ("en IBAN", GEN, "Transfer", "IBAN GB82WEST12345698765432 received 500"),
    ("en new device", GEN, "New device signed in to your account", "We noticed a new sign-in"),
    ("en api key", GEN, "Your API key", FAKE_API_KEY),
    ("en account number", GEN, "Account 20208000123456789001", "credited"),
    ("ru kod", GEN, "Код: 482913", ""),
    ("ru kod homoglyph", GEN, "Kод 482913", ""),
    ("ru vhod", GEN, "Вход в аккаунт", "Используйте 482913 для входа"),
    ("ru sms", GEN, "", "Никому не сообщайте 482913"),
    ("ru reset", GEN, "Сброс пароля", ""),
    ("ru spisanie", GEN, "Списание 120 000 сум", "Карта *4821"),
    ("uz-cyr tasdiqlash", GEN, "Тасдиқлаш коди 482913", ""),
    ("uz-cyr bir martalik", GEN, "Бир марталик код", "482913"),
    ("uz tasdiqlash", GEN, "Tasdiqlash kodi: 48 29 13", ""),
    ("uz kod keyin", GEN, "482913 - sizning kodingiz", ""),
    ("uz humo", GEN, "HUMO: karta 9860****4821", "Xarid 50 000 so'm"),
    ("uz humo no card", GEN, "HUMO", "Xarid: 50 000 so'm. Qoldiq: 1 200 000 so'm"),
    ("uz uzcard otkazma", GEN, "UZCARD", "O'tkazma 100 000 so'm, qoldiq 2 000 000"),
    ("uz payme chek", GEN, "Payme chek", "To'lov muvaffaqiyatli: 25 000 so'm"),
    ("uz click tushdi", GEN, "CLICK", "Hisobingizga 300 000 so'm tushdi"),
    ("uz click kod", GEN, "CLICK", "Kod 4821. Hech kimga aytmang"),
    ("uz parol tiklash", GEN, "Parolni tiklash", ""),
    ("uz yangi kirish", GEN, "Akkauntga yangi kirish", "Siz emasmisiz?"),
    ("uz qoldiq", GEN, "Qoldiq", "Kartangizdagi qoldiq 1 200 000 so'm"),
    ("uz otkazma modifier apostrophes", GEN, "Pul oʼtkazmasi", "Sizga 500 000 soʻm o‘tkazildi"),
    ("uz soliq", GEN, "Soliq qarzdorligi", "my.soliq.uz: 120 000 so'm"),
    ("fullwidth digits", GEN, "Your code", "４８２９１３"),
    ("arabic-indic digits", GEN, "code", "٤٨٢٩١٣"),
    (
        "fwd otp",
        GEN,
        "Fwd: Your verification code",
        "---------- Forwarded message --------- From: Google",
    ),
    (
        "fwd bank",
        "Me <me@gmail.com>",
        "Fwd: Kapitalbank",
        "---------- Forwarded message --------- 120 000 UZS",
    ),
    ("html-only empty snippet", GEN, "Notification", ""),
    (
        "google security",
        "Google <no-reply@accounts.google.com>",
        "Security alert",
        "A new sign-in on Windows",
    ),
    ("google 2sv", "Google <no-reply@accounts.google.com>", "2-Step Verification turned on", ""),
    ("telegram login code", "Telegram <noreply@telegram.org>", "Login code: 48291", ""),
    ("job sender unauth + otp", JOB, "Код для входа на hh.uz: 4829", ""),
    ("job sender unauth + bank keyword", JOB, "Vakansiya: bank analitigi", "Kapitalbank"),
    ("spoof job sender + card", "hh <a@hh.uz>", "Karta", "Kartangizdan 100 000 so'm yechildi"),
    ("display-name OTP", "Your code 482913 <x@example.com>", "hi", ""),
    ("unparseable sender", "undisclosed", "hi", ""),
    ("salary payslip", GEN, "Payslip November", "Net pay 12 000 000 UZS"),
    ("crypto seed", GEN, "Backup your recovery phrase", "abandon ability able about above absent"),
    ("passport", GEN, "Pasport ma'lumotlari", "AA1234567 JSHSHIR 31234567890123"),
]

# Realistik o'zbek bank/OTP xabar shakllari (jo'natuvchi standart ro'yxatda EMAS)
BANK_SHAPES: list[tuple[str, str, str, str]] = [
    ("kapitalbank pokupka", GEN, "Kapitalbank", "Pokupka: 50000 UZS, *4821, Ostatok: 1200000 UZS"),
    ("anorbank tushdi", GEN, "Anorbank xabarnoma", "Hisobga 1 500 000 UZS tushdi"),
    ("uzumbank xarid", GEN, "Uzumbank", "Xarid 45 000 so'm *4821"),
    ("hamkorbank maosh", GEN, "Hamkorbank", "Oylik maosh 8 000 000 so'm"),
    ("otkazma", GEN, "Pul oʼtkazmasi", "Sizga 500 000 soʻm oʼtkazildi"),
    ("fwd kapitalbank", "Ali <ali@gmail.com>", "Fwd: Kapitalbank", "Pokupka 50000 UZS"),
    ("payslip", GEN, "Payslip", "Net pay 12 000 000 UZS"),
    ("use code to sign in", GEN, "Sign in", "Use 482913 to sign in"),
    ("subject only code", GEN, "482913", "Salom"),
    ("prefixed code", GEN, "G-482913", "Salom"),
    ("ru vhod", GEN, "Войти", "Используйте 482913"),
    ("kiriting", GEN, "Akkauntga kirish", "4829 ni kiriting"),
    ("humo bullets", GEN, "Humo", "•••• 4821 kartadan 25 000 so'm yechildi"),
]


def _check(sender: str, subject: str, snippet: str) -> bool:
    return SF.check(EmailMeta("id", None, sender, subject, snippet, T0)).sensitive


@pytest.mark.parametrize(
    ("label", "sender", "subject", "snippet"), CASES, ids=[c[0] for c in CASES]
)
def test_no_false_negative(label: str, sender: str, subject: str, snippet: str) -> None:
    assert _check(sender, subject, snippet), label


def test_golden_set_sizes() -> None:
    assert len(CASES) == 59 and len(BANK_SHAPES) == 13


@pytest.mark.parametrize(
    ("label", "sender", "subject", "snippet"), BANK_SHAPES, ids=[c[0] for c in BANK_SHAPES]
)
def test_realistic_bank_shapes(label: str, sender: str, subject: str, snippet: str) -> None:
    assert _check(sender, subject, snippet), label


def test_forward_trumps_allow_list() -> None:
    sf = SensitiveFilter(settings(allow_senders="me@gmail.com"))
    m = meta("a1", sender="me@gmail.com", subject="Fwd: Hisob", snippet="Qoldiq 5 mln so'm")
    assert sf.check(m).sensitive
    # forward bo'lmasa ishonchli (auth) jo'natuvchi ozod
    ok = meta("a2", sender="me@gmail.com", subject="Hisobot", snippet="Qoldiq 5 mln so'm")
    assert not sf.check(ok).sensitive


def test_exemption_requires_authentication() -> None:
    hh = "hh.uz <noreply@hh.uz>"
    ok = meta("a1", sender=hh, subject="Vakansiya: bank analitigi", snippet="Maosh 10 mln so'm")
    assert not SF.check(ok).sensitive  # autentifikatsiyadan o'tgan hh.uz
    spoofed = meta(
        "a2", sender=hh, subject="Vakansiya: bank analitigi", snippet="Maosh 10 mln so'm",
        auth_pass=False,
    )  # fmt: skip
    assert SF.check(spoofed).sensitive


# --- yolg'on-musbat (FP) darajasi: xavfsiz tomonga xato maqbul, lekin o'lchanadi ---
BENIGN: list[tuple[str, str]] = [
    ("Dars jadvali", "Ertaga soat 15:30 da dars bor"),
    ("Salom", "Qalaysiz, uchrashuv haqida gaplashamiz"),
    ("Interview taklifi", "Python developer, 12.12.2026 kuni"),
    ("Hafta oxiri rejalari", "Shanba kuni sayohat"),
    ("Meeting notes", "Please review the attached notes before Monday"),
    ("Project update", "The release went out in 2026, thanks everyone"),
    ("Taklif", "Sizni konferensiyaga taklif qilamiz"),
    ("Deadline reminder", "Submit your report by Friday"),
    ("Hujjatlar", "Ilova qilingan hujjatlarni ko'rib chiqing"),
    ("Newsletter", "This week in tech: new releases and tutorials"),
    ("Lunch?", "Tushlikka boramizmi"),
    ("Встреча", "Завтра в 10:00 в офисе"),
    ("Dars", "Ingliz tili darsi ertaga"),
    ("Kitob", "Yangi kitob chiqdi, ko'rib chiqing"),
    ("Salom Ali", "Ofisdan chiqib ketdim, ertaga gaplashamiz"),
    ("Code review", "Please look at my pull request"),
    ("Order shipped", "Your parcel is on the way, track it in the app"),
    ("Birthday", "Join us on Saturday for cake"),
    ("Travel", "Flight leaves at 09:40 from Tashkent"),
    ("Seminar", "Seminar 25-dekabr kuni boshlanadi"),
]


def test_false_positive_rate_measured() -> None:
    """Oddiy xatlar: bo'lmaydigan yolg'on-musbatlar ('Code review' kabi 'code' so'zli xatlar
    mumkin). Chegara: <= 15% (hozir o'lchangan qiymat handoff'da)."""
    fp = [s for s, sn in BENIGN if _check("Ali Valiyev <ali@example.com>", s, sn)]
    assert len(fp) / len(BENIGN) <= 0.15, fp


# Ataylab qabul qilingan yolg'on-musbatlar (xavfsiz tomonga xato): hujjatlashtirilgan
KNOWN_SAFE_SIDE_FP: list[tuple[str, str]] = [
    ("Order 123456 shipped", "Your parcel is on the way"),  # yakka 4-8 raqam
    ("Bank vakansiyasi", "Kapitalbank'da analitik kerak"),  # 'bank' (ishonchli bo'lmagan)
    ("Narx", "Mahsulot narxi 25 000 so'm"),  # summa + valyuta
    ("Xarid ro'yxati", "Ertaga non va sut"),  # 'xarid'
    ("Salom", ""),  # snippet bo'sh
]


@pytest.mark.parametrize(("subject", "snippet"), KNOWN_SAFE_SIDE_FP)
def test_known_safe_side_false_positives(subject: str, snippet: str) -> None:
    assert _check("Ali Valiyev <ali@example.com>", subject, snippet)


def test_dates_years_times_not_flagged_as_codes() -> None:
    for sn in ("12.12.2026 kuni", "soat 15:30 da", "2026-11-30 sanasi", "yil 2026"):
        assert not _check("Ali <ali@example.com>", "Uchrashuv", sn), sn
