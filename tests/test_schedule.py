import time
from datetime import date, datetime

import pytest

from app import schedule as sc


def ts(y, m, d, h=0, mi=0):
    return time.mktime(datetime(y, m, d, h, mi).timetuple())


def fmt(t):
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def test_weekly_saturday_at_3():
    s = sc.clean({"kind": "weekly", "time": "03:00", "weekdays": [5]})
    assert fmt(sc.next_run(s, ts(2026, 12, 21, 12))) == "2026-12-26 03:00"      # Monday -> Saturday
    assert fmt(sc.next_run(s, ts(2026, 12, 26, 2, 59))) == "2026-12-26 03:00"   # same day, still ahead
    assert fmt(sc.next_run(s, ts(2026, 12, 26, 3, 0))) == "2027-01-02 03:00"    # exactly at the time -> next week
    assert sc.describe(s) == "Every Saturday at 03:00"


def test_every_two_days_uses_anchor():
    s = sc.clean({"kind": "days", "time": "03:00", "every": 2})
    s["anchor"] = "2026-12-21"
    assert fmt(sc.next_run(s, ts(2026, 12, 21, 1))) == "2026-12-21 03:00"
    assert fmt(sc.next_run(s, ts(2026, 12, 21, 4))) == "2026-12-23 03:00"
    assert fmt(sc.next_run(s, ts(2026, 12, 23, 4))) == "2026-12-25 03:00"
    kept = sc.clean({"kind": "days", "time": "03:00", "every": 2}, s)
    assert kept["anchor"] == "2026-12-21"                                        # editing keeps the rhythm
    assert sc.clean({"kind": "days", "time": "03:00", "every": 3}, s)["anchor"] == date.today().isoformat()


def test_daily_and_weekdays():
    assert fmt(sc.next_run(sc.clean({"kind": "daily", "time": "23:30"}), ts(2026, 12, 21, 23, 31))) == "2026-12-22 23:30"
    wk = sc.clean({"kind": "weekly", "time": "08:00", "weekdays": [0, 1, 2, 3, 4]})
    assert fmt(sc.next_run(wk, ts(2026, 12, 25, 9))) == "2026-12-28 08:00"       # Friday evening -> Monday
    assert sc.describe(wk) == "Weekdays at 08:00"


def test_monthly_clamps_to_last_day():
    s = sc.clean({"kind": "monthly", "time": "01:00", "dom": 31})
    assert fmt(sc.next_run(s, ts(2027, 2, 1))) == "2027-02-28 01:00"


def test_cron():
    s = sc.clean({"kind": "cron", "cron": "0 3 * * 6"})
    assert fmt(sc.next_run(s, ts(2026, 12, 21))) == "2026-12-26 03:00"
    q = sc.clean({"kind": "cron", "cron": "*/15 9-10 * * 1-5"})
    assert fmt(sc.next_run(q, ts(2026, 12, 21, 9, 20))) == "2026-12-21 09:30"
    assert fmt(sc.next_run(q, ts(2026, 12, 21, 10, 50))) == "2026-12-22 09:00"
    assert fmt(sc.next_run(sc.clean({"kind": "cron", "cron": "30 2 1 * *"}), ts(2026, 12, 21))) == "2027-01-01 02:30"


@pytest.mark.parametrize("bad", [
    {"kind": "weekly", "time": "03:00", "weekdays": []}, {"kind": "daily", "time": "25:00"},
    {"kind": "days", "time": "03:00", "every": 0}, {"kind": "monthly", "time": "03:00", "dom": 32},
    {"kind": "cron", "cron": "0 3 * *"}, {"kind": "cron", "cron": "61 3 * * *"}, {"kind": "nope"}])
def test_rejects_bad_input(bad):
    with pytest.raises(sc.ScheduleError):
        sc.clean(bad)


def test_next_after_interval_and_manual():
    assert sc.next_after({"interval": "off"}, 100) is None
    assert sc.next_after({"interval": "15"}, 100) == 100 + 900
    assert sc.next_after({"interval": "custom", "custom_minutes": 45}, 0) == 2700
