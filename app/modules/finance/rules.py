"""Qoidaviy moliya parseri (LLM'siz, bepul): summa + ko'paytirgich + valyuta + kategoriya + kind.

"taksi 25000", "maosh 5 mln", "5k", "obed 45 ming", "кофе 15к", "salary $1200" (uz/ru/en).
Karta raqami (Luhn-valid 13-19 raqam) summa sifatida O'QILMAYDI va izohga o'tmaydi; OTP/CVV
yonidagi raqamlar `app.llm.sanitize` bilan maskalanadi. Hech narsa logga yozilmaydi.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.llm.sanitize import luhn_valid, mask_text
from app.modules.finance.defaults import DEFAULT_CATEGORIES
from app.modules.finance.money import MAX_MINOR, to_minor

NOTE_MAX = 120
_CARD = "[karta]"

_APOS = str.maketrans({"’": "'", "ʻ": "'", "ʼ": "'", "‘": "'", "`": "'"})

_CARD4_RE = re.compile(r"(?<!\d)\d{4}(?:[ -]\d{4}){3}(?!\d)")
_CARD_RE = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
_DATE_TIME_RE = re.compile(
    r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b"
)
_NUM_RE = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:[  .,]\d{3})+(?!\d)|\d+(?:[.,]\d+)?)")
_GROUPED_RE = re.compile(r"\d{1,3}(?:[  .,]\d{3})+")
_SEP_RE = re.compile(r"[  .,]")

_MULT_RE = re.compile(
    r"\s?(?:(?P<b>mlrd|млрд|billion|milliard\w*|миллиард\w*)"
    r"|(?P<m>mln|млн|million\w*|миллион\w*|mil)"
    r"|(?P<t>ming|минг|тыс\w*|thousand))(?![a-zа-яё'])"
)
_MULT_K_RE = re.compile(r"[kк](?![a-zа-яё'])")  # faqat yopishgan: "5k", "15к"
_UNIT_RE = re.compile(
    r"\s?(?:ta|dona|шт\w*|kg|kilo\w*|кг|litr\w*|л|gr|marta|kishi|soat|kun|oy|yil|%)(?![a-zа-яё'])"
)
_CUR_AFTER_RE = re.compile(
    r"\s?(?:so'?m|som|sum|сум|сўм|сумов|uzs|usd|dollar\w*|доллар\w*|eur|euro|евро|rub|rubl\w*"
    r"|руб\w*|[$€₽])(?![a-zа-яё'])"
)
_CURRENCY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("USD", re.compile(r"\$|\busd\b|dollar|доллар|бакс|\bdol\b")),
    ("EUR", re.compile(r"€|\beur\b|euro|евро")),
    ("RUB", re.compile(r"₽|\brub\b|rubl|рубл|\bруб\b")),
    ("UZS", re.compile(r"\bso'?m\b|\bsom\b|\bsum\b|\bсум\b|\bсўм\b|\buzs\b")),
)
_FACTOR = {"b": 1_000_000_000, "m": 1_000_000, "t": 1_000, "k": 1_000}
_YESTERDAY = {"kecha", "вчера", "yesterday"}
_TODAY = {"bugun", "сегодня", "today"}
_TOKEN_RE = re.compile(r"[^\W\d_][\w']*")

_EXACT: dict[str, str] = {}
_PREFIX: list[tuple[str, str]] = []
for _cat in DEFAULT_CATEGORIES:
    for _kw in _cat.keywords:
        if len(_kw) <= 3:
            _EXACT.setdefault(_kw, _cat.code)
        else:
            _EXACT.setdefault(_kw, _cat.code)
            _PREFIX.append((_kw, _cat.code))


def match_keyword(token: str) -> str | None:
    """Bitta so'z -> standart kategoriya kodi (yoki None)."""
    code = _EXACT.get(token)
    if code is not None:
        return code
    for kw, c in _PREFIX:
        if token.startswith(kw):
            return c
    return None


def category_code_for_word(text: str) -> str | None:
    """LLM qaytargan erkin kategoriya matni ('transport', 'еда') -> standart kod."""
    for tok in _TOKEN_RE.findall(text.lower().translate(_APOS)):
        c = match_keyword(tok)
        if c is not None:
            return c
    return None


@dataclass(frozen=True, slots=True)
class RuleResult:
    kind: str  # income | expense
    amount_minor: int  # 0 = summa topilmadi
    currency: str
    category_code: str | None
    note: str | None
    confidence: float
    day_offset: int = 0  # 0 bugun, -1 kecha


@dataclass(frozen=True, slots=True)
class _Candidate:
    start: int
    end: int  # raqam + ko'paytirgich + valyuta so'zi oxiri
    amount_minor: int
    attached: bool  # ko'paytirgich/valyuta bog'langan
    ambiguous: bool


def mask_cards(text: str) -> tuple[str, bool]:
    """Karta raqamlari (4-4-4-4 guruh yoki Luhn-valid 13-19 raqam) -> '[karta]'."""
    has_card = False

    def repl4(_m: re.Match[str]) -> str:
        nonlocal has_card
        has_card = True
        return f" {_CARD} "

    def repl(m: re.Match[str]) -> str:
        nonlocal has_card
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            has_card = True
            return f" {_CARD} "
        return m.group(0)

    return _CARD_RE.sub(repl, _CARD4_RE.sub(repl4, text)), has_card


def prepare(text: str) -> tuple[str, bool]:
    """Kichik harf, apostrof normalizatsiyasi, karta raqami olib tashlanadi. (matn, karta_bor)."""
    return mask_cards(text.translate(_APOS).lower().strip())


def _parse_number(raw: str, *, has_mult: bool) -> tuple[Decimal | None, bool]:
    """(qiymat, noaniq). '25 000'/'25.000' -> 25000; '2.5' -> 2.5; '1.500 mln' -> 1.5 (noaniq)."""
    ambiguous = False
    try:
        if _GROUPED_RE.fullmatch(raw):
            seps = _SEP_RE.findall(raw)
            if has_mult and len(seps) == 1 and seps[0] in ".,":
                ambiguous = True
                return Decimal(raw.replace(",", ".")), ambiguous
            return Decimal(_SEP_RE.sub("", raw)), ambiguous
        return Decimal(raw.replace(",", ".")), ambiguous
    except InvalidOperation:  # pragma: no cover - regex buni oldini oladi
        return None, True


def _candidates(text: str) -> list[_Candidate]:
    out: list[_Candidate] = []
    for m in _NUM_RE.finditer(text):
        rest = text[m.end() :]
        if _UNIT_RE.match(rest):
            continue  # "3 ta", "2 kg": miqdor, summa emas
        end = m.end()
        factor = 1
        attached = False
        mm = _MULT_RE.match(rest)
        if mm is not None:
            factor = _FACTOR[mm.lastgroup or "t"]
            end += mm.end()
            attached = True
        else:
            km = _MULT_K_RE.match(rest)
            if km is not None:
                factor = _FACTOR["k"]
                end += km.end()
                attached = True
        value, amb = _parse_number(m.group(0), has_mult=factor != 1)
        if value is None:
            continue
        cm = _CUR_AFTER_RE.match(text[end:])
        if cm is not None:
            end += cm.end()
            attached = True
        before = text[: m.start()].rstrip()
        if before.endswith(("$", "€", "₽")):
            attached = True
        total = value * factor
        if total > Decimal(MAX_MINOR):
            out.append(_Candidate(m.start(), end, MAX_MINOR + 1, attached, True))
            continue
        out.append(_Candidate(m.start(), end, to_minor(total), attached, amb))
    return out


def _currency(text: str) -> tuple[str, bool]:
    found = [code for code, rx in _CURRENCY_PATTERNS if rx.search(text)]
    non_uzs = [c for c in found if c != "UZS"]
    if len(non_uzs) > 1 or (non_uzs and "UZS" in found):
        return (non_uzs[0] if non_uzs else "UZS"), True
    return (non_uzs[0] if non_uzs else "UZS"), False


def _clean_note(text: str, cand: _Candidate | None) -> str | None:
    if cand is not None:
        text = text[: cand.start] + " " + text[cand.end :]
    text = _CARD_RE.sub(" ", text.replace(_CARD, " "))
    text = re.sub(r"[$€₽]", " ", text)
    text = _CUR_AFTER_RE.sub(" ", text)
    text = mask_text(text)
    words = [w for w in text.split() if w.strip(" ,.;:-!?") not in _YESTERDAY | _TODAY]
    note = " ".join(words).strip(" ,.;:-!?")
    return note[:NOTE_MAX] if note else None


def parse_rules(raw_text: str) -> RuleResult:
    text, has_card = prepare(raw_text)
    scrubbed = _DATE_TIME_RE.sub(" ", text)
    cands = _candidates(scrubbed)
    currency, cur_conflict = _currency(scrubbed)

    cand: _Candidate | None = None
    if cands:
        attached = [c for c in cands if c.attached]
        cand = attached[0] if attached else cands[-1]

    tokens = _TOKEN_RE.findall(scrubbed)
    day_offset = -1 if any(t in _YESTERDAY for t in tokens) else 0
    codes: list[str] = []
    for tok in tokens:
        c = match_keyword(tok)
        if c is not None and c not in codes:
            codes.append(c)

    kinds = {next(x.kind for x in DEFAULT_CATEGORIES if x.code == c) for c in codes}
    if codes:
        first = next(x for x in DEFAULT_CATEGORIES if x.code == codes[0])
        kind, code = first.kind, first.code
    else:
        kind, code = "expense", None

    note = _clean_note(scrubbed, cand)
    if cand is None or cand.amount_minor <= 0:
        return RuleResult(kind, 0, currency, code, note, 0.0, day_offset)

    conf = 0.95 if len(codes) == 1 else (0.7 if codes else (0.7 if tokens else 0.6))
    if len(codes) > 1 or len(kinds) > 1:
        conf = min(conf, 0.7)
    if len(cands) > 1:
        conf = min(conf, 0.5)  # bir nechta summa: qaysi biri ekanini foydalanuvchi tasdiqlasin
    if cur_conflict or cand.ambiguous:
        conf = min(conf, 0.6)
    if cand.amount_minor > MAX_MINOR:
        return RuleResult(kind, 0, currency, code, note, 0.0, day_offset)
    if has_card:
        conf = min(conf, 0.7)
    return RuleResult(kind, cand.amount_minor, currency, code, note, conf, day_offset)


def scrub_note(note: str | None) -> str | None:
    """Izohni saqlashdan oldin: karta raqami -> [karta], OTP/parol/kalit maskalanadi; kesiladi."""
    if note is None:
        return None
    cleaned = " ".join(mask_text(mask_cards(note)[0]).split())
    return cleaned[:NOTE_MAX] if cleaned else None
