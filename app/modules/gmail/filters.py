"""LOKAL filtrlar (LLM'dan OLDIN). Fail-closed.

1) `SensitiveFilter`: bank/to'lov/OTP/parol-tiklash/2FA/karta xatlari. Natija `sensitive=True`
   bo'lsa xat TANASI, SARLAVHASI va jo'natuvchisi LLM'ga HECH QACHON ketmaydi va DBga ham
   yozilmaydi (faqat `sensitive` belgisi + qoida kodi; mazmunsiz).
   - QATTIQ qoidalar (OTP/kod/parol/2FA/karta/maskalash o'zgargan) hech qanday allow-list bilan
     o'chirilmaydi.
   - YUMSHOQ qoidalar (bank/to'lov jo'natuvchi domeni va kalit so'zlari) faqat `allow`/`job`
     jo'natuvchilari uchun o'tkazib yuboriladi.
   Tillar: uz (lotin), ru, en. Matn avval normalizatsiya qilinadi (NFKC: to'liq kenglik raqamlar,
   ko'rinmas belgilar, apostrof variantlari).
2) `PreFilter`: promo/spam/newsletter (Gmail CATEGORY_*, List-Unsubscribe/List-Id/Precedence,
   deny-list) -> LLM'siz 'ignore'.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.llm.sanitize import mask_text
from app.modules.gmail.config import GmailSettings, split_list
from app.modules.gmail.text import matches_list, normalize, parse_sender
from app.modules.gmail.types import EmailMeta


@dataclass(frozen=True, slots=True)
class SensitiveVerdict:
    sensitive: bool
    reason: str | None = (
        None  # barqaror kod (mazmunsiz): otp_phrase, password, card, bank_sender...
    )
    hard: bool = False


CLEAN = SensitiveVerdict(False)

# --- QATTIQ qoidalar (normalizatsiya qilingan matnda: kichik harf, apostrofsiz) ---
# 4-8 raqamli kod (bo'shliq/tire bilan bo'lingan guruhlar ham)
_DG = r"\d(?:[ -]?\d){3,7}"
_AUTH_WORDS = (
    r"sign[- ]?in|log[- ]?in|login|verify|verification|confirm\w*|вход\w*|войти|войдите"
    r"|kirish\w*|kiriting|tasdiqla\w*|используйте|введите|подтверд\w*|enter|use|authenticat\w*"
)
_HARD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "otp_phrase",
        re.compile(
            r"\b(otp|2fa|mfa|2[- ]?step|two[- ]?(factor|step)|multi[- ]?factor"
            r"|one[- ]?time (password|passcode|code|pin)"
            r"|(verification|security|confirmation|login|sign[- ]?in|access|activation"
            r"|authentication|auth|authorization|reset|recovery|pin) code"
            r"|verify your|confirm your|your code|code is|passcode|do not share|never share"
            r"|(log|sign)[- ]?in (to|link)|login link|magic link|new device|new sign[- ]?in"
            r"|одноразов\w*|подтвержден\w*|код (подтверждения|доступа|безопасности|входа)"
            r"|ваш код|смс[- ]?код\w*|двухфактор\w*|двухэтап\w*|никому не (сообщайте|говорите)"
            r"|новое устройство|вход в (аккаунт|систему|учетную)"
            r"|bir[- ]?martalik|tasdiqlash( kod\w*)?|sms[- ]?kod\w*|kodingiz|kirish kodi"
            r"|xavfsizlik kodi|login kodi|hech kimga (bermang|aytmang)|ikki (bosqichli|faktorli)"
            r"|yangi (kirish|qurilma)|akkaunt\w* (yangi )?kirish"
            r"|тасдиқлаш\w*|тасдиклаш\w*|бир марталик)"
        ),
    ),
    (
        "otp_digits",
        re.compile(
            rf"\b(?:{_AUTH_WORDS})\b[^\d]{{0,40}}(?<!\d){_DG}(?!\d)"
            rf"|(?<!\d){_DG}(?!\d)[^\d]{{0,40}}\b(?:{_AUTH_WORDS})\b"
        ),
    ),
    (
        "password",
        re.compile(
            r"\b(password|passwd|parol\w*|парол\w*|пароль|пароля"
            r"|reset your|forgot your|recover your account|account recovery"
            r"|(unusual|suspicious|new) (sign[- ]?in|login|activity)|security alert"
            r"|сброс\w* парол\w*|восстановлен\w* (доступ|парол\w*)"
            r"|recovery phrase|seed phrase|mnemonic|private key|secret key|api[- ]?key"
            r"|iban|passport|pasport\w*|паспорт\w*|jshshir|pinfl|пинфл"
            r"|account number|hisob raqam\w*|номер сч[её]та)"
        ),
    ),
    (
        "card",
        re.compile(
            r"\b(card number|karta raqami|kartangiz|номер карты|cvv2?|cvc2?|pin[- ]?kod\w*"
            r"|пин[- ]?код|срок действия карты|expir\w* date)\b"
            r"|[*•·]\s?\d{4}\b|(?<![a-z0-9])x\s?\d{4}\b|\b\d{4}[ -]?[*x•·]{2,}"
            r"|(?:\.{2,}|…)\s?\d{4}\b"
            r"|\b(ending|ends|last (4|four)|оканч\w*|tugaydigan|заканчива\w*)\s+"
            r"(in |with |on )?\d{4}\b"
            r"|(?<!\d)\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{4}(?!\d)|(?<!\d)\d{16,25}(?!\d)"
        ),
    ),
)
# Kalit so'z + 3-8 raqamli kod (kod so'zi o'zi yagona signal bo'lmasligi uchun raqam shart)
_CODE_WORD = re.compile(r"\b(kod\w*|code\w*|код\w*|pin)\b")
_DIGIT_GROUP = re.compile(r"(?<!\d)\d(?:[ \- ]?\d){2,7}(?!\d)")
# subject faqat kod: "482913", "G-482913", "#4829"
_SUBJECT_CODE = re.compile(r"^\W*[a-z]{0,3}-?\d{4,8}\W*$")
_FWD = re.compile(r"^\W*(fwd?|fw|tf|пересл\w*|переслано)\s*:")

# --- PUL (summa + valyuta): ishonchli jo'natuvchidan tashqari hamma uchun ---
_CUR = r"(?:uzs|som|sum|сўм|сум\w*|usd|rub|руб\w*|eur|euro|[$€£]|dollar\w*|доллар\w*)"
_MONEY = re.compile(
    rf"(?<![\w.])\d[\d .,]*\s?(?:mln|mlrd|ming|млн|млрд|тыс\w*)?\s?{_CUR}(?![a-zа-яё])"
    r"|(?:uzs|usd|eur|rub|[$€£])\s?\d"
)
# --- 'ro'yxatda yo'q' jo'natuvchi: yakka 4-8 raqamli kod (sana/yil/vaqt/telefon emas) ---
_LONE_CODE = re.compile(r"(?<![\d.,:/@#+-])(?<!\d-)(\d{4,8})(?![\d]|[.,:/]\d|-\d)")
_YEAR = re.compile(r"^(?:199\d|20\d\d)$")

# --- YUMSHOQ qoidalar ---
_SOFT_KEYWORDS = re.compile(
    r"\b(humo|uzcard|visa|mastercard|master card|payme|paynet|click (uz|evolution|pay)|uzum"
    r"|apelsin|tranzaksiya\w*|transaction\w*|tolov\w*|payment\w*|invoice\w*|hisob[- ]?faktura"
    r"|balans\w*|balance|hisobingiz\w*|hisobidan|hisobga|karta\w*|card\w*|kredit\w*|credit\w*"
    r"|debit\w*|debet\w*|qarz\w*|loan|перевод\w*|оплат\w*|платеж\w*|списан\w*|пополнени\w*"
    r"|баланс\w*|карт[аыуе]\w*|счет\w*|кредит\w*|займ\w*"
    r"|ostatok|остат\w*|qoldiq\w*|pokupka|покупк\w*|xarid\w*|tushdi|tushgan|tushum\w*"
    r"|yechildi|yechib\w*|otkazma\w*|otkazil\w*|perevod\w*|zachisl\w*|зачислен\w*|spisan\w*"
    r"|maosh\w*|oylik|зарплат\w*|zarplat\w*|payslip|salary|statement|выписк\w*|net pay"
    r"|uzs|usd)\b"
    # qo'shma nomlar: bank/банк so'z ichida ham (kapitalbank, anorbank, uzumbank, ...)
    r"|bank|банк|ipak ?yuli|ipak ?yoli|asaka|orient ?finans|oneclick"
    r"|\b(?:aab|kdb|sqb|nbu|tbc|ofb)\b"
)
_SOFT_LABELS = frozenset({"CATEGORY_PURCHASES"})  # # VERIFY: yangi Gmail "Purchases" kategoriyasi

# Gomoglif skeleti (kirill <-> lotin o'xshash harflar)
_CYR2LAT = str.maketrans(
    {
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y",
        "к": "k", "і": "i", "ѕ": "s", "ј": "j", "м": "m", "т": "t", "н": "h",
    }
)  # fmt: skip
_LAT2CYR = str.maketrans({v: k for k, v in _CYR2LAT.items()})
_SPACED_LETTERS = re.compile(r"(?<![a-zа-я])(?:[a-zа-я] ){2,}[a-zа-я](?![a-zа-я])")


def _variants(norm: str) -> tuple[str, ...]:
    """normalizatsiya + gomoglif skeletlari + 'o t p' kabi oraliqli harflar."""
    despaced = _SPACED_LETTERS.sub(lambda m: m.group(0).replace(" ", ""), norm)
    out = [norm]
    for v in (norm.translate(_CYR2LAT), norm.translate(_LAT2CYR), despaced):
        if v not in out:
            out.append(v)
    return tuple(out)


class SensitiveFilter:
    def __init__(self, settings: GmailSettings) -> None:
        self._bank = split_list(settings.effective_sensitive_senders)
        self._soft_exempt = split_list(settings.job_senders) + split_list(settings.allow_senders)

    def is_exempt(self, addr: str) -> bool:
        return matches_list(addr, self._soft_exempt)

    def check(self, meta: EmailMeta) -> SensitiveVerdict:
        name, addr = parse_sender(meta.sender)
        if not addr:
            return SensitiveVerdict(True, "sender_unparseable", hard=True)  # fail-closed
        scan_raw = f"{name}\n{meta.subject}\n{meta.snippet}"
        hard = self._hard(scan_raw, meta.subject)
        if hard is not None:
            return hard
        fwd = bool(_FWD.match(normalize(meta.subject)))
        # Ishonchli = ro'yxatda VA autentifikatsiyadan o'tgan (manzilni soxtalashtirib bo'ladi)
        # VA forward emas. Ishonchli jo'natuvchi yumshoq/pul/'yakka kod' qoidalaridan ozod.
        if self.is_exempt(addr) and meta.auth_pass and not fwd:
            return CLEAN
        pre = "fwd_" if fwd else ""
        if matches_list(addr, self._bank):
            return SensitiveVerdict(True, f"{pre}bank_sender")
        for norm in _variants(normalize(scan_raw)):
            if _SOFT_KEYWORDS.search(norm):
                return SensitiveVerdict(True, f"{pre}bank_keyword")
            if _MONEY.search(norm):
                return SensitiveVerdict(True, f"{pre}money_amount")
        # 2-qatlam (fail-closed): ishonchli emas jo'natuvchi + yakka kod
        body = normalize(f"{meta.subject}\n{meta.snippet}")
        for m in _LONE_CODE.finditer(body):
            if not _YEAR.match(m.group(1)):
                return SensitiveVerdict(True, f"{pre}unlisted_code")
        if meta.labels & _SOFT_LABELS:
            return SensitiveVerdict(True, "purchases_label")
        if not meta.snippet.strip():
            # snippet bo'sh (faqat HTML/rasm): mazmunni ko'rib bo'lmaydi -> fail-closed
            return SensitiveVerdict(True, f"{pre}empty_snippet")
        return CLEAN

    def check_text(self, text: str) -> SensitiveVerdict:
        """Erkin matn (tana parchasi) uchun QATTIQ qoidalar (on-demand o'qishda)."""
        return self._hard(text) or CLEAN

    @staticmethod
    def _hard(raw: str, subject: str | None = None) -> SensitiveVerdict | None:
        norm = normalize(raw)
        if subject is not None and _SUBJECT_CODE.match(normalize(subject)):
            return SensitiveVerdict(True, "subject_code", hard=True)
        for variant in _variants(norm):
            for reason, rx in _HARD_PATTERNS:
                if rx.search(variant):
                    return SensitiveVerdict(True, reason, hard=True)
            if _CODE_WORD.search(variant) and _DIGIT_GROUP.search(variant):
                return SensitiveVerdict(True, "code_with_digits", hard=True)
        # Oxirgi to'siq: LLM sanitizer biror narsani (karta/OTP/parol/kalit) maskalasa -> sezgir.
        # Ham xom, ham normalizatsiya qilingan matn tekshiriladi (to'liq kenglik raqamlar).
        if mask_text(raw) != raw or mask_text(norm) != norm:
            return SensitiveVerdict(True, "masked_pattern", hard=True)
        return None


class PreFilter:
    """Qoidaviy pre-filtr: 'ignore' sababi (kod) yoki None. Sezgir tekshiruvdan KEYIN ishlaydi."""

    def __init__(self, settings: GmailSettings) -> None:
        self._deny = split_list(settings.deny_senders)
        self._bypass = (
            split_list(settings.job_senders)
            + split_list(settings.allow_senders)
            + split_list(settings.important_senders)
        )

    def check(self, meta: EmailMeta) -> str | None:
        _, addr = parse_sender(meta.sender)
        if matches_list(addr, self._deny):
            return "sender_deny"
        if matches_list(addr, self._bypass):
            return None
        if "CATEGORY_PROMOTIONS" in meta.labels:
            return "promotions"
        if "CATEGORY_SOCIAL" in meta.labels:
            return "social"
        if "CATEGORY_FORUMS" in meta.labels:
            return "forums"
        if meta.list_unsubscribe or meta.list_id or meta.bulk:
            return "bulk_list"
        return None
