import time

import pytest

from app.logbuf import LogBuf
from app.notify import Notifier, email_parts, telegram_text
from app.runner import Runner
from app.mounts import Mounts
from app.store import RunDB, Store
from app.validate import clean_profile, clean_source


def ctx(**kw):
    base = {"name": "Videos <x>", "mode_label": "Sync (one-way)", "route": "A:/v → B:/v", "summary": "12 file(s)",
            "files": 12, "bytes": 5 * 1024 ** 3, "deleted": 1, "started": time.time() - 3700, "ended": time.time(),
            "dry": False, "manual": False, "woke": ["NUC"], "poweroff": ["NUC"], "output_tail": "boom\nline <b>"}
    base.update(kw)
    return base


def test_email_is_html_and_escaped():
    subj, htm, txt = email_parts("error", ctx())
    assert "failed" in subj and "Videos &lt;x&gt;" in htm and "<b>" not in htm.split("Last output")[1].split("</pre>")[0]
    assert "Hosts woken" in htm and "5.0 GB" in htm and "1 h" in htm
    assert "Videos <x>" in txt


def test_telegram_text_escapes_and_summarises():
    t = telegram_text("ok", ctx())
    assert "&lt;x&gt;" in t and "12 file(s)" in t and "5.0 GB" in t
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
