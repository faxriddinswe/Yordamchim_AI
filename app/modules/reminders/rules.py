"""Qoidaviy parser (LLM'siz): "ertaga 10da dori ichish", "30 minutdan keyin ...",
"har kuni 9:00 ...", "dushanba 14:30 ...", "15-dekabr 10:00 ..." (uz lotin, ru, en).

Natija `RuleResult`; ishonch (confidence):
- aniq vaqt + aniq sana/nisbiy: 0.9; faqat vaqt (bugun/ertaga avtomatik): 0.85;
- sana bor, vaqt yo'q (standart 09:00): 0.6; soat 1-6 va ertalab/kechqurun aniqlanmagan: 0.6;
"kechasi/ночи/night": 1..5 -> AM, 6..11 -> PM, 12 -> 00:00; sana aniq bo'lsa tun o'sha kunga
tegishli (sana +1) va ishonch 0.6 (tasdiq).
< 0.8 bo'lsa chaqiruvchi LLM'ga o'tadi yoki egasidan tasdiq so'raydi.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta

_APOS = str.maketrans({"ʻ": "'", "ʼ": "'", "’": "'", "`": "'", "‘": "'", "´": "'"})

_DAY_WORDS: dict[str, int] = {
    "bugun": 0, "bugunga": 0, "сегодня": 0, "today": 0,
    "ertaga": 1, "ertagaga": 1, "завтра": 1, "tomorrow": 1,
    "indinga": 2, "ertadan keyin": 2, "послезавтра": 2,
}  # fmt: skip

_WEEKDAYS: dict[str, int] = {
    "dushanba": 0, "понедельник": 0, "monday": 0,
    "seshanba": 1, "вторник": 1, "tuesday": 1,
    "chorshanba": 2, "среда": 2, "среду": 2, "wednesday": 2,
    "payshanba": 3, "четверг": 3, "thursday": 3,
    "juma": 4, "пятница": 4, "пятницу": 4, "friday": 4,
    "shanba": 5, "суббота": 5, "субботу": 5, "saturday": 5,
    "yakshanba": 6, "воскресенье": 6, "sunday": 6,
}  # fmt: skip

_MONTHS: dict[str, int] = {
    "yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6, "iyul": 7,
    "avgust": 8, "sentabr": 9, "sentyabr": 9, "oktabr": 10, "oktyabr": 10, "noyabr": 11,
    "dekabr": 12,
}  # fmt: skip

_REC_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(har kuni|har kun|kuniga|ежедневно|каждый день|every day|daily)\b"), "daily"),
    (
        re.compile(r"\b(har hafta|har haftada|еженедельно|каждую неделю|every week|weekly)\b"),
        "weekly",
    ),
    (re.compile(r"\b(har oy|har oyda|ежемесячно|каждый месяц|every month|monthly)\b"), "monthly"),
    (re.compile(r"\b(har yili|har yil|ежегодно|каждый год|every year|yearly)\b"), "yearly"),
]
_EVERY_WEEKDAY = re.compile(r"\b(?:har|каждый|каждую|every)\s+(" + "|".join(_WEEKDAYS) + r")\b")

_REL = re.compile(
    r"\b(?:(\d{1,4})\s*(daqiqa|minut|min|soat|kun|hafta)\s*(?:dan keyin|dan so'ng|dan|keyin|so'ng)"
    r"|через\s+(\d{1,4})\s*(минут\w*|час\w*|дн\w*|день|недел\w*)"
    r"|in\s+(\d{1,4})\s*(minutes?|mins?|hours?|days?|weeks?))\b"
)
_BAD_CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})\b")
# Faqat ":" — "3.50" (narx) va "15.12" (sana) vaqt emas. Nuqta faqat "soat/в/at" dan keyin.
_TIME_COLON = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_TIME_SOAT = re.compile(r"\b(?:soat|в|at)\s+([01]?\d|2[0-3])(?:[:.]([0-5]\d))?\b")
_TIME_DA = re.compile(r"\b([01]?\d|2[0-3])\s*(?:da|dа)\b")  # "5 ga" vaqt emas
_DATE_NUM = re.compile(r"\b(\d{1,2})[./](\d{1,2})\b(?![:.]\d)")
_DATE_MONTH = re.compile(r"\b(\d{1,2})(?:-|\s+)(" + "|".join(_MONTHS) + r")\b")

_MORNING = re.compile(r"\b(ertalab|tongda|утра|утром|am|morning)\b")
_EVENING = re.compile(r"\b(kechqurun|kechki|oqshom|вечера|вечером|pm|evening)\b")
_NIGHT = re.compile(r"\b(kechasi|tunda|tungi|ночи|ночью|night)\b")
_NOON = re.compile(r"\b(tushda|tushlikda|tushdan keyin|днем|днём|afternoon)\b")
_FILLER = re.compile(
    r"\b(eslat(?:ib)?(?: qo'y| qo'ying| ber)?|menga|iltimos|remind me(?: to)?|"
    r"напомни(?:ть)?(?: мне)?|kuni|vaqtida|soat|da|ga|в|at|to|на)\b"
)
DEFAULT_HOUR = time(9, 0)


@dataclass(frozen=True, slots=True)
class RuleResult:
    text: str
    due_local: datetime
    recurrence: str | None
    confidence: float


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.translate(_APOS).lower()).strip()


def _strip(s: str, span: tuple[int, int]) -> str:
    return s[: span[0]] + " " + s[span[1] :]


def _clean_text(s: str) -> str:
    s = _FILLER.sub(" ", s)
    s = re.sub(r"[,;:!?]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -.,")
    return s


def _apply_period(hour: int, low: str) -> tuple[int, bool, bool]:
    """(soat, noaniqmi, kechaMi). `kechaMi`: tun tokeni bor va soat 12/1..5 (yarim tun
    atrofi): sana aniq bo'lsa tun o'sha kunga tegishli => sana +1 (chaqiruvchi qo'llaydi)."""
    if _NIGHT.search(low):
        if hour == 12:
            return 0, False, True
        if 1 <= hour <= 5:
            return hour, False, True  # AM: "kechasi 2da" = 02:00
        if 6 <= hour <= 11:
            return hour + 12, False, False  # "kechasi 10da" = 22:00
        return hour, False, False
    if _EVENING.search(low):
        return (hour + 12 if 1 <= hour <= 11 else hour), False, False
    if _NOON.search(low):
        return (hour + 12 if 1 <= hour <= 6 else hour), False, False
    if _MORNING.search(low):
        return (0 if hour == 12 else hour), False, False
    return hour, 1 <= hour <= 6, False


def parse_rules(text: str, now_local: datetime) -> RuleResult | None:
    """`now_local`: naive mahalliy hozirgi vaqt. Tushunmasa None."""
    low = _norm(text)
    if any(int(h) > 23 or int(m) > 59 for h, m in _BAD_CLOCK.findall(low)):
        return None  # "25:00" kabi mavjud bo'lmagan vaqt
    work = low
    recurrence: str | None = None
    rec_weekday: int | None = None

    # takroriylik
    m = _EVERY_WEEKDAY.search(work)
    if m:
        recurrence, rec_weekday = "weekly", _WEEKDAYS[m.group(1)]
        work = _strip(work, m.span())
    else:
        for pat, name in _REC_PATTERNS:
            m = pat.search(work)
            if m:
                recurrence = name
                work = _strip(work, m.span())
                break

    # nisbiy: "30 minutdan keyin"
    m = _REL.search(work)
    if m:
        g = m.groups()
        n_s, unit = (g[0], g[1]) if g[0] else ((g[2], g[3]) if g[2] else (g[4], g[5]))
        n = int(n_s)
        if unit.startswith(("daqiqa", "min", "минут")):
            delta = timedelta(minutes=n)
        elif unit.startswith(("soat", "час", "hour")):
            delta = timedelta(hours=n)
        elif unit.startswith(("kun", "дн", "день", "day")):
            delta = timedelta(days=n)
        else:
            delta = timedelta(weeks=n)
        if n == 0:
            return None
        task = _clean_text(_strip(work, m.span()))
        if not task:
            return None
        due = (now_local + delta).replace(second=0, microsecond=0)
        return RuleResult(task[:300], due, recurrence, 0.9)

    # sana
    day_offset: int | None = None
    explicit_date: tuple[int, int] | None = None
    weekday: int | None = rec_weekday
    for word in sorted(_DAY_WORDS, key=len, reverse=True):
        m = re.search(rf"(?<!\w){re.escape(word)}(?!\w)", work)
        if m:
            day_offset = _DAY_WORDS[word]
            work = _strip(work, m.span())
            break
    if day_offset is None and weekday is None:
        m = re.search(r"\b(" + "|".join(_WEEKDAYS) + r")\b", work)
        if m:
            weekday = _WEEKDAYS[m.group(1)]
            work = _strip(work, m.span())
    if day_offset is None and weekday is None:
        m2 = _DATE_MONTH.search(work)
        if m2:
            explicit_date = (int(m2.group(1)), _MONTHS[m2.group(2)])
            work = _strip(work, m2.span())
        else:
            m3 = _DATE_NUM.search(work)
            if m3 and 1 <= int(m3.group(1)) <= 31 and 1 <= int(m3.group(2)) <= 12:
                explicit_date = (int(m3.group(1)), int(m3.group(2)))
                work = _strip(work, m3.span())

    # vaqt
    hh: int | None = None
    mm = 0
    for pat in (_TIME_COLON, _TIME_SOAT, _TIME_DA):
        m = pat.search(work)
        if m:
            hh = int(m.group(1))
            mm = int(m.group(2)) if m.lastindex and m.lastindex >= 2 and m.group(2) else 0
            work = _strip(work, m.span())
            break
    ambiguous = False
    night_shift = False
    if hh is not None:
        hh, ambiguous, night_shift = _apply_period(hh, work)
        if hh > 23:
            return None
        for pat in (_MORNING, _EVENING, _NOON, _NIGHT):
            work = pat.sub(" ", work)

    if hh is None and day_offset is None and weekday is None and explicit_date is None:
        return None  # vaqt ham, sana ham yo'q (takroriylik bo'lsa ham): LLM yoki egasidan so'raladi

    task = _clean_text(work)
    if not task:
        return None

    base_date = now_local.date()
    at = time(hh, mm) if hh is not None else DEFAULT_HOUR
    confidence = 0.9
    if hh is None:
        confidence = 0.6
    elif day_offset is None and weekday is None and explicit_date is None:
        confidence = 0.85
    if ambiguous:
        confidence = min(confidence, 0.6)
    explicit_day = day_offset is not None or weekday is not None or explicit_date is not None
    if night_shift and explicit_day:
        confidence = min(confidence, 0.6)  # "ertaga kechasi 2da": qaysi kun? tasdiq so'raladi

    if day_offset is not None:
        due_date = base_date + timedelta(days=day_offset)
    elif weekday is not None:
        ahead = (weekday - base_date.weekday()) % 7
        due_date = base_date + timedelta(days=ahead)
        if ahead == 0 and datetime.combine(due_date, at) <= now_local:
            due_date += timedelta(days=7)
    elif explicit_date is not None:
        d, mo = explicit_date
        year = now_local.year
        try:
            due_date = base_date.replace(year=year, month=mo, day=d)
            if datetime.combine(due_date, at) <= now_local:
                due_date = due_date.replace(year=year + 1)
        except ValueError:
            return None
    else:
        due_date = base_date
        if datetime.combine(due_date, at) <= now_local:
            due_date += timedelta(days=1)

    if night_shift and explicit_day:
        due_date += timedelta(days=1)  # tun o'sha kunning davomi: yarim tundan keyingi soat
    return RuleResult(task[:300], datetime.combine(due_date, at), recurrence, confidence)
