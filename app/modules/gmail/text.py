"""Matn yordamchilari: normalizatsiya, URL/kod tozalash, manzil ajratish."""

from __future__ import annotations

import re
import unicodedata
from email.utils import parseaddr

from app.llm.sanitize import mask_text

_INVISIBLE = dict.fromkeys(
    [*range(0x200B, 0x2010), 0x2060, 0xFEFF, 0x00AD, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E], None
)
_APOS = dict.fromkeys(map(ord, "'`ʻʼ‘’′´ʹ"), None)
_URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
# Yalang'och domen (evil.com/login, xn--abc.com), t.me/..., @username: Telegram ularni avtomatik
# havolaga aylantiradi (P34-M2). TLD: kamida 2 harf (Unicode ham).
_BARE_DOMAIN_RE = re.compile(r"(?i)(?<![\w@])(?:[\w-]+\.)+[^\W\d_]{2,24}(?![\w-])(?:/\S*)?")
_TME_RE = re.compile(r"(?i)\b(?:t|telegram)\.me/\S*")
_MENTION_RE = re.compile(r"(?<![\w@])@\w{3,32}")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]+")


def _digits_to_ascii(text: str) -> str:
    if text.isascii():
        return text
    out: list[str] = []
    for ch in text:
        if ch.isdigit() and not ch.isascii():
            try:
                out.append(str(unicodedata.digit(ch)))
                continue
            except ValueError:
                pass
        out.append(ch)
    return "".join(out)


def normalize(text: str) -> str:
    """Filtr uchun: NFKC (to'liq kenglik -> ASCII), Unicode raqamlar, ko'rinmas belgilar va
    apostroflar olib tashlanadi (`to'lov` == `tolov`), kichik harf, `ё`->`е`, bo'shliqlar bitta."""
    t = unicodedata.normalize("NFKC", text).translate(_INVISIBLE)
    t = _digits_to_ascii(t).translate(_APOS).casefold().replace("ё", "е")
    return re.sub(r"\s+", " ", t).strip()


def strip_urls(text: str) -> str:
    """URL, email, yalang'och domen, t.me va @user ni olib tashlaydi (summary/snippet: I-2/M2,
    injection/PII). Avval NFKC: to'liq kenglikdagi `ｈｔｔｐｓ://` ham tutiladi."""
    t = unicodedata.normalize("NFKC", text).translate(_INVISIBLE)
    t = _URL_RE.sub(" ", t)
    t = _TME_RE.sub(" ", t)
    t = _EMAIL_RE.sub(" ", t)
    t = _BARE_DOMAIN_RE.sub(" ", t)
    t = _MENTION_RE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def clean_summary(text: str, limit: int = 200) -> str:
    """LLM chiqishi (ishonchsiz) -> xavfsiz qisqa matn: boshqaruv belgilari, URL, kodlar yo'q."""
    t = _CTRL_RE.sub(" ", text)
    t = strip_urls(t)
    t = mask_text(t)
    return t[:limit].strip()


def parse_sender(raw: str) -> tuple[str, str]:
    """(display_name, address_lower). Manzil yo'q/yaroqsiz bo'lsa ('', '')."""
    name, addr = parseaddr(raw)
    addr = addr.strip().lower()
    if "@" not in addr or addr.count("@") != 1 or " " in addr:
        return name.strip(), ""
    return name.strip(), addr


def domain_of(addr: str) -> str:
    return addr.rpartition("@")[2]


def matches_list(addr: str, entries: tuple[str, ...]) -> bool:
    """`entries`: to'liq manzil yoki domen. Domen sub-domenlarni ham qamraydi (`mail.hh.uz`)."""
    if not addr:
        return False
    dom = domain_of(addr)
    for e in entries:
        if "@" in e:
            if addr == e:
                return True
        elif dom == e or dom.endswith("." + e):
            return True
    return False
