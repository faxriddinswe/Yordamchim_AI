"""CSV eksport. Formula-injection himoyasi (OWASP CSV injection): hujayra `=`, `+`, `-`, `@`,
TAB yoki CR bilan boshlansa (bosh bo'shliq/boshqaruv belgilaridan keyin ham) oldiga `'` qo'yiladi.
UTF-8 BOM bilan (Excel kirill/o'zbek harflarini to'g'ri ochishi uchun)."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from app.core.tz import to_local
from app.modules.finance.money import major_str
from app.modules.finance.schemas import EntryView

HEADER = ("date", "time", "kind", "amount", "currency", "category", "note", "source")
_DANGEROUS = ("=", "+", "-", "@", "\t", "\r", "\n")
_STRIP = " \t\r\n\x0b\x0c ﻿​"


def csv_safe(value: str) -> str:
    stripped = value.lstrip(_STRIP)
    if value.startswith(_DANGEROUS) or stripped.startswith(_DANGEROUS):
        return "'" + value
    return value


def entries_to_csv(entries: Iterable[EntryView], tz: ZoneInfo) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(HEADER)
    for e in entries:
        when = to_local(e.occurred_at, tz)
        w.writerow(
            (
                f"{when:%Y-%m-%d}",
                f"{when:%H:%M}",
                e.kind,
                major_str(e.amount_minor),
                e.currency,
                csv_safe(e.category_name or ""),
                csv_safe(e.note or ""),
                e.source,
            )
        )
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")
