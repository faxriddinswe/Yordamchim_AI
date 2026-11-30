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
_HARD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "otp_phrase",
        re.compile(
            r"\b(otp|2fa|mfa|2[- ]?step|two[- ]?(factor|step)|multi[- ]?factor"
            r"|one[- ]?time (password|passcode|code|pin)"
            r"|(verification|security|confirmation|login|sign[- ]?in|access|activation"
            r"|authentication|auth|authorization|reset|recovery|pin) code"
            r"|verify your|your code|code is|passcode|do not share|never share"
            r"|одноразов\w*|подтвержден\w*|код (подтверждения|доступа|безопасности|входа)"
            r"|ваш код|смс[- ]?код\w*|двухфактор\w*|двухэтап\w*|никому не (сообщайте|говорите)"
            r"|bir[- ]?martalik|tasdiqlash( kod\w*)?|sms[- ]?kod\w*|kodingiz|kirish kodi"
            r"|xavfsizlik kodi|login kodi|hech kimga (bermang|aytmang)|ikki (bosqichli|faktorli))"
        ),
    ),
    (
        "password",
        re.compile(
            r"\b(password|passwd|parol\w*|парол\w*|пароль|пароля"
            r"|reset your|forgot your|recover your account|account recovery"
            r"|(unusual|suspicious|new) (sign[- ]?in|login|activity)|security alert"
            r"|сброс\w* парол\w*|восстановлен\w* (доступ|парол\w*))"
        ),
    ),
    (
        "card",
        re.compile(
            r"\b(card number|karta raqami|kartangiz|номер карты|cvv2?|cvc2?|pin[- ]?kod\w*"
            r"|пин[- ]?код|срок действия карты|expir\w* date)\b"
            r"|[*x•·]{2,}[ -]?\d{4}\b|\b\d{4}[ -]?[*x•·]{2,}"
        ),
    ),
)
# Kalit so'z + 3-8 raqamli kod (kod so'zi o'zi yagona signal bo'lmasligi uchun raqam shart)
_CODE_WORD = re.compile(r"\b(kod\w*|code\w*|код\w*|pin)\b")
_DIGIT_GROUP = re.compile(r"(?<!\d)\d(?:[ \- ]?\d){2,7}(?!\d)")

# --- YUMSHOQ qoidalar ---
_SOFT_KEYWORDS = re.compile(
    r"\b(humo|uzcard|visa|mastercard|master card|payme|paynet|click (uz|evolution|pay)|uzum bank"
    r"|apelsin|tranzaksiya\w*|transaction\w*|tolov\w*|payment\w*|invoice\w*|hisob[- ]?faktura"
    r"|balans\w*|balance|hisobingiz\w*|hisobidan|karta\w*|card\w*|bank\w*|kredit\w*|credit\w*"
    r"|debit\w*|debet\w*|qarz\w*|loan|перевод\w*|оплат\w*|платеж\w*|списани\w*|пополнени\w*"
    r"|баланс\w*|карт[аыуе]\w*|счет\w*|банк\w*|кредит\w*|займ\w*)\b"
)
_SOFT_LABELS = frozenset({"CATEGORY_PURCHASES"})  # # VERIFY: yangi Gmail "Purchases" kategoriyasi


class SensitiveFilter:
    def __init__(self, settings: GmailSettings) -> None:
        self._bank = split_list(settings.sensitive_senders)
        self._soft_exempt = split_list(settings.job_senders) + split_list(settings.allow_senders)

    def is_exempt(self, addr: str) -> bool:
        return matches_list(addr, self._soft_exempt)

    def check(self, meta: EmailMeta) -> SensitiveVerdict:
        name, addr = parse_sender(meta.sender)
        if not addr:
            return SensitiveVerdict(True, "sender_unparseable", hard=True)  # fail-closed
        scan_raw = f"{name}\n{meta.subject}\n{meta.snippet}"
        hard = self._hard(scan_raw)
        if hard is not None:
            return hard
        if self.is_exempt(addr):
            return CLEAN
        if matches_list(addr, self._bank):
            return SensitiveVerdict(True, "bank_sender")
        norm = normalize(scan_raw)
        if _SOFT_KEYWORDS.search(norm):
            return SensitiveVerdict(True, "bank_keyword")
        if meta.labels & _SOFT_LABELS:
            return SensitiveVerdict(True, "purchases_label")
        return CLEAN

    def check_text(self, text: str) -> SensitiveVerdict:
        """Erkin matn (tana parchasi) uchun QATTIQ qoidalar (on-demand o'qishda)."""
        return self._hard(text) or CLEAN

    @staticmethod
    def _hard(raw: str) -> SensitiveVerdict | None:
        norm = normalize(raw)
        for reason, rx in _HARD_PATTERNS:
            if rx.search(norm):
                return SensitiveVerdict(True, reason, hard=True)
        if _CODE_WORD.search(norm) and _DIGIT_GROUP.search(norm):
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
