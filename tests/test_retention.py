from datetime import datetime, timedelta

from app import retention


def names(start, count, step_hours=24):
    t = datetime(2026, 12, 21, 2, 0, 0)
    return [retention.snap_name(t - timedelta(hours=step_hours * i)) for i in range(count)][::-1]


def test_retention_off_keeps_everything():
    n = names(0, 30)
    assert retention.select_keep(n, 0, 0, 0) == set(n)


def test_daily_only():
    n = names(0, 30)
    keep = retention.select_keep(n, 7, 0, 0)
    assert len(keep) == 7 and n[-1] in keep and n[-7] in keep and n[-8] not in keep


def test_newest_always_kept():
    n = names(0, 3)
    assert n[-1] in retention.select_keep(n, 1, 1, 1)


def test_gfs_mix_keeps_more_than_daily():
    n = names(0, 200)
    keep = retention.select_keep(n, 7, 4, 6)
    assert len(keep) > 7
    assert len(keep) <= 7 + 4 + 6
    assert n[-1] in keep


def test_multiple_snapshots_per_day_keeps_newest_of_day():
    t = datetime(2026, 12, 21, 0, 0, 0)
    n = [retention.snap_name(t + timedelta(hours=h)) for h in (1, 5, 9)]
    keep = retention.select_keep(n, 1, 0, 0)
    assert keep == {n[-1]}


def test_prune_removes_dirs(tmp_path):
    n = names(0, 10)
    for x in n:
        (tmp_path / x).mkdir()
        (tmp_path / x / "f").write_text("x")
    (tmp_path / "not-a-snapshot").mkdir()
    removed = retention.prune(str(tmp_path), 3, 0, 0)
    assert len(removed) == 7
    assert sorted(retention.list_snapshots(str(tmp_path))) == n[-3:]
    assert (tmp_path / "not-a-snapshot").exists()
