import time

import pytest

from app.logbuf import LogBuf
from app.notify import Notifier, email_parts, log_attachment, telegram_text
from app.runner import Runner
from app.mounts import Mounts
from app.store import RunDB, Store
from app.validate import clean_profile, clean_source


def ctx(**kw):
    base = {"name": "Videos <x>", "mode_label": "Sync", "route": "A:/v → B:/v", "summary": "12 file(s)",
            "files": 12, "bytes": 5 * 1024 ** 3, "deleted": 1, "started": time.time() - 3700, "ended": time.time(),
            "dry": False, "manual": False, "woke": ["NUC"], "poweroff": ["NUC"], "output_tail": "boom\nline <b>"}
    base.update(kw)
    return base


def test_email_is_html_and_escaped():
    subj, htm, txt = email_parts("error", ctx())
    assert "failed" in subj and "Videos &lt;x&gt;" in htm and "<b>" not in htm.split("Last lines of the log")[1].split("</pre>")[0]
    assert "Hosts woken" in htm and "5.0 GB" in htm and "1 h" in htm
    assert "Videos <x>" in txt


def test_telegram_text_escapes_and_summarises():
    t = telegram_text("ok", ctx())
    assert "&lt;x&gt;" in t and "12 file(s)" in t
    assert "<pre>" in telegram_text("error", ctx())


def test_settings_roundtrip_hides_secrets(tmp_path):
    store = Store(str(tmp_path))
    n = Notifier(store, LogBuf())
    out = n.update({"telegram": {"enabled": True, "token": "123:abc", "chat_id": "42"},
                    "email": {"enabled": True, "host": "smtp.x", "password": "pw", "to": "a@b.c"},
                    "appearance": {"accent": "#12ab34"}, "events": {"start": True}})
    assert out["telegram"]["has_token"] and "token" not in out["telegram"] and out["email"]["has_password"]
    assert "pw" not in str(store.settings()) and "123:abc" not in str(store.settings())
    assert store.secrets.dec(n.cfg()["telegram"]["token_enc"]) == "123:abc"
    assert out["events"]["start"] and out["events"]["ok"] and out["appearance"]["accent"] == "#12ab34"
    n.update({"telegram": {"chat_id": "43"}})  # keeps the token when not re-sent
    assert n.public()["telegram"]["has_token"]
    with pytest.raises(ValueError):
        n.update({"appearance": {"accent": "red;}"}})


def test_run_sends_events_and_exact_progress(tmp_path):
    store = Store(str(tmp_path / "d"))
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    for i in range(3):
        (a / f"f{i}.bin").write_bytes(b"x" * 200_000)
    sent = []

    class Spy(Notifier):
        def notify(self, kind, c):
            sent.append((kind, c))

    n = Spy(store, LogBuf())
    runner = Runner(store, Mounts(store), LogBuf(), RunDB(str(tmp_path / "d")), n)
    sa = clean_source({"type": "local", "name": "A", "path": str(a)}, store.secrets)
    sb = clean_source({"type": "local", "name": "B", "path": str(b)}, store.secrets)
    store.put("sources", sa); store.put("sources", sb)
    p = clean_profile({"name": "p", "mode": "backup", "engine": "rsync", "interval": "off",
                       "src": {"source": sa["id"], "path": "/"}, "dst": {"source": sb["id"], "path": "/"}},
                      {sa["id"], sb["id"]})
    store.put("profiles", p)
    seen = {}
    orig = runner._rsync

    def spy(tr, argv):
        r = orig(tr, argv)
        seen.update(total=tr.total_bytes, files=tr.total_files, phase=tr.verb)
        return r

    runner._rsync = spy
    ok, _ = runner.start(p["id"], manual=True)
    assert ok
    for _ in range(100):
        if not runner.is_active(p["id"]):
            break
        time.sleep(0.1)
    assert seen["total"] == 600_000 and seen["files"] == 3 and seen["phase"] == "Backing up"
    assert [k for k, _ in sent][0] == "start" and sent[-1][0] == "ok"
    assert sent[-1][1]["files"] == 3
    st = sent[-1][1]["stats"]
    assert st["total_files"] == 3 and st["transferred"] == 3 and st["free"] > 0 and st["disk_total"] >= st["free"]
    assert "3 files" in telegram_text("ok", sent[-1][1]) and "free (" in telegram_text("ok", sent[-1][1])


def test_rsync_permission_errors_are_summarised(tmp_path):
    from app.runner import Transfer
    store = Store(str(tmp_path))
    runner = Runner(store, Mounts(store), LogBuf(), RunDB(str(tmp_path)))
    tr = Transfer({"name": "p", "mode": "sync", "engine": "rsync"}, False, True)
    for f in ("a", "b"):
        runner._parse(tr, f'rsync: [receiver] mkstemp "/mnt/src/dcea8fa018/videography/videos/2025/12/.{f}.mov.1BYhKB" failed: Permission denied (13)')
    status, summary, _ = runner._result(tr, "rsync", 23, "")
    assert status == "warn" and "2 file(s) failed: Permission denied" in summary
    assert "/videography/videos/2025/12" in summary and "permissions" in summary


def test_stats_show_up_in_messages():
    st = {"total_size": 3 * 1024 ** 4, "total_files": 6579, "transferred": 472, "deleted": 5, "failed": 2,
          "speed": 70e6, "free": 2 * 1024 ** 4, "disk_total": 8 * 1024 ** 4}
    t = telegram_text("ok", ctx(stats=st, dst_name="zyxel"))
    for needle in ("Source: 3.0 TB · 6,579 files", "<b>472</b> transferred · 5.0 GB", "<b>5</b> deleted", "<b>2</b> failed", "66.8 MB/s", "zyxel: 2.0 TB free (75% used)"):
        assert needle in t, needle
    _, htm, txt = email_parts("ok", ctx(stats=st, dst_name="zyxel"))
    assert "zyxel free space" in htm and "6,579 files" in htm and "6,579" in txt
    assert "Total files" not in telegram_text("ok", ctx(stats={}))


def test_rsync_stats_are_parsed(tmp_path):
    from app.runner import Transfer
    store = Store(str(tmp_path))
    runner = Runner(store, Mounts(store), LogBuf(), RunDB(str(tmp_path)))
    tr = Transfer({"name": "p", "mode": "sync", "engine": "rsync"}, False, True)
    for line in ["Number of files: 6,579 (reg: 6,266, dir: 313)", "Number of deleted files: 1,762 (reg: 1,757, dir: 5)",
                 "Number of regular files transferred: 472", "Total file size: 1,177,938,055,714 bytes",
                 "Total transferred file size: 147,079,760,556 bytes",
                 "sent 147,115,870,315 bytes  received 60,310 bytes  73,283,153.49 bytes/sec"]:
        runner._parse(tr, line)
    st = runner._stats(tr)
    assert st["total_files"] == 6266 and st["deleted"] == 1762 and st["transferred"] == 472
    assert st["total_size"] == 1177938055714 and abs(st["speed"] - 73283153.49) < 1 and tr.bytes == 147079760556


def test_dry_run_messages_say_would_and_skip_speed():
    st = {"total_files": 100, "transferred": 40, "deleted": 2, "speed": 46000.0}
    t = telegram_text("ok", ctx(stats=st, dry=True))
    assert "<b>40</b> to transfer" in t and "<b>2</b> would be deleted" in t and "5.0 GB" in t
    assert "Speed" not in t and "Transferred" not in t and "Data sent" not in t
    live = telegram_text("ok", ctx(stats=st))
    assert "<b>40</b> transferred" in live and "KB/s" in live


def test_email_attachment_rules_and_note():
    c = ctx(output="line one\nline two\n")
    assert log_attachment("ok", c, "problems") is None
    assert log_attachment("ok", c, "never") is None
    assert log_attachment("start", c, "always") is None
    name, body = log_attachment("error", c, "problems")
    assert name.startswith("videos-x-") and name.endswith(".log") and "line two" in body and "Sync" in body
    assert log_attachment("ok", c, "always")
    assert log_attachment("error", ctx(output=""), "always") is None
    _, htm, txt = email_parts("error", {**c, "attached": name})
    assert name in htm and name in txt


def test_email_has_tiles_and_free_space_bar():
    st = {"transferred": 472, "deleted": 5, "speed": 70e6, "total_size": 3 * 1024 ** 4, "total_files": 6579,
          "free": 2 * 1024 ** 4, "disk_total": 8 * 1024 ** 4}
    _, htm, _ = email_parts("ok", ctx(stats=st, dst_name="zyxel"))
    for needle in ("Transferred", "472", "Deleted", "Speed", "66.8 MB/s", "75% used", "6,579 files"):
        assert needle in htm, needle
    _, dry, _ = email_parts("ok", ctx(stats=st, dry=True))
    assert "Would transfer" in dry and "Speed" not in dry


def test_attach_setting_is_validated_and_saved(tmp_path):
    n = Notifier(Store(str(tmp_path)), LogBuf())
    assert n.public()["email"]["attach_log"] == "problems"
    assert n.update({"email": {"attach_log": "always"}})["email"]["attach_log"] == "always"
    with pytest.raises(ValueError):
        n.update({"email": {"attach_log": "sometimes"}})


def test_run_count(tmp_path):
    db = RunDB(str(tmp_path))
    for i in range(3):
        db.add("p1" if i < 2 else "p2", "n", time.time(), "ok", False, True, "s", "o")
    assert db.count() == 3 and db.count("p1") == 2


def test_command_preview_matches_modes():
    from app import commands
    base = {"name": "m", "engine": "rsync", "src": {"path": "/Music"}, "dst": {"path": "/media/music"},
            "excludes": ["#recycle", "._*"], "older_than_days": 90, "verify": True, "conflict": "newer"}
    r = commands.preview({**base, "mode": "backup"}, "UGO", "NUC")["command"]
    assert "UGO:/Music/" in r and "NUC:/media/music/" in r and "--delete" not in r and "--dry-run" not in r
    assert "'--exclude=#recycle'" in r
    s = commands.preview({**base, "mode": "sync"}, "UGO", "NUC")
    assert "--delete" in s["command"] and any("--delete" in n for n in s["notes"])
    assert "--link-dest" in commands.preview({**base, "mode": "snap"}, "UGO", "NUC")["command"]
    mv = commands.preview({**base, "mode": "move"}, "UGO", "NUC")["command"]
    assert "--remove-source-files" in mv and "--checksum" in mv
    mi = commands.preview({**base, "mode": "mirror", "engine": "rclone"}, "UGO", "NUC")["command"]
    assert mi.startswith("rclone bisync") and "--resync" in mi
    ar = commands.preview({**base, "mode": "archive", "engine": "tar"}, "UGO", "NUC")
    assert ar["command"] == "" and "tar.gz" in ar["notes"][0]
    assert "--dry-run" in commands.join(commands.rsync_argv({**base, "mode": "backup"}, "a/", "b/", True))


def test_big_output_keeps_head_and_tail(tmp_path):
    from app.store import HEAD_OUTPUT, MAX_OUTPUT, shrink_output
    small = "deleting a\n" * 1000
    assert shrink_output(small) == small
    big = "H" * 1000 + "x" * (MAX_OUTPUT + 500_000) + "TAIL"
    out = shrink_output(big)
    assert out.startswith("H" * 1000) and out.endswith("TAIL") and "omitted" in out
    assert len(out) < MAX_OUTPUT + 100
    db = RunDB(str(tmp_path))
    rid = db.add("p", "n", time.time(), "ok", True, True, "s", "deleting one\n" * 5000)
    assert db.get(rid)["output"].count("deleting one") == 5000


def test_deleted_breakdown_and_sample_in_messages():
    st = {"deleted": 617, "deleted_files": 282, "deleted_dirs": 335, "deleted_sample": ["Old Artist/Old Album/", "Old Artist/Old Album/01.mp3"]}
    c = ctx(stats=st, dry=True)
    t = telegram_text("ok", c)
    assert "<b>617</b> would be deleted (282 files, 335 folders)" in t and "Old Artist/Old Album/01.mp3" in t and "615 more" in t
    _, htm, txt = email_parts("ok", c)
    assert "282 files, 335 folders" in htm and "Old Artist/Old Album/" in htm and "Would be deleted" in htm
    assert "Old Artist" in txt
    assert "Old Artist" not in telegram_text("ok", ctx(stats={"deleted": 0}))


def test_deletions_are_counted_by_kind(tmp_path):
    from app.runner import Transfer
    store = Store(str(tmp_path))
    runner = Runner(store, Mounts(store), LogBuf(), RunDB(str(tmp_path)))
    tr = Transfer({"name": "p", "mode": "sync", "engine": "rsync"}, True, True)
    for line in ["deleting Old/Album/01.mp3", "deleting Old/Album/", "deleting Old/"]:
        runner._parse(tr, line)
    assert (tr.deleted, tr.del_files, tr.del_dirs) == (3, 1, 2)
    st = runner._stats(tr)
    assert st["deleted_files"] == 1 and st["deleted_dirs"] == 2 and st["deleted_sample"][0] == "Old/Album/01.mp3"
    tr.files = 0
    assert "3 deleted (1 files, 2 folders)" in runner._result(tr, "rsync", 0, "")[1]


def test_delete_permission_errors_need_manual_action():
    from app.runner import Transfer, Runner
    tr = Transfer({"id": "p", "name": "music", "mode": "sync", "engine": "rsync"}, False, True)
    r = Runner.__new__(Runner)
    for ln in ["rsync: [receiver] delete_file: unlink(Music/Zaz/album.nfo) failed: Permission denied (13)",
               "rsync: [receiver] delete_file: unlink(Music/Sia/album.nfo) failed: Permission denied (13)",
               "cannot delete non-empty directory: Music/Zaz",
               "IO error encountered -- skipping file deletion"]:
        Runner._parse(r, tr, ln)
    a = tr.attention()
    assert len(a) == 2 and "administrator" in a[0] and '"Music"' in a[0] and "2 item(s)" in a[0] and "skipped all deletions" in a[1]
    status, summary, _ = Runner._result(r, tr, "rsync", 23, "")
    assert status == "warn" and "needs manual action" in summary
    c = ctx(stats=Runner._stats(tr))
    assert "Needs manual action" in telegram_text("warn", c)
    assert "Needs manual action" in email_parts("warn", c)[1]


def test_vanished_files_are_named_and_smb_names_need_action():
    from app.runner import Transfer, Runner
    tr = Transfer({"id": "p", "name": "off", "mode": "sync", "engine": "rsync"}, False, True)
    r = Runner.__new__(Runner)
    Runner._parse(r, tr, 'file has vanished: "/mnt/src/abc/media/animations/D53DFX~Q"')
    status, summary, _ = Runner._result(r, tr, "rsync", 24, "")
    assert status == "warn" and "cannot be read over SMB" in summary and "media/animations/D53DFX~Q" in summary
    tr.vanished = ["media/tmp/part.file"]
    assert tr.attention() == [] and "vanished from the source" in Runner._result(r, tr, "rsync", 24, "")[1]


def test_space_alert_fires_once_per_level(tmp_path):
    from app.runner import Runner
    from app.notify import Notifier
    from app.store import Store

    class Log:
        def warn(self, *a): pass

    store = Store(str(tmp_path))
    store.data["sources"].append({"id": "s1", "name": "Tank", "type": "smb", "host": "nas", "share": "Tank"})
    sent = []
    r = Runner.__new__(Runner)
    r.store, r.log, r.notifier = store, Log(), Notifier(store, Log())
    r.notifier.notify = lambda kind, c: sent.append((kind, c))
    src = store.get("sources", "s1")
    for free in (50, 9, 8, 4, 3, 20, 9):
        r._check_space(src, 100, free)
    assert [c["summary"].split("%")[0] for _, c in sent] == ["91", "96", "91"]
    assert "is almost full" in telegram_text("space", sent[0][1]) and "Repository" in email_parts("space", sent[0][1])[1]


def test_email_banner_has_app_name_event_and_inline_logo(tmp_path, monkeypatch):
    import smtplib
    from app.notify import Notifier
    from app.store import Store
    sent = []

    class Smtp:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def ehlo(self): pass
        def send_message(self, m): sent.append(m)

    monkeypatch.setattr(smtplib, "SMTP", Smtp)
    subj, htm, txt = email_parts("ok", ctx(dry=True))
    assert "Backup Orchestrator</div>" in htm and "Finished successfully · dry run" in htm and 'src="cid:bo-logo"' in htm
    Notifier(Store(str(tmp_path)), None).send_email({"host": "h", "to": "a@example.com", "security": "none"}, subj, htm, txt, ("run.log", "x"))
    images = [p for p in sent[0].walk() if p.get_content_type() == "image/png"]
    assert len(images) == 1 and images[0]["Content-ID"] == "<bo-logo>" and len(images[0].get_content()) > 500


def test_old_neutral_bars_setting_turns_into_traffic_bars(tmp_path):
    from app.notify import Notifier
    from app.store import Store
    st = Store(str(tmp_path))
    st.set_settings({"appearance": {"accent": "blue", "neutral_title": True, "neutral_bars": True}})
    assert Notifier(st, None).cfg()["appearance"] == {"accent": "blue", "traffic_bars": True}
