from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from app.core.errors import ValidationFailed
from app.modules.reminders.errors import InvalidReminder
from app.modules.reminders.planning import (
    DEFAULT_OFFSETS,
    fire_time,
    normalize_offsets,
    plan_fires,
)
from app.modules.reminders.recurrence import Recurrence, next_occurrence

from tests.sched_helpers import utc

TSH = ZoneInfo("Asia/Tashkent")
BERLIN = ZoneInfo("Europe/Berlin")


def local(d: datetime, tz: ZoneInfo) -> str:
    return d.astimezone(tz).strftime("%Y-%m-%d %H:%M")


def test_rrule_parse_format() -> None:
    assert Recurrence.parse("FREQ=DAILY").format() == "FREQ=DAILY"
    assert Recurrence.parse("FREQ=WEEKLY;INTERVAL=2;BYDAY=TH,TU").format() == (
        "FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,TH"
    )
    for bad in (
        "FREQ=HOURLY",
        "INTERVAL=2",
        "FREQ=DAILY;COUNT=3",
        "FREQ=DAILY;BYDAY=MO",
        "FREQ=DAILY;INTERVAL=0",
        "FREQ=WEEKLY;BYDAY=XX",
    ):
        with pytest.raises(ValidationFailed):
            Recurrence.parse(bad)


def test_from_llm() -> None:
    assert Recurrence.from_llm("weekly", 2, ["thu", "tue"]).format() == (
        "FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,TH"
    )
    with pytest.raises(ValidationFailed):
        Recurrence.from_llm("hourly")
    with pytest.raises(ValidationFailed):
        Recurrence.from_llm("daily", 1, ["mon"])


def test_daily_next() -> None:
    start = utc(2026, 11, 30, 4, 0)  # 09:00 Toshkent
    assert next_occurrence(start, "FREQ=DAILY", TSH, utc(2026, 11, 30, 4, 0)) == utc(
        2026, 12, 1, 4, 0
    )
    assert next_occurrence(start, "FREQ=DAILY", TSH, utc(2026, 11, 30, 3, 0)) == start
    # uzoq kelajak (restartdan keyin): coalesce, bitta natija
    assert next_occurrence(start, "FREQ=DAILY", TSH, utc(2027, 3, 1, 10, 0)) == utc(
        2027, 3, 2, 4, 0
    )


def test_interval_and_weekly() -> None:
    start = utc(2026, 11, 30, 4, 0)
    assert next_occurrence(start, "FREQ=DAILY;INTERVAL=3", TSH, start) == utc(2026, 12, 3, 4, 0)
    assert next_occurrence(start, "FREQ=WEEKLY", TSH, start) == utc(2026, 12, 7, 4, 0)


def test_monthly_clamps_without_drift() -> None:
    start = utc(2026, 1, 31, 4, 0)
    feb = next_occurrence(start, "FREQ=MONTHLY", TSH, start)
    assert local(feb, TSH) == "2026-02-28 09:00"
    mar = next_occurrence(start, "FREQ=MONTHLY", TSH, feb)
    assert local(mar, TSH) == "2026-03-31 09:00"  # 28-martga siljimaydi
    leap = next_occurrence(utc(2027, 1, 31, 4, 0), "FREQ=MONTHLY", TSH, utc(2027, 1, 31, 4, 0))
    assert local(leap, TSH) == "2027-02-28 09:00"


def test_yearly_feb29() -> None:
    start = utc(2028, 2, 29, 4, 0)
    nxt = next_occurrence(start, "FREQ=YEARLY", TSH, start)
    assert local(nxt, TSH) == "2029-02-28 09:00"
    assert local(next_occurrence(start, "FREQ=YEARLY", TSH, utc(2031, 6, 1, 0, 0)), TSH) == (
        "2032-02-29 09:00"
    )


def test_weekly_byday_tue_thu() -> None:
    # 2026-12-01 seshanba 08:00 Toshkent
    start = utc(2026, 12, 1, 3, 0)
    rule = "FREQ=WEEKLY;BYDAY=TU,TH"
    a = next_occurrence(start, rule, TSH, start)
    assert local(a, TSH) == "2026-12-03 08:00"
    b = next_occurrence(start, rule, TSH, a)
    assert local(b, TSH) == "2026-12-08 08:00"
    # har 2 hafta
    c = next_occurrence(start, "FREQ=WEEKLY;INTERVAL=2;BYDAY=TU,TH", TSH, a)
    assert local(c, TSH) == "2026-12-15 08:00"


def test_dst_daily_wall_clock_stays_9am_berlin() -> None:
    # Berlin yoz vaqtiga o'tadi 2027-03-28: har kuni 09:00 mahalliy doim 09:00 bo'lib qoladi
    start = datetime(2027, 3, 26, 9, 0, tzinfo=BERLIN).astimezone(UTC)
    cur = start
    seen = []
    for _ in range(4):
        cur = next_occurrence(start, "FREQ=DAILY", BERLIN, cur)
        seen.append(local(cur, BERLIN))
    assert seen == [
        "2027-03-27 09:00",
        "2027-03-28 09:00",
        "2027-03-29 09:00",
        "2027-03-30 09:00",
    ]
    # UTC soati o'zgardi (08:00 -> 07:00)
    assert next_occurrence(start, "FREQ=DAILY", BERLIN, utc(2027, 3, 27, 12, 0)) == utc(
        2027, 3, 28, 7, 0
    )


def test_normalize_offsets() -> None:
    assert normalize_offsets(None) == list(DEFAULT_OFFSETS)
    assert normalize_offsets([0, -60, -60, -30]) == [-60, -30, 0]
    for bad in ([], [5], [-100000], [0, -1, -2, -3, -4, -5]):
        with pytest.raises(InvalidReminder):
            normalize_offsets(bad)


def test_fire_time_day_offset_uses_wall_clock_across_dst() -> None:
    due = datetime(2027, 3, 28, 9, 0, tzinfo=BERLIN).astimezone(UTC)  # DST kuni (02:00 -> 03:00)
    day_before = fire_time(due, -1440, BERLIN)
    assert local(day_before, BERLIN) == "2027-03-27 09:00"  # 23 soat, 24 emas
    assert (due - day_before).total_seconds() == 23 * 3600
    hour_before = fire_time(due, -60, BERLIN)
    assert (due - hour_before).total_seconds() == 3600
    assert fire_time(due, 0, BERLIN) == due


def test_plan_fires_skips_past_offsets_and_never_empty() -> None:
    now = utc(2026, 11, 30, 9, 0)
    due = utc(2026, 11, 30, 9, 30)
    planned = plan_fires(due, [-1440, -60, 0], TSH, now)
    assert planned == [(0, due)]  # -1 kun va -1 soat allaqachon o'tgan
    due2 = utc(2026, 12, 2, 9, 0)
    assert [o for o, _ in plan_fires(due2, [-1440, -60, 0], TSH, now)] == [-1440, -60, 0]
    # faqat o'tgan offset berilsa ham vaqtida fire qo'shiladi
    assert plan_fires(due, [-60], TSH, now) == [(0, due)]
