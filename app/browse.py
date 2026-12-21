"""Folder browsing for sources, plus discovery of SMB shares and NFS exports."""
import os
import subprocess
import threading
import time

from .validate import ValidationError, clean_path

HIDDEN_NAMES = {"@eaDir", "#recycle", "$RECYCLE.BIN", "System Volume Information", "lost+found"}
SKIP_AT_ROOT = {"proc", "sys", "dev"}


def safe_join(root, rel):
    """Resolve rel inside root. Symlinks and '..' may not lead outside."""
    rel = clean_path(rel)
    r = os.path.realpath(root)
    full = os.path.realpath(os.path.join(r, rel.strip("/")))
    if full != r and not full.startswith(r.rstrip(os.sep) + os.sep):
        raise ValidationError("Path is outside the source")
    return full, rel


def list_dirs(root, rel="/", limit=500):
    full, rel = safe_join(root, rel)
    if not os.path.isdir(full):
        raise FileNotFoundError(rel)
    names = []
    with os.scandir(full) as it:
        for e in it:
            if e.name.startswith(".") or e.name in HIDDEN_NAMES:
                continue
            if rel == "/" and os.path.realpath(root) == os.sep and e.name in SKIP_AT_ROOT:
                continue
            try:
                if e.is_dir(follow_symlinks=True):
                    names.append(e.name)
            except OSError:
                pass
    names.sort(key=str.lower)
    parent = None if rel == "/" else clean_path(os.path.dirname(rel))
    return {"path": rel, "parent": parent, "dirs": names[:limit], "truncated": len(names) > limit}


def make_dir(root, rel, name):
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValidationError("Folder name is invalid")
    full, rel = safe_join(root, rel)
    target = os.path.join(full, name)
    os.makedirs(target, exist_ok=True)
    return clean_path(os.path.join(rel, name))


# ---- discovery ----------------------------------------------------------
def parse_smb_shares(out):
    shares = []
    for line in out.splitlines():
        parts = line.strip().split("|")
        if len(parts) >= 2 and parts[0] == "Disk" and not parts[1].endswith("$"):
            shares.append(parts[1])
    return sorted(shares, key=str.lower)


def parse_exports(out):
    exports = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("/"):
            exports.append(line.split()[0])
    return sorted(set(exports))


def discover_smb(host, user, password):
    argv = ["smbclient", "-g", "-L", host, "-m", "SMB3"] + (["-U", user] if user else ["-N"])
    env = dict(os.environ, PASSWD=password or "")
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=25, env=env)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{host} did not answer in time")
    text = r.stdout + r.stderr
    shares = parse_smb_shares(r.stdout)
    if shares:
        return shares
    if "LOGON_FAILURE" in text:
        raise RuntimeError("Wrong username or password")
    if "ACCESS_DENIED" in text:
        raise RuntimeError("Access denied. This server may not allow listing shares, type the share name instead")
    if "Connection refused" in text or "UNREACHABLE" in text or "CONNECTION" in text.upper():
        raise RuntimeError(f"Cannot connect to {host}")
    raise RuntimeError(text.strip().splitlines()[-1] if text.strip() else "No shares found")


def discover_nfs(host):
    try:
        r = subprocess.run(["showmount", "-e", "--no-headers", host], capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{host} did not answer in time")
    exports = parse_exports(r.stdout)
    if exports:
        return exports
    raise RuntimeError("Could not list exports. NFSv4-only servers often do not allow it: type the path "
                       "(for NFSv4 usually '/' or the export name).")


class Browser:
    """Keeps a mounted share alive for a short time so browsing is quick."""

    def __init__(self, mounts, ttl=45):
        self.mounts, self.ttl = mounts, ttl
        self.hold = {}
        self.lock = threading.Lock()

    def mountpoint(self, src):
        with self.lock:
            h = self.hold.get(src["id"])
            if h:
                h["t"] = time.time()
                return h["mp"]
            mp = self.mounts.acquire(src)
            self.hold[src["id"]] = {"src": src, "mp": mp, "t": time.time()}
            return mp

    def drop(self, sid):
        with self.lock:
            h = self.hold.pop(sid, None)
        if h:
            try:
                self.mounts.release(h["src"])
            except Exception:  # noqa: BLE001
                pass

    def reap(self):
        now = time.time()
        with self.lock:
            for sid in [k for k, h in self.hold.items() if now - h["t"] > self.ttl]:
                h = self.hold.pop(sid)
                try:
                    self.mounts.release(h["src"])
                except Exception:  # noqa: BLE001
                    pass

    def loop(self):
        while True:
            time.sleep(10)
            self.reap()
