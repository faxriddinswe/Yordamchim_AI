from __future__ import annotations

from zoneinfo import ZoneInfo

import pytest
from app.core.errors import ValidationFailed
from app.scheduler.schedule import next_cron_run, next_interval_run, parse_cron, valid_hhmm

from tests.sched_helpers import utc

TSH = ZoneInfo("Asia/Tashkent")
BERLIN = ZoneInfo("Europe/Berlin")


dt = utc


def test_parse_cron_roundtrip_and_errors() -> None:
    assert parse_cron("08:00").format() == "08:00"
    assert parse_cron("09:30@thu,mon").format() == "09:30@mon,thu"
    for bad in ("8:00", "25:00", "08:60", "08:00@xyz", "08:00@", "daily"):
        with pytest.raises(ValidationFailed):
            parse_cron(bad)


def test_valid_hhmm() -> None:
    assert valid_hhmm("7:30") == "07:30"
    assert valid_hhmm(" 20.05 ") == "20:05"
    for bad in ("24:00", "7", "abc", "12:5"):
        with pytest.raises(ValidationFailed):
            valid_hhmm(bad)


def test_daily_tashkent_before_and_after() -> None:
    # 08:00 Toshkent = 03:00 UTC
    assert next_cron_run("08:00", dt(2026, 11, 30, 2, 0), TSH) == dt(2026, 11, 30, 3, 0)
    assert next_cron_run("08:00", dt(2026, 11, 30, 3, 0), TSH) == dt(2026, 12, 1, 3, 0)  # qat'iy >
    assert next_cron_run("20:00", dt(2026, 11, 30, 3, 0), TSH) == dt(2026, 11, 30, 15, 0)


def test_weekly() -> None:
    # 2026-11-30 dushanba. "09:00@wed" -> 2 dekabr
    assert next_cron_run("09:00@wed", dt(2026, 11, 30, 10, 0), TSH) == dt(2026, 12, 2, 4, 0)
    # shu kun, vaqt hali kelmagan
    assert next_cron_run("09:00@mon", dt(2026, 11, 30, 0, 0), TSH) == dt(2026, 11, 30, 4, 0)


def test_dst_spring_gap_berlin() -> None:
    # Berlin 2027-03-28 02:00 -> 03:00 (gap): "02:30" yo'q -> 03:30
    nxt = next_cron_run("02:30", dt(2027, 3, 27, 12, 0), BERLIN)
    assert nxt.astimezone(BERLIN).strftime("%Y-%m-%d %H:%M") == "2027-03-28 03:30"
    # keyingi kun yana 02:30 (yozgi vaqt UTC+2) = 00:30 UTC
    assert next_cron_run("02:30", nxt, BERLIN) == dt(2027, 3, 29, 0, 30)


def test_dst_fall_fold_berlin_runs_once() -> None:
    # 2026-10-25 03:00 -> 02:00; "02:30" ikki marta bo'ladi: birinchisi (UTC+2 = 00:30 UTC)
    first = next_cron_run("02:30", dt(2026, 10, 24, 12, 0), BERLIN)
    assert first == dt(2026, 10, 25, 0, 30)
    # undan keyin keyingi occurrence ertasi kuni (ikkinchi 02:30 = 01:30 UTC ishlatilmaydi)
    assert next_cron_run("02:30", first, BERLIN) == dt(2026, 10, 26, 1, 30)


def test_interval_keeps_cadence_and_coalesces() -> None:
    sched = dt(2026, 11, 30, 9, 0)
    assert next_interval_run(sched, 600, dt(2026, 11, 30, 8, 0)) == dt(2026, 11, 30, 9, 10)
    assert next_interval_run(sched, 600, dt(2026, 11, 30, 9, 0, 5)) == dt(2026, 11, 30, 9, 10)
    # 1 soat o'tib ketdi: bitta natija, kadans saqlangan, > now
    assert next_interval_run(sched, 600, dt(2026, 11, 30, 10, 3)) == dt(2026, 11, 30, 10, 10)
