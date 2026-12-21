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
