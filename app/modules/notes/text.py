"""Matn yordamchilari: normalizatsiya, "Saqla:" ajratish, teg, FTS5 so'rov tozalash."""

from __future__ import annotations

import re
import unicodedata

MAX_BODY = 4000
MAX_TAGS = 10
MAX_TAG_LEN = 32
MAX_QUERY_TOKENS = 8
MAX_TOKEN_LEN = 64

# Apostrof variantlari: ' ` ´ ʻ ʼ ‘ ’ ′ (o'zbek lotin o', g')
_APOS = dict.fromkeys(map(ord, "'`´ʻʼʹ‘’′"), None)
_WORD = re.compile(r"\w+", re.UNICODE)
_TAG = re.compile(rf"(?<![\w#])#(\w{{1,{MAX_TAG_LEN}}})", re.UNICODE)
_SAVE = re.compile(
    r"^\s*(?:saqla|saqlash|сақла|сақлаш|сохрани|сохранить|save|qayd)\s*[:：]\s*(?P<body>.+)\Z",
    re.IGNORECASE | re.DOTALL,
)


def normalize_text(text: str) -> str:
    """Indekslash va qidiruv uchun BIR XIL normalizatsiya: NFC, kichik harf,
    apostroflar olib tashlanadi ("o'zbek" == "oʻzbek" == "ozbek")."""
    return unicodedata.normalize("NFC", text).translate(_APOS).casefold()


def extract_note_text(message: str) -> str | None:
    """ "Saqla: matn" (lotin/kirill, `:` majburiy) -> matn; boshqacha -> None."""
    m = _SAVE.match(unicodedata.normalize("NFC", message))
    if m is None:
        return None
    body = m.group("body").strip()
    return body or None


def normalize_tag(tag: str) -> str | None:
    t = normalize_text(tag).strip().lstrip("#")
    t = "".join(_WORD.findall(t))
    return t[:MAX_TAG_LEN] if t else None


def extract_tags(body: str, extra: tuple[str, ...] = ()) -> list[str]:
    """Matndagi `#teg` va qo'shimcha teglar; kichik harf, takrorsiz, tartib saqlanadi."""
    out: list[str] = []
    for raw in (*_TAG.findall(body), *extra):
        t = normalize_tag(raw)
        if t and t not in out:
            out.append(t)
    return out[:MAX_TAGS]


def split_query(query: str) -> tuple[list[str], list[str]]:
    """Foydalanuvchi so'rovi -> (so'zlar, teglar). Faqat `\\w` belgilar qoladi: FTS5 operatorlari,
    qo'shtirnoq, `*`, `:`, `-`, `NEAR`, qavslar yo'qoladi."""
    tags: list[str] = []
    words: list[str] = []
    for tag in _TAG.findall(query):
        t = normalize_tag(tag)
        if t and t not in tags:
            tags.append(t)
    stripped = _TAG.sub(" ", query)
    for w in _WORD.findall(normalize_text(stripped)):
        words.append(w[:MAX_TOKEN_LEN])
    return words[:MAX_QUERY_TOKENS], tags[:MAX_TAGS]


def build_fts_query(words: list[str]) -> str:
    """Har so'z qo'shtirnoqda (literal; `AND`/`OR`/`NOT`/`NEAR` oddiy so'z bo'ladi),
    oxirgisi prefiks. Ichki `"` baribir ikkilantiriladi (split_query faqat `\\w` qoldiradi)."""
    if not words:
        return ""
    parts = ['"' + w.replace('"', '""') + '"' for w in words]
    parts[-1] += "*"
    return " ".join(parts)
