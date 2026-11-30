"""LLM qatlamidagi MAJBURIY sezgir ma'lumot maskalash (SECURITY.md 7, security M-4).

`LLMService.run` provayderga (va kesh kalitiga) yuborishdan OLDIN payload'ning barcha satr
maydonlariga `mask_text` ni qo'llaydi: chaqiruvchi unutsa ham ishlaydi. Bu oxirgi to'siq;
bank/OTP xatlari LLM'ga umuman yuborilmasligi kerak (chaqiruvchi filtri); bu qoldiq xavf uchun.

Maskalanadi:
- bank kartasi raqami (13-19 raqam, bo'shliq/tire bilan ham, Luhn o'tsa) -> `**** 1234`;
- OTP/kod: kalit so'z (kod, code, код, otp, pin, cvv, ...) yonidagi 3-8 raqamli kod; tasdiqlash
  kodi iborasidan oldin kelgan kod;
- ochiq parol/sir: `parol: xxx`, `password=xxx`, `token: xxx`;
- ma'lum API kalit/bot token ko'rinishlari.
"""

from __future__ import annotations

import re
from typing import Any

MASK = "[REDACTED]"

_PAN_RE = re.compile(r"(?<![\d])\d(?:[ \-]?\d){12,18}(?![\d])")
_KW = r"(?:kod|code|код|otp|pin|пин|cvv2?|cvc2?)"
# kalit so'z (+ qo'shimcha qo'shimcha: kodi, code, коде) + <=25 raqamsiz belgi + 3-8 raqamli kod
_OTP_FWD_RE = re.compile(rf"(?i)(\b{_KW}\w*[^\d\n]{{0,25}}?)\b\d{{3,8}}\b")
# "123456 - tasdiqlash kodi", "123456 is your verification code"
_OTP_BACK_RE = re.compile(
    r"(?i)\b\d{4,8}\b(?=[^\d\n]{0,25}"
    r"(?:tasdiqlash|verification|confirmation|подтвержден|одноразов|sms[- ]?kod|otp))"
)
_PASSWORD_RE = re.compile(
    r"(?i)(\b(?:parol|пароль|пароля|password|passwd|pwd|passcode|secret|token|токен)\w*\s*[:=]\s*)\S+"
)
_KEY_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"(?<![A-Za-z0-9])(?:bot)?\d{5,}:[A-Za-z0-9_-]{30,}"),
)


def luhn_valid(digits: str) -> bool:
    if not digits.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def mask_pan(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        digits = re.sub(r"[ \-]", "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            return f"**** {digits[-4:]}"
        return m.group(0)

    return _PAN_RE.sub(repl, text)


def mask_text(text: str) -> str:
    text = mask_pan(text)
    text = _OTP_FWD_RE.sub(lambda m: m.group(1) + MASK, text)
    text = _OTP_BACK_RE.sub(MASK, text)
    text = _PASSWORD_RE.sub(lambda m: m.group(1) + MASK, text)
    for rx in _KEY_PATTERNS:
        text = rx.sub(MASK, text)
    return text


def mask_value(value: Any) -> Any:
    """JSON-ga o'xshash tuzilmadagi (dict/list/str) barcha satrlarni maskalaydi."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, list):
        return [mask_value(v) for v in value]
    if isinstance(value, dict):
        return {k: mask_value(v) for k, v in value.items()}
    return value
