"""Mounts SMB / NFS shares inside the container on demand (reference counted)."""
import os
import subprocess
import threading


class MountError(RuntimeError):
    pass


def nfs_options(version, extra=""):
    """NFS mount options. NFSv3 needs rpc.statd for network locking, which a container does not run:
    keep locks local (nolock) unless the user chose a locking option. Backups do not need network locks."""
    opts = f"vers={version}," + (extra or "rw,hard,noatime")
    if str(version) == "3" and not any(o in ("lock", "nolock", "local_lock=all", "local_lock=flock", "local_lock=posix", "local_lock=none")
                                       or o.startswith("local_lock") for o in opts.split(",")):
        opts += ",nolock"
    return opts


class Mounts:
    def __init__(self, store, root=None):
        self.store = store
        self.root = root or os.environ.get("BO_MOUNT_ROOT", "/mnt/src")
        self.refs = {}
        self.lock = threading.Lock()

    def path_for(self, src):
        return src["path"] if src["type"] == "local" else os.path.join(self.root, src["id"])

    def in_use(self, source_id):
        with self.lock:
            return self.refs.get(source_id, 0)

    def is_mounted(self, src):
        if src["type"] == "local":
            return os.path.isdir(src["path"])
        return os.path.ismount(self.path_for(src))

    def acquire(self, src):
        mp = self.path_for(src)
        if src["type"] == "local":
            if not os.path.isdir(mp):
                raise MountError(f"Local folder {mp} does not exist (is it bind-mounted into the container?)")
            return mp
        with self.lock:
            if self.refs.get(src["id"], 0) == 0 and not os.path.ismount(mp):
                self._mount(src, mp)
            self.refs[src["id"]] = self.refs.get(src["id"], 0) + 1
        return mp

    def release(self, src):
        if src["type"] == "local":
            return
        with self.lock:
            n = self.refs.get(src["id"], 0) - 1
            if n <= 0:
                self.refs.pop(src["id"], None)
                self._umount(self.path_for(src))
            else:
                self.refs[src["id"]] = n

    # -- internals -------------------------------------------------
    def _run(self, argv):
        r = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise MountError((r.stderr or r.stdout).strip() or f"{argv[0]} exited with {r.returncode}")

    def _mount(self, src, mp):
        os.makedirs(mp, exist_ok=True)
        extra = src.get("options") or ""
        if src["type"] == "smb":
            cred_dir = "/run/bo-creds"
            os.makedirs(cred_dir, mode=0o700, exist_ok=True)
            cred = os.path.join(cred_dir, src["id"])
            fd = os.open(cred, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(f"username={src.get('username') or 'guest'}\n")
                f.write(f"password={self.store.secrets.dec(src.get('password_enc'))}\n")
                if src.get("domain"):
                    f.write(f"domain={src['domain']}\n")
            opts = f"credentials={cred},vers={src['version']},iocharset=utf8"
            if not src.get("username"):
                opts = f"guest,vers={src['version']},iocharset=utf8"
            if extra:
                opts += "," + extra
            try:
                self._run(["mount", "-t", "cifs", f"//{src['host']}/{src['share']}", mp, "-o", opts])
            finally:
                try:
                    os.remove(cred)
                except OSError:
                    pass
        else:
            self._run(["mount", "-t", "nfs", f"{src['host']}:{src['share']}", mp, "-o", nfs_options(src["version"], extra)])

    def _umount(self, mp):
        if not os.path.ismount(mp):
            return
        try:
            self._run(["umount", mp])
        except MountError:
            try:
                self._run(["umount", "-l", mp])
            except MountError:
                pass
