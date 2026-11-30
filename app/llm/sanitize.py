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
import unicodedata
from typing import Any

MASK = "[REDACTED]"
_MAX_CODE_DIGITS = 8

_SEP = r"[ \-\u00a0]"
_PAN_RE = re.compile(rf"(?<![\d])\d(?:{_SEP}?\d){{12,18}}(?![\d])")
_KW = (
    r"(?:kod|code|код|otp|pin|пин|cvv2?|cvc2?|passcode"
    r"|one[- ]?time[ \-]+(?:password|passcode|code|pin)"
    r"|bir[ \-]?martalik[ \-]+(?:parol|kod)"
    r"|одноразов\w*[ \-]+(?:пароль|код)"
    r"|(?:parol|password|пароль))"
)
# kod: raqam guruhlari bo'shliq/tire/nbsp bilan ajratilgan ("77 88 99", "1234-5678")
_CODE = rf"(?<!\*\*\*\* )\d+(?:{_SEP}+\d+)*"
# kalit so'z (+ qo'shimcha: kodi, code, коде) + <=25 raqamsiz belgi (yangi qator ham) + kod
_OTP_FWD_RE = re.compile(rf"(?i)(\b{_KW}\w*[^\d]{{0,25}}?)({_CODE})")
# "123456 - tasdiqlash kodi", "123456 is your verification code", "123 456\nkod"
_BACK_KW = (
    r"(?:kod|code|код|otp|pin|пин|tasdiqlash|verification|confirmation"
    r"|подтвержден|одноразов|one[- ]?time|bir[ \-]?martalik|sms[- ]?kod|parol|password)"
)
_OTP_BACK_RE = re.compile(rf"(?i)(?<!\d)({_CODE})(?=[^\d.!?]{{0,30}}{_BACK_KW})")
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


def _ascii_digits(text: str) -> str:
    """To'liq kenglikdagi va boshqa Unicode raqamlarni ASCII'ga (maskalash o'tib ketmasin)."""
    if text.isascii():
        return text
    return re.sub(r"\d", lambda m: str(unicodedata.digit(m.group())), text)


def _mask_code_run(token: str, min_digits: int) -> str:
    """Raqam guruhlaridan 8 raqamgacha prefiksni maskalaydi (kamida `min_digits` bo'lsa)."""
    parts = re.split(rf"({_SEP}+)", token)
    total = 0
    used = 0
    for i in range(0, len(parts), 2):
        if total + len(parts[i]) > _MAX_CODE_DIGITS:
            break
        total += len(parts[i])
        used = i + 1
    if total < min_digits:
        return token
    return MASK + "".join(parts[used:])


def mask_pan(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        digits = re.sub(_SEP, "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            return f"**** {digits[-4:]}"
        return m.group(0)

    return _PAN_RE.sub(repl, text)


def mask_text(text: str) -> str:
    text = mask_pan(_ascii_digits(text))
    text = _OTP_FWD_RE.sub(lambda m: m.group(1) + _mask_code_run(m.group(2), 3), text)
    text = _OTP_BACK_RE.sub(lambda m: _mask_code_run(m.group(1), 4), text)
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
