"""Dated tar.gz archives of a folder: scan, create (with progress), list and prune."""
import fnmatch
import hashlib
import os
import re
import tarfile
import time

CHUNK = 1024 * 1024


class Stopped(Exception):
    pass


def slug(name):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name)).strip("-._")
    return (s or "archive")[:60]


def _name_re(prefix):
    return re.compile(rf"^{re.escape(prefix)}_\d{{4}}-\d{{2}}-\d{{2}}_\d{{6}}(?:-\d+)?\.tar\.gz$")


def unique_name(dst, prefix, ts=None):
    base = f"{prefix}_{time.strftime('%Y-%m-%d_%H%M%S', time.localtime(ts or time.time()))}"
    name, n = base + ".tar.gz", 1
    while os.path.exists(os.path.join(dst, name)):
        n += 1
        name = f"{base}-{n}.tar.gz"
    return name


def list_archives(dst, prefix):
    """Archives made by this profile, oldest first."""
    rx = _name_re(prefix)
    try:
        names = [n for n in os.listdir(dst) if rx.match(n)]
    except FileNotFoundError:
        return []
    return sorted(names, key=lambda n: (os.path.getmtime(os.path.join(dst, n)), n))


def prune(dst, prefix, keep, log=None):
    """Delete the oldest archives beyond `keep` (0 keeps everything). Only files of this profile are touched."""
    if keep <= 0:
        return []
    names = list_archives(dst, prefix)
    removed = names[:-keep] if len(names) > keep else []
    for n in removed:
        os.remove(os.path.join(dst, n))
        if log:
            log(f"Removed old archive {n}")
    return removed


def excluded(rel, patterns):
    base = rel.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(base, p) or fnmatch.fnmatch(rel, p) for p in patterns)


def scan(src, patterns=()):
    """Walk `src`. Returns (entries, files, bytes, fingerprint); entries are (relpath, size, is_dir)."""
    entries, files, nbytes = [], 0, 0
    h = hashlib.sha1()
    for root, dirs, fnames in os.walk(src):
        rel_root = os.path.relpath(root, src)
        rel_root = "" if rel_root == "." else rel_root.replace(os.sep, "/")
        dirs[:] = sorted(d for d in dirs if not excluded((rel_root + "/" + d).lstrip("/"), patterns))
        for d in dirs:
            entries.append(((rel_root + "/" + d).lstrip("/"), 0, True))
        for f in sorted(fnames):
            rel = (rel_root + "/" + f).lstrip("/")
            if excluded(rel, patterns):
                continue
            try:
                st = os.lstat(os.path.join(root, f))
            except OSError:
                continue
            entries.append((rel, st.st_size, False))
            files += 1
            nbytes += st.st_size
            h.update(f"{rel}|{st.st_size}|{int(st.st_mtime)}\n".encode("utf-8", "surrogateescape"))
    return entries, files, nbytes, h.hexdigest()


class _Reader:
    """File wrapper that reports how many bytes were read and honours the stop flag."""

    def __init__(self, f, on_bytes, stop):
        self.f, self.on_bytes, self.stop = f, on_bytes, stop

    def read(self, n=-1):
        if self.stop():
            raise Stopped()
        b = self.f.read(CHUNK if n is None or n < 0 else min(n, CHUNK))
        if b:
            self.on_bytes(len(b))
        return b


def create(src, out_path, entries, on_bytes, on_file, stop, level=6):
    """Write the archive. Returns the list of paths that could not be read."""
    skipped = []
    with tarfile.open(out_path, "w:gz", compresslevel=level) as tf:
        for rel, _size, is_dir in entries:
            if stop():
                raise Stopped()
            path = os.path.join(src, rel)
            f = None
            try:
                ti = tf.gettarinfo(path, arcname=rel)
                if ti is None:  # socket, device...
                    continue
                if ti.isreg():
                    f = open(path, "rb")  # unreadable files are skipped before anything is written
            except OSError:
                skipped.append(rel)
                continue
            try:  # a failure from here on would leave a half-written entry: let it fail the whole run
                if f:
                    tf.addfile(ti, _Reader(f, on_bytes, stop))
                else:
                    tf.addfile(ti)
            finally:
                if f:
                    f.close()
            if not is_dir:
                on_file()
    return skipped
