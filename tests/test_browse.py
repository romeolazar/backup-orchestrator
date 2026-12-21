import os

import pytest

from app import browse
from app.validate import ValidationError


def test_list_dirs_only_dirs_sorted_and_hides_junk(tmp_path):
    for d in ("b", "A", ".hidden", "@eaDir", "#recycle"):
        (tmp_path / d).mkdir()
    (tmp_path / "file.txt").write_text("x")
    r = browse.list_dirs(str(tmp_path), "/")
    assert r["dirs"] == ["A", "b"] and r["parent"] is None and r["path"] == "/"


def test_parent_and_nested(tmp_path):
    (tmp_path / "x/y").mkdir(parents=True)
    r = browse.list_dirs(str(tmp_path), "/x")
    assert r["dirs"] == ["y"] and r["parent"] == "/"
    assert browse.list_dirs(str(tmp_path), "/x/y")["parent"] == "/x"


def test_cannot_escape_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "secret").mkdir()
    (root / "link").symlink_to(tmp_path / "secret")
    with pytest.raises(ValidationError):
        browse.list_dirs(str(root), "/../secret")
    with pytest.raises(ValidationError):
        browse.list_dirs(str(root), "/link")


def test_missing_folder(tmp_path):
    with pytest.raises(FileNotFoundError):
        browse.list_dirs(str(tmp_path), "/nope")


def test_make_dir(tmp_path):
    assert browse.make_dir(str(tmp_path), "/", "backups") == "/backups"
    assert (tmp_path / "backups").is_dir()
    for bad in ("", "a/b", "..", "."):
        with pytest.raises(ValidationError):
            browse.make_dir(str(tmp_path), "/", bad)


def test_root_browse_skips_proc():
    names = browse.list_dirs("/", "/")["dirs"]
    assert "proc" not in names and "sys" not in names


def test_parse_smb_shares():
    out = "Disk|data|Shared data\nDisk|IPC$|IPC\nPrinter|lp|x\nDisk|Backups|b\nIPC|IPC$|\n"
    assert browse.parse_smb_shares(out) == ["Backups", "data"]


def test_parse_exports():
    out = "/volume1/data      192.168.1.0/24\n/volume1/media  *\n"
    assert browse.parse_exports(out) == ["/volume1/data", "/volume1/media"]


def test_sftp_source_validation(tmp_path):
    import pytest
    from app.store import Secrets
    from app.validate import ValidationError, clean_source
    sec = Secrets(str(tmp_path))
    s = clean_source({"type": "sftp", "name": "VPS", "host": "vps.example.com", "port": "2222", "share": "/srv/backup",
                      "username": "bo", "password": "pw"}, sec)
    assert s["port"] == 2222 and s["share"] == "/srv/backup" and s["username"] == "bo" and sec.dec(s["password_enc"]) == "pw"
    key_only = clean_source({"type": "sftp", "name": "VPS", "host": "10.0.0.9", "username": "bo"}, sec)
    assert key_only["share"] == "/" and key_only["port"] == 22 and key_only["password_enc"] == ""
    with pytest.raises(ValidationError):
        clean_source({"type": "sftp", "name": "x", "host": "10.0.0.9"}, sec)           # username is required
    with pytest.raises(ValidationError):
        clean_source({"type": "sftp", "name": "x", "host": "10.0.0.9", "username": "u", "port": "70000"}, sec)


def test_sftp_is_reachable_on_its_own_port(monkeypatch):
    from app import power
    seen = []
    monkeypatch.setattr(power, "tcp_open", lambda host, port, timeout: seen.append(port) or port == 2222)
    assert power.reachable({"type": "sftp", "host": "h", "port": 2222})
    assert seen == [2222]


def test_sftp_mount_command_uses_password_on_stdin_or_the_key(tmp_path, monkeypatch):
    import os
    from app import mounts as M
    from app.store import Store
    from app.validate import clean_source
    monkeypatch.setattr(os.path, "exists", lambda p: True if p == "/dev/fuse" else os.path.lexists(p))
    store = Store(str(tmp_path))
    calls = []
    m = M.Mounts(store, str(tmp_path / "mnt"))
    monkeypatch.setattr(m, "_run", lambda argv, stdin=None: calls.append((argv, stdin)))
    pw = clean_source({"type": "sftp", "name": "A", "host": "h", "username": "u", "password": "secret"}, store.secrets)
    m._sshfs(pw, str(tmp_path / "a"), "")
    argv, stdin = calls[-1]
    assert argv[:2] == ["sshfs", "u@h:/"] and "password_stdin" in argv[-1] and stdin == "secret\n" and "secret" not in " ".join(argv)
    key = clean_source({"type": "sftp", "name": "B", "host": "h", "username": "u"}, store.secrets)
    monkeypatch.setattr(M.sshkey, "ensure", lambda: ("/k", "pub"))
    m._sshfs(key, str(tmp_path / "b"), "")
    argv, stdin = calls[-1]
    assert "IdentityFile=" in argv[-1] and "password_stdin" not in argv[-1] and stdin is None
