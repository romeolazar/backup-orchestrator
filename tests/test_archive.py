import os
import tarfile
import time

import pytest

from app import archive
from app.logbuf import LogBuf
from app.mounts import Mounts
from app.runner import Runner
from app.store import RunDB, Store
from app.validate import ValidationError, clean_profile, clean_source


def make_tree(root):
    (root / "etc/conf.d").mkdir(parents=True)
    (root / "etc/app.conf").write_text("a=1\n")
    (root / "etc/conf.d/x.conf").write_text("x=2\n")
    (root / "etc/secret.tmp").write_text("junk")
    (root / "empty").mkdir()


def test_scan_excludes_and_fingerprint(tmp_path):
    make_tree(tmp_path)
    entries, files, nbytes, fp = archive.scan(str(tmp_path), ["*.tmp"])
    names = [e[0] for e in entries]
    assert "etc/secret.tmp" not in names and "empty" in names and files == 2 and nbytes == 8
    (tmp_path / "etc/app.conf").write_text("a=1000\n")
    assert archive.scan(str(tmp_path), ["*.tmp"])[3] != fp


def test_create_roundtrip_and_progress(tmp_path):
    src, out = tmp_path / "src", tmp_path / "x.tar.gz"
    src.mkdir()
    make_tree(src)
    entries, files, nbytes, _ = archive.scan(str(src), [])
    seen = {"bytes": 0, "files": 0}
    skipped = archive.create(str(src), str(out), entries, lambda n: seen.__setitem__("bytes", seen["bytes"] + n),
                             lambda: seen.__setitem__("files", seen["files"] + 1), lambda: False)
    assert skipped == [] and seen == {"bytes": nbytes, "files": files}
    with tarfile.open(out) as tf:
        assert "etc/app.conf" in tf.getnames() and "empty" in tf.getnames()
        assert tf.extractfile("etc/conf.d/x.conf").read() == b"x=2\n"


def test_stop_flag_aborts(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a").write_text("a")
    entries = archive.scan(str(src))[0]
    with pytest.raises(archive.Stopped):
        archive.create(str(src), str(tmp_path / "o.tar.gz"), entries, lambda n: None, lambda: None, lambda: True)


def test_names_and_prune_only_touch_own_archives(tmp_path):
    dst = tmp_path
    for i, n in enumerate(["cfg_2026-01-01_030000.tar.gz", "cfg_2026-01-02_030000.tar.gz", "cfg_2026-01-03_030000.tar.gz"]):
        (dst / n).write_bytes(b"x")
        os.utime(dst / n, (1000 + i, 1000 + i))
    (dst / "other_2026-01-01_030000.tar.gz").write_bytes(b"x")
    (dst / "cfg_notes.txt").write_text("keep me")
    assert archive.prune(str(dst), "cfg", 2) == ["cfg_2026-01-01_030000.tar.gz"]
    assert archive.prune(str(dst), "cfg", 0) == []
    assert (dst / "other_2026-01-01_030000.tar.gz").exists() and (dst / "cfg_notes.txt").exists()
    a = archive.unique_name(str(dst), "cfg", ts=time.mktime((2026, 1, 3, 3, 0, 0, 0, 0, -1)))
    assert a == "cfg_2026-01-03_030000-2.tar.gz"
    assert archive.slug("My config / files!") == "My-config-files"


@pytest.fixture()
def env(tmp_path):
    store = Store(str(tmp_path / "d"))
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    make_tree(src)
    runner = Runner(store, Mounts(store), LogBuf(), RunDB(str(tmp_path / "d")))
    sa = clean_source({"type": "local", "name": "A", "path": str(src)}, store.secrets)
    sb = clean_source({"type": "local", "name": "B", "path": str(dst)}, store.secrets)
    store.put("sources", sa)
    store.put("sources", sb)

    def profile(**kw):
        body = {"name": "Config files", "mode": "archive", "interval": "off", "keep": 2,
                "src": {"source": sa["id"], "path": "/etc"}, "dst": {"source": sb["id"], "path": "/arch"}, **kw}
        p = clean_profile(body, {sa["id"], sb["id"]})
        store.put("profiles", p)
        return p

    def run(p, dry=False):
        ok, tid = runner.start(p["id"], manual=True, dry=dry)
        assert ok, tid
        for _ in range(200):
            if not runner.is_active(p["id"]):
                break
            time.sleep(0.1)
        return runner.db.last(p["id"])

    return type("E", (), {"dst": dst, "src": src, "store": store, "profile": staticmethod(profile), "run": staticmethod(run)})


def test_archive_profile_end_to_end(env):
    p = env.profile(excludes=["*.tmp"])
    assert p["engine"] == "tar" and p["prefix"] == "Config-files"
    dry = env.run(p, dry=True)
    assert dry["status"] == "ok" and "would be archived" in dry["summary"] and not list((env.dst / "arch").glob("*"))
    r = env.run(p)
    assert r["status"] == "ok", r
    made = sorted(os.listdir(env.dst / "arch"))
    assert len(made) == 1 and made[0].startswith("Config-files_") and made[0].endswith(".tar.gz")
    with tarfile.open(env.dst / "arch" / made[0]) as tf:
        assert "app.conf" in tf.getnames() and not any(n.endswith(".tmp") for n in tf.getnames())
    # nothing changed: skipped
    again = env.run(p)
    assert "No changes" in again["summary"] and len(os.listdir(env.dst / "arch")) == 1
    # changed: new archive; keep=2 means a third run prunes the oldest
    for i in range(2):
        (env.src / "etc/app.conf").write_text(f"a={i}\n" * 3)
        time.sleep(1.1)
        env.run(p)
    left = os.listdir(env.dst / "arch")
    assert len(left) == 2 and not any(n.startswith(".partial") for n in left)


def test_archive_validation(env):
    sid = env.store.all("sources")[0]["id"]
    ids = {s["id"] for s in env.store.all("sources")}
    base = {"name": "x", "mode": "archive", "interval": "off"}
    with pytest.raises(ValidationError):
        clean_profile({**base, "src": {"source": sid, "path": "/etc"}, "dst": {"source": sid, "path": "/etc/backups"}}, ids)
    with pytest.raises(ValidationError):
        clean_profile({**base, "mode": "move", "src": {"source": ids and sid, "path": "/a"}, "dst": {"source": sid, "path": "/b"}}, ids)
