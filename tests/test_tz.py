from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from app.core.clock import FixedClock, SystemClock
from app.core.tz import (
    TASHKENT,
    format_local,
    local_day_bounds_utc,
    local_to_utc,
    month_start_utc,
    to_local,
    to_utc,
)


def test_utc_to_tashkent_is_plus5() -> None:
    utc = datetime(2026, 11, 30, 19, 30, tzinfo=UTC)
    loc = to_local(utc)
    assert (loc.year, loc.month, loc.day, loc.hour, loc.minute) == (2026, 12, 1, 0, 30)
    assert loc.utcoffset() == timedelta(hours=5)


def test_local_to_utc_roundtrip() -> None:
    naive = datetime(2026, 12, 1, 9, 0)
    utc = local_to_utc(naive)
    assert utc == datetime(2026, 12, 1, 4, 0, tzinfo=UTC)
    assert to_local(utc).replace(tzinfo=None) == naive


def test_naive_rejected() -> None:
    with pytest.raises(ValueError, match="naive"):
        to_utc(datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="naive"):
        to_local(datetime(2026, 1, 1))
    with pytest.raises(ValueError, match="naive"):
        local_to_utc(datetime(2026, 1, 1, tzinfo=UTC))


def test_other_offset_normalised() -> None:
    dt = datetime(2026, 5, 1, 12, 0, tzinfo=timezone(timedelta(hours=-3)))
    assert to_utc(dt) == datetime(2026, 5, 1, 15, 0, tzinfo=UTC)


def test_day_bounds() -> None:
    start, end = local_day_bounds_utc(date(2026, 12, 1))
    assert start == datetime(2026, 11, 30, 19, 0, tzinfo=UTC)
    assert end - start == timedelta(days=1)


def test_month_start_uses_local_month() -> None:
    # 2026-11-30 20:00 UTC = 2026-12-01 01:00 Toshkent -> dekabr boshi
    got = month_start_utc(datetime(2026, 11, 30, 20, 0, tzinfo=UTC))
    assert got == datetime(2026, 11, 30, 19, 0, tzinfo=UTC)


def test_format_local() -> None:
    assert format_local(datetime(2026, 11, 30, 4, 0, tzinfo=UTC)) == "2026-11-30 09:00"
    assert str(TASHKENT) == "Asia/Tashkent"


def test_clocks() -> None:
    assert SystemClock().now_utc().tzinfo is not None
    c = FixedClock(datetime(2026, 1, 1, tzinfo=UTC))
    c.advance(timedelta(hours=1))
    assert c.now_utc() == datetime(2026, 1, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError, match="aware"):
        FixedClock(datetime(2026, 1, 1))


def test_local_to_utc_dst_gap_shifts_forward() -> None:
    ny = ZoneInfo("America/New_York")
    # 2026-03-08 02:30 mavjud emas (02:00 -> 03:00): 03:30 EDT = 07:30 UTC
    assert local_to_utc(datetime(2026, 3, 8, 2, 30), ny) == datetime(2026, 3, 8, 7, 30, tzinfo=UTC)


def test_local_to_utc_dst_fold_picks_first() -> None:
    ny = ZoneInfo("America/New_York")
    # 2026-11-01 01:30 ikki marta bo'ladi: birinchisi EDT (UTC-4) = 05:30 UTC
    assert local_to_utc(datetime(2026, 11, 1, 1, 30), ny) == datetime(
        2026, 11, 1, 5, 30, tzinfo=UTC
    )
    # fold=1 berilsa ham deterministik: birinchisi
    assert local_to_utc(datetime(2026, 11, 1, 1, 30, fold=1), ny) == datetime(
        2026, 11, 1, 5, 30, tzinfo=UTC
    )
