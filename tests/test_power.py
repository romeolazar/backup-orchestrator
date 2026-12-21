"""Wake-on-LAN -> job -> power-off flow with the network and mounts faked."""
import os
import time

from app import power
from app.logbuf import LogBuf
from app.mounts import Mounts
from app.runner import Runner
from app.store import RunDB, Store
from app.validate import clean_profile, clean_source


def test_magic_packet():
    pkt = power.magic_packet("00:11:32:A4:5C:19")
    assert len(pkt) == 102 and pkt[:6] == b"\xff" * 6 and pkt[6:12] == bytes.fromhex("001132A45C19")


def build(tmp_path, monkeypatch, host_up):
    store = Store(str(tmp_path / "data"))
    runner = Runner(store, Mounts(store), LogBuf(), RunDB(str(tmp_path / "data")))
    local = tmp_path / "local"
    (local).mkdir()
    (local / "f.txt").write_text("x")
    fake_share = tmp_path / "share"
    fake_share.mkdir()
    marker = tmp_path / "poweroff.marker"
    sa = clean_source({"type": "local", "name": "A", "path": str(local)}, store.secrets)
    sc = clean_source({"type": "smb", "name": "C", "host": "nas-c", "share": "cold", "username": "u", "password": "p",
                       "wol": {"enabled": True, "mac": "00:11:32:a4:5c:19", "delay": 0, "timeout": 30},
                       "poweroff": {"enabled": True, "command": f"touch {marker}"}}, store.secrets)
    store.put("sources", sa)
    store.put("sources", sc)
    state = {"up": host_up, "wol": 0}
    monkeypatch.setattr(power, "reachable", lambda s, timeout=2.0: True if s["type"] == "local" else state["up"])
    monkeypatch.setattr(power, "send_wol", lambda mac, bc="255.255.255.255", port=9: (state.update(up=True, wol=state["wol"] + 1)))
    monkeypatch.setattr(power, "wait_for", lambda s, timeout, stop=lambda: False, up=True, interval=3.0: state["up"] == up or (state.update(up=False) or True))
    monkeypatch.setattr(runner.mounts, "acquire", lambda s: str(fake_share) if s["type"] != "local" else s["path"])
    monkeypatch.setattr(runner.mounts, "release", lambda s: None)
    p = clean_profile({"name": "cold", "mode": "backup", "interval": "off", "src": {"source": sa["id"], "path": "/"},
                       "dst": {"source": sc["id"], "path": "/cold"}}, {sa["id"], sc["id"]})
    store.put("profiles", p)
    return runner, p, state, marker, fake_share


def finish(runner, p):
    ok, _ = runner.start(p["id"], manual=True)
    assert ok
    for _ in range(100):
        if not runner.is_active(p["id"]):
            break
        time.sleep(0.1)
    return runner.db.last(p["id"])


def test_standby_host_is_woken_used_and_powered_off(tmp_path, monkeypatch):
    runner, p, state, marker, share = build(tmp_path, monkeypatch, host_up=False)
    r = finish(runner, p)
    assert r["status"] == "ok", r
    assert state["wol"] == 1 and (share / "cold/f.txt").exists()
    assert marker.exists()  # powered off because the job woke it


def test_running_host_is_used_without_waking_and_still_powered_off(tmp_path, monkeypatch):
    runner, p, state, marker, share = build(tmp_path, monkeypatch, host_up=True)
    r = finish(runner, p)
    assert r["status"] == "ok", r
    assert state["wol"] == 0 and marker.exists()  # not woken, but the power-off switch is on


def test_power_off_switch_off_leaves_host_running(tmp_path, monkeypatch):
    runner, p, state, marker, share = build(tmp_path, monkeypatch, host_up=True)
    for s in runner.store.all("sources"):
        if s.get("poweroff", {}).get("enabled"):
            s["poweroff"]["enabled"] = False
            runner.store.put("sources", s)
    r = finish(runner, p)
    assert r["status"] == "ok", r
    assert not marker.exists()


def test_poweroff_password_goes_through_env_not_the_command():
    src = {"poweroff": {"command": "printf %s \"$SSHPASS\""}}
    assert power.run_poweroff(src, password="s3cret") == (0, "s3cret")
    assert power.run_poweroff(src) == (0, "")


def test_poweroff_password_is_stored_encrypted_and_hidden(tmp_path):
    from app.store import Secrets
    from app.validate import clean_source
    sec = Secrets(str(tmp_path))
    s = clean_source({"type": "nfs", "name": "Z", "host": "10.0.0.2", "share": "/bkp",
                      "poweroff": {"enabled": True, "command": "sshpass -e ssh root@10.0.0.2 poweroff", "password": "pw1"}}, sec)
    assert "pw1" not in str(s) and sec.dec(s["poweroff"]["password_enc"]) == "pw1"
    kept = clean_source({"type": "nfs", "name": "Z", "host": "10.0.0.2", "share": "/bkp",
                         "poweroff": {"enabled": True, "command": "x"}}, sec, s)
    assert kept["poweroff"]["password_enc"] == s["poweroff"]["password_enc"]


def test_nfs3_gets_nolock_by_default():
    from app.mounts import nfs_options
    assert nfs_options("3") == "vers=3,rw,hard,noatime,nolock"
    assert nfs_options("3", "rw,soft") == "vers=3,rw,soft,nolock"
    assert nfs_options("3", "rw,nolock") == "vers=3,rw,nolock"
    assert nfs_options("3", "rw,lock") == "vers=3,rw,lock"
    assert nfs_options("4.2") == "vers=4.2,rw,hard,noatime"


def test_same_machine_by_host_or_group():
    from app.runner import same_machine
    a = {"id": "1", "type": "smb", "host": "192.168.11.10", "group": "NUC"}
    b = {"id": "2", "type": "smb", "host": "nuc.hmsc.ro", "group": "NUC"}
    c = {"id": "3", "type": "smb", "host": "192.168.11.10", "group": ""}
    d = {"id": "4", "type": "nfs", "host": "192.168.11.4", "group": ""}
    loc = {"id": "5", "type": "local", "path": "/x"}
    assert same_machine(a, b) and same_machine(a, c) and not same_machine(a, d) and not same_machine(a, loc)
    assert not same_machine(a, None)


def test_group_is_saved_and_credentials_can_be_copied(tmp_path):
    from app.store import Secrets
    from app.validate import clean_source
    sec = Secrets(str(tmp_path))
    one = clean_source({"type": "smb", "name": "Tank", "host": "10.0.0.5", "share": "Tank", "username": "u", "password": "pw",
                        "group": " NUC "}, sec)
    assert one["group"] == "NUC"
    two = clean_source({"type": "smb", "name": "Data", "host": "10.0.0.5", "share": "Data", "username": "u", "group": "NUC"},
                       sec, {"password_enc": one["password_enc"]})
    assert sec.dec(two["password_enc"]) == "pw" and two["id"] != one["id"]


def test_host_stays_on_while_another_share_of_it_is_in_use(tmp_path, monkeypatch):
    runner, p, state, marker, share = build(tmp_path, monkeypatch, host_up=True)
    sc = [s for s in runner.store.all("sources") if s["type"] == "smb"][0]
    twin = clean_source({"type": "smb", "name": "C2", "host": sc["host"], "share": "other", "username": "u", "password": "p"}, runner.store.secrets)
    runner.store.put("sources", twin)

    class Fake:  # another running job that uses the second share of the same host
        sources = {twin["id"]}
        profile = {"id": "other-job"}
    runner.active["x"] = Fake()
    r = finish(runner, p)
    assert r["status"] == "ok", r
    assert not marker.exists()  # left running: the same machine is still in use
