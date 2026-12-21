"""Runs real rsync / rclone against local folders (requires both binaries, as in the image)."""
import os
import time

import pytest

from app.logbuf import LogBuf
from app.mounts import Mounts
from app.runner import Runner
from app.store import RunDB, Store
from app.validate import ValidationError, clean_profile, clean_source


@pytest.fixture()
def env(tmp_path):
    data = tmp_path / "data"
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    store = Store(str(data))
    log = LogBuf()
    runner = Runner(store, Mounts(store), log, RunDB(str(data)))
    sa = clean_source({"type": "local", "name": "A", "path": str(a)}, store.secrets)
    sb = clean_source({"type": "local", "name": "B", "path": str(b)}, store.secrets)
    store.put("sources", sa)
    store.put("sources", sb)

    def profile(mode, engine="rsync", **kw):
        body = {"name": f"{mode}-{engine}", "mode": mode, "engine": engine, "interval": "off",
                "src": {"source": sa["id"], "path": "/"}, "dst": {"source": sb["id"], "path": "/out"}}
        body.update(kw)
        p = clean_profile(body, {sa["id"], sb["id"]}, {"mode": "move"} if mode == "move" else None)  # move: legacy profiles only
        store.put("profiles", p)
        return p

    def run(p, dry=False):
        ok, tid = runner.start(p["id"], manual=True, dry=dry)
        assert ok, tid
        for _ in range(300):
            if not runner.is_active(p["id"]):
                break
            time.sleep(0.1)
        return db_last(p["id"])

    def db_last(pid):
        return runner.db.last(pid)

    return type("E", (), {"a": a, "b": b, "store": store, "runner": runner, "profile": staticmethod(profile), "run": staticmethod(run)})


def write(p, text="x", age_days=0):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    if age_days:
        t = time.time() - age_days * 86400
        os.utime(p, (t, t))


@pytest.mark.parametrize("engine", ["rsync", "rclone"])
def test_backup_adds_but_never_deletes(env, engine):
    write(env.a / "one.txt", "1")
    p = env.profile("backup", engine)
    assert env.run(p)["status"] == "ok"
    assert (env.b / "out/one.txt").read_text() == "1"
    (env.a / "one.txt").unlink()
    write(env.a / "two.txt", "2")
    assert env.run(p)["status"] == "ok"
    assert (env.b / "out/one.txt").exists() and (env.b / "out/two.txt").exists()


@pytest.mark.parametrize("engine", ["rsync", "rclone"])
def test_sync_first_run_is_dry_then_deletes(env, engine):
    write(env.a / "keep.txt")
    write(env.b / "out/stale.txt")
    p = env.profile("sync", engine)
    r = env.run(p)  # forced dry run
    assert r["dry"] and r["status"] == "ok"
    assert (env.b / "out/stale.txt").exists() and not (env.b / "out/keep.txt").exists()
    r = env.run(env.store.get("profiles", p["id"]))
    assert not r["dry"] and r["status"] == "ok"
    assert (env.b / "out/keep.txt").exists() and not (env.b / "out/stale.txt").exists()


def test_scheduled_run_of_unconfirmed_destructive_profile_is_skipped(env):
    p = env.profile("sync")
    ok, msg = env.runner.start(p["id"], manual=False)
    assert not ok


@pytest.mark.parametrize("engine", ["rsync", "rclone"])
def test_move_only_old_files(env, engine):
    write(env.a / "old.txt", "old", age_days=120)
    write(env.a / "sub/old2.txt", "old2", age_days=100)
    write(env.a / "new.txt", "new")
    p = env.profile("move", engine, older_than_days=90)
    env.run(p)  # dry
    assert (env.a / "old.txt").exists()
    r = env.run(env.store.get("profiles", p["id"]))
    assert r["status"] == "ok", r
    assert (env.b / "out/old.txt").read_text() == "old" and (env.b / "out/sub/old2.txt").exists()
    assert not (env.a / "old.txt").exists() and not (env.a / "sub/old2.txt").exists()
    assert (env.a / "new.txt").exists() and not (env.b / "out/new.txt").exists()


def test_snapshots_hardlink_and_prune(env):
    write(env.a / "big.bin", "data" * 1000)
    p = env.profile("snap", retention={"daily": 0, "weekly": 0, "monthly": 0})  # keep everything
    for i in range(2):
        write(env.a / f"f{i}.txt", str(i))
        assert env.run(p)["status"] == "ok"
        time.sleep(1.1)  # snapshot names have 1 s resolution
    snaps = sorted(n for n in os.listdir(env.b / "out") if not n.startswith("."))
    assert len(snaps) == 2
    s1, s2 = (env.b / "out" / n / "big.bin" for n in snaps)
    assert os.stat(s1).st_ino == os.stat(s2).st_ino  # unchanged file is hard-linked
    assert (env.b / "out" / snaps[0] / "f1.txt").exists() is False and (env.b / "out" / snaps[1] / "f1.txt").exists()
    # now enforce retention: both are on the same day, so only the newest remains
    p2 = env.store.get("profiles", p["id"])
    p2["retention"] = {"daily": 1, "weekly": 0, "monthly": 0}
    env.store.put("profiles", p2)
    time.sleep(1.1)
    assert env.run(p2)["status"] == "ok"
    left = sorted(n for n in os.listdir(env.b / "out") if not n.startswith("."))
    assert len(left) == 1 and left[0] > snaps[1]


def test_mirror_two_way(env):
    write(env.a / "from_a.txt", "A")
    write(env.b / "out/from_b.txt", "B")
    p = env.profile("mirror", "rclone", conflict="newer")
    r = env.run(p)  # forced dry run, nothing may change
    assert r["dry"] and r["status"] == "ok", r
    assert not (env.b / "out/from_a.txt").exists()
    p = env.store.get("profiles", p["id"])
    r = env.run(p)  # baseline (--resync)
    assert r["status"] == "ok", r
    assert (env.b / "out/from_a.txt").exists() and (env.a / "from_b.txt").exists()
    # deletion on one side propagates
    (env.a / "from_a.txt").unlink()
    write(env.a / "new_a.txt", "N")
    r = env.run(env.store.get("profiles", p["id"]))
    assert r["status"] == "ok", r
    assert not (env.b / "out/from_a.txt").exists() and (env.b / "out/new_a.txt").exists()


def test_snapshot_dry_run_creates_nothing(env):
    write(env.a / "x.txt")
    p = env.profile("snap")
    assert env.run(p, dry=True)["status"] == "ok"
    assert [n for n in os.listdir(env.b / "out") if not n.startswith(".")] == []


def test_validation_rejects_bad_input(env):
    sa = env.store.all("sources")[0]
    with pytest.raises(ValidationError):
        clean_profile({"name": "x", "mode": "snap", "engine": "rclone", "src": {"source": sa["id"], "path": "/a"},
                       "dst": {"source": sa["id"], "path": "/b"}}, {sa["id"]})
    with pytest.raises(ValidationError):
        clean_source({"type": "smb", "name": "n", "host": "h; rm -rf /", "share": "s"}, env.store.secrets)
    with pytest.raises(ValidationError):
        clean_source({"type": "local", "name": "n", "path": "/a/../etc"}, env.store.secrets)
