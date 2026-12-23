"""Runs profiles: wake hosts, mount shares, call rsync/rclone, prune snapshots, power off."""
import fnmatch
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from collections import deque

from . import __version__, archive, commands, power, retention, schedule
from .notify import human_bytes
from .mounts import MountError
from .validate import DESTRUCTIVE, SEMANTIC, interval_minutes

RSYNC_ERR = re.compile(r'^rsync: (?:\[\w+\] )?\w+ "(.*)" failed: (.+?) \(\d+\)\s*$')
RSYNC_ERR2 = re.compile(r'^rsync: (?:\[\w+\] )?.*?"(.*)": (.+?) \(\d+\)\s*$')
DEL_ERR = re.compile(r"^rsync: (?:\[\w+\] )?delete_\w+: \w+\((.*)\) failed: (.+?) \(\d+\)\s*$")
DEL_NOTEMPTY = re.compile(r"^(?:rsync: )?(?:\[\w+\] )?cannot delete non-empty directory: (.*)$")
DEL_SKIPPED = "IO error encountered -- skipping file deletion"
VANISHED = re.compile(r'^file has vanished: "(.*)"\s*$')
SMB_MANGLED = re.compile(r"^[A-Z0-9_]{1,6}~[A-Z0-9](\.[A-Z0-9_]{1,3})?$")  # Samba's stand-in for a name SMB cannot express
RSYNC_PROG = re.compile(r"^\s*([\d,]+)\s+(\d+)%\s+(\S+/s)\s+(\d+:\d+:\d+)")
RCLONE_PROG = re.compile(r"([\d.]+\s*\S+) / ([\d.]+\s*\S+),\s*(\d+)%,\s*([\d.]+\s*\S+/s),\s*ETA\s*(\S+)")
RCLONE_FILE = re.compile(r"INFO\s+:\s+(.+?): (Copied|Moved|Deleted|Updated|Renamed)\b")
RS_FILES = re.compile(r"Number of regular files transferred:\s*([\d,]+)")
RS_SIZE = re.compile(r"Total transferred file size:\s*([\d,]+)")
RS_TOTALF = re.compile(r"^Number of files:\s*([\d,]+)(?: \(reg: ([\d,]+))?")
RS_TOTALSZ = re.compile(r"^Total file size:\s*([\d,]+) bytes")
RS_SENT = re.compile(r"^sent ([\d,]+) bytes\s+received ([\d,]+) bytes\s+([\d,.]+) bytes/sec")
RS_DEL = re.compile(r"^Number of deleted files:\s*([\d,]+)")
RS_SKIP = ("Number of", "Total ", "sent ", "total size", "File list", "Literal", "Matched", "Last ", "building file")


VERBS = {"backup": "Backing up", "snap": "Creating snapshot", "sync": "Syncing", "mirror": "Mirroring", "move": "Moving", "archive": "Archiving"}
MODE_LABEL = {"backup": "Incremental", "snap": "Snapshot", "sync": "Sync",
              "mirror": "Mirror", "move": "Move old files", "archive": "Archive (tar.gz)"}
PRESCAN = os.environ.get("BO_PRESCAN", "1") != "0"


class RunError(RuntimeError):
    pass


def fmt_eta(sec):
    sec = int(sec)
    if sec >= 3600:
        return f"{sec // 3600} h {sec % 3600 // 60} min"
    if sec >= 60:
        return f"{sec // 60} min {sec % 60} s"
    return f"{sec} s"


def human(n):
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


class Transfer:
    def __init__(self, profile, dry, manual):
        self.id = uuid.uuid4().hex[:8]
        self.profile = profile
        self.dry = dry
        self.manual = manual
        self.phase = "Queued"
        self.pct = None
        self.file = ""
        self.speed = ""
        self.eta = ""
        self.done = ""
        self.started = time.time()
        self.proc = None
        self.stopped = False
        self.sources = set()
        self.files = 0
        self.deleted = 0
        self.del_files = 0
        self.del_dirs = 0
        self.del_names = []   # first few deletions, for the notification
        self.bytes = 0
        # exact progress (rsync): totals come from a scan before the copy starts
        self.total_bytes = None
        self.total_files = None
        self.done_prev = 0
        self.cur = 0
        self.files_done = 0
        self.bps = 0.0
        self.samples = deque()
        self.t0 = None
        self.stats = {}       # totals reported by the engine (rsync --stats) or computed (archive)
        self.free = None      # (free, total) bytes on the destination after the run
        self.errs = {}        # reason -> count (files rsync could not read or write)
        self.err_first = ""   # first affected folder, relative to its mount
        self.del_errs = {}    # reason -> count (items rsync could not delete on the destination)
        self.del_tops = []    # top-level folders (relative to the destination) holding such items
        self.notempty = 0     # directories that could not be removed because they still hold something
        self.del_skipped = False  # rsync gave up deleting altogether after an I/O error
        self.vanished = []    # source paths listed by rsync and gone when it tried to read them
        self.open_file = False
        self.verb = VERBS.get(profile["mode"], "Copying") + (" (dry run)" if dry else "")

    def attention(self):
        """Problems that will not go away by themselves and need a person: [text, ...]."""
        out = []
        n = sum(self.del_errs.values()) or self.notempty
        if n:
            top = max(self.del_errs, key=self.del_errs.get) if self.del_errs else "directory not empty"
            msg = f"{n:,} item(s) could not be deleted on the destination ({top})"
            if self.del_tops:
                msg += " in " + ", ".join(f'"{t}"' for t in self.del_tops[:3])
            if "ermission" in top or "not permitted" in top:
                msg += ". Delete them there as an administrator (for example sudo rm -rf) or fix their owner and permissions"
            out.append(msg)
        bad = [v for v in self.vanished if any(SMB_MANGLED.match(part) for part in v.split("/"))]
        if bad:
            out.append(f"{len(bad):,} item(s) on the source cannot be read over SMB (for example \"{bad[0]}\"): the real name "
                       "has characters SMB does not allow, such as : ? * < > | \" or a trailing space or dot. "
                       "Rename it on the server, or connect that repository with SFTP or NFS")
        if self.del_skipped:
            out.append("rsync skipped all deletions because of errors earlier in the run. Fix those errors and run the profile again")
        return out

    def public(self, route):
        p = self.profile
        return {"id": self.id, "profile_id": p["id"], "name": p["name"], "mode": p["mode"], "engine": p["engine"],
                "route": route, "dry": self.dry, "phase": self.phase, "pct": self.pct, "file": self.file,
                "speed": self.speed, "eta": self.eta, "done": self.done, "started": self.started,
                "files_done": self.files_done, "total_files": self.total_files, "total_bytes": self.total_bytes}


def same_machine(a, b):
    """Two repositories on one host (same address, or the same group) share its power state."""
    if not a or not b or a["type"] == "local" or b["type"] == "local":
        return False
    if a["id"] == b["id"] or a.get("host", "").lower() == b.get("host", "").lower():
        return True
    return bool(a.get("group")) and a.get("group") == b.get("group")


class Runner:
    def __init__(self, store, mounts, logbuf, db, notifier=None):
        self.store, self.mounts, self.log, self.db, self.notifier = store, mounts, logbuf, db, notifier
        self.active = {}
        self.lock = threading.Lock()
        self.sem = threading.Semaphore(int(os.environ.get("BO_MAX_PARALLEL", "2")))
        self.waking = set()
        self.env = dict(os.environ)
        cache = os.path.join(store.dir, "cache")
        cfgdir = os.path.join(store.dir, "rclone")
        os.makedirs(cache, exist_ok=True)
        os.makedirs(cfgdir, exist_ok=True)
        self.env["XDG_CACHE_HOME"] = cache
        self.env["RCLONE_CONFIG"] = os.path.join(cfgdir, "rclone.conf")

    # ---- public API ------------------------------------------------
    def is_active(self, pid):
        with self.lock:
            return any(t.profile["id"] == pid for t in self.active.values())

    def transfers(self):
        with self.lock:
            ts = list(self.active.values())
        return [t.public(self.route(t.profile)) for t in ts]

    def route(self, p):
        a = self.store.get("sources", p["src"]["source"])
        b = self.store.get("sources", p["dst"]["source"])
        arrow = "⇄" if p["mode"] == "mirror" else "→"
        return f"{a['name'] if a else '?'}:{p['src']['path']} {arrow} {b['name'] if b else '?'}:{p['dst']['path']}"

    def needs_dry_run(self, p):
        return p["mode"] in DESTRUCTIVE and not p.get("runtime", {}).get("confirmed")

    def start(self, pid, manual=True, dry=False):
        p = self.store.get("profiles", pid)
        if not p:
            return False, "Profile not found"
        if self.is_active(pid):
            return False, "Profile is already running"
        if self.needs_dry_run(p):
            if not manual:
                self.log.warn("Scheduled run skipped: this profile deletes files, run a dry run first and review it.", p["name"])
                return False, "dry run required"
            if not dry:
                self.log.warn("First run of a profile that deletes files is always a dry run.", p["name"])
                dry = True
        tr = Transfer(p, dry, manual)
        with self.lock:
            self.active[tr.id] = tr
        threading.Thread(target=self._run, args=(tr,), daemon=True, name=f"run-{p['name']}").start()
        return True, tr.id

    def stop(self, tid):
        with self.lock:
            tr = self.active.get(tid)
        if not tr:
            return False
        tr.stopped = True
        proc = tr.proc
        if proc and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        return True

    # ---- notifications ---------------------------------------------
    def _notify(self, kind, tr, status="", summary="", output="", woke=(), off=()):
        if not self.notifier or not tr.profile.get("notify", True):
            return
        self.notifier.notify(kind, {
            "name": tr.profile["name"], "mode_label": MODE_LABEL.get(tr.profile["mode"], tr.profile["mode"]),
            "route": self.route(tr.profile), "summary": summary, "status": status, "started": tr.started,
            "ended": time.time(), "files": tr.files, "bytes": tr.bytes, "deleted": tr.deleted, "dry": tr.dry,
            "manual": tr.manual, "woke": list(woke), "poweroff": list(off), "output_tail": "\n".join(output.splitlines()[-20:]),
            "stats": self._stats(tr), "output": output, "version": f"v{__version__}", "dst_name": (self.store.get("sources", tr.profile["dst"]["source"]) or {}).get("name", "")})

    @staticmethod
    def _stats(tr):
        st = dict(tr.stats)
        st.setdefault("transferred", tr.files)
        st["deleted"] = max(st.get("deleted", 0), tr.deleted)
        if tr.del_dirs:
            st["deleted_files"], st["deleted_dirs"] = tr.del_files, tr.del_dirs
        if tr.del_names:
            st["deleted_sample"] = list(tr.del_names)
        st["failed"] = sum(tr.errs.values())
        if tr.attention():
            st["attention"] = tr.attention()
        if tr.free:
            st["free"], st["disk_total"] = tr.free
        return st

    # ---- run -------------------------------------------------------
    def _src(self, sid):
        s = self.store.get("sources", sid)
        if not s:
            raise RunError("A source used by this profile no longer exists")
        return s

    def _run(self, tr):
        p = tr.profile
        name = p["name"]
        status, summary, output = "error", "", ""
        woke, acquired, used = [], [], []
        got_slot = False
        try:
            tr.phase = "Queued"
            while not self.sem.acquire(timeout=1):
                if tr.stopped:
                    raise RunError("Stopped while queued")
            got_slot = True
            self.log.info(f"Started{' (dry run)' if tr.dry else ''}{'' if tr.manual else ' by schedule'}: {self.route(p)}", name)
            self._notify("start", tr)
            src, dst = self._src(p["src"]["source"]), self._src(p["dst"]["source"])
            tr.sources = {src["id"], dst["id"]}
            used = list({src["id"]: src, dst["id"]: dst}.values())
            for s in {src["id"]: src, dst["id"]: dst}.values():
                if self._ensure_awake(tr, s):
                    woke.append(s)
                    self._notify("woke", tr, woke=[s["name"]])
            tr.phase = "Mounting"
            mp = {}
            for s in {src["id"]: src, dst["id"]: dst}.values():
                mp[s["id"]] = self.mounts.acquire(s)
                acquired.append(s)
                self._record_usage(s, mp[s["id"]])
                if s["type"] != "local":
                    self.log.info(f"Mounted {s['name']} ({s['type'].upper()})", name)
            src_dir = os.path.join(mp[src["id"]], p["src"]["path"].strip("/"))
            dst_dir = os.path.join(mp[dst["id"]], p["dst"]["path"].strip("/"))
            if not os.path.isdir(src_dir):
                raise RunError(f"Source folder does not exist: {p['src']['path']} on {src['name']}")
            os.makedirs(dst_dir, exist_ok=True)
            status, summary, output = self._execute(tr, src_dir, dst_dir)
            self._record_usage(dst, mp[dst["id"]])
            try:
                du = shutil.disk_usage(dst_dir)
                tr.free = (du.free, du.total)
            except OSError:
                pass
        except (RunError, MountError) as e:
            status, summary = ("stopped" if tr.stopped else "error"), str(e)
            self.log.error(summary, name)
        except Exception as e:  # noqa: BLE001
            status, summary = "error", f"Unexpected error: {e}"
            self.log.error(summary, name)
        finally:
            for s in acquired:
                try:
                    self.mounts.release(s)
                except Exception as e:  # noqa: BLE001
                    self.log.warn(f"Unmount of {s['name']} failed: {e}", name)
            self._finish(tr, status, summary, output, woke, used)
            if got_slot:
                self.sem.release()

    def _ensure_awake(self, tr, s):
        """Wake the host if needed. Returns True if this job woke it."""
        if s["type"] == "local" or power.reachable(s):
            return False
        name = tr.profile["name"]
        w = s.get("wol", {})
        if not w.get("enabled"):
            raise RunError(f"{s['name']} is not reachable and Wake-on-LAN is not configured")
        tr.phase = f"Waking {s['name']}"
        power.send_wol(w["mac"], w.get("broadcast") or "255.255.255.255")
        self.log.info(f"{s['name']}: Wake-on-LAN packet sent to {w['mac']}", name)
        self.waking.add(s["id"])
        t0 = time.time()
        try:
            ok = power.wait_for(s, w.get("timeout", 300), stop=lambda: tr.stopped)
        finally:
            self.waking.discard(s["id"])
        if tr.stopped:
            raise RunError("Stopped while waiting for host")
        if not ok:
            raise RunError(f"{s['name']} did not come up within {w.get('timeout', 300)} s")
        self.log.info(f"{s['name']}: host answered after {int(time.time() - t0)} s", name)
        delay = int(w.get("delay", 10))
        if delay:
            tr.phase = f"Waiting for {s['name']} services"
            for _ in range(delay):
                if tr.stopped:
                    raise RunError("Stopped while waiting for host")
                time.sleep(1)
        return True

    def _record_usage(self, s, path):
        try:
            u = shutil.disk_usage(path)
        except OSError:
            return
        self.store.patch_runtime("sources", s["id"], usage={"total": u.total, "used": u.used, "free": u.free, "at": time.time()})
        self._check_space(s, u.total, u.free)

    def _check_space(self, s, total, free):
        """Alert once when a repository crosses the threshold, and once more at 95%; re-arm when it drops below."""
        if not self.notifier or not total:
            return
        limit = self.notifier.cfg()["space_alert"]
        used = 100 * (total - free) / total
        level = 0 if not limit or used < limit else 2 if used >= max(95, limit) else 1
        cur = self.store.get("sources", s["id"]) or {}
        before = cur.get("runtime", {}).get("space_level", 0)
        if level == before:
            return
        self.store.patch_runtime("sources", s["id"], space_level=level)
        if level < before:
            return
        text = f"{used:.0f}% used, {human_bytes(free)} free of {human_bytes(total)} (alert above {limit}%)"
        self.log.warn(f"{s['name']} is almost full: {text}")
        where = s.get("path") if s["type"] == "local" else f"{s.get('host', '')}:{s.get('share', '')}"
        self.notifier.notify("space", {"name": s["name"], "mode_label": "Repository", "route": where or "",
                                       "summary": text, "started": time.time(), "dry": False})

    def _finish(self, tr, status, summary, output, woke, used=()):
        p = tr.profile
        name = p["name"]
        # Waking and powering off are independent: a host is woken only if it is down, and powered off after
        # the job whenever its power-off switch is on, however it got started. A host that another running
        # job still needs is left alone.
        off = []
        for s in used or woke:
            if not s.get("poweroff", {}).get("enabled"):
                continue
            if power.reachable(s) is False:
                self.log.info(f"{s['name']}: already off, nothing to power off", name)
                continue
            with self.lock:
                others = [i for o in self.active.values() if o is not tr for i in o.sources]
            busy = any(same_machine(s, self.store.get("sources", i)) for i in others)
            if busy:
                self.log.info(f"{s['name']}: left running, another job is still using it", name)
                continue
            tr.phase = f"Powering off {s['name']}"
            try:
                rc, out = power.run_poweroff(s, password=self.store.secrets.dec(s["poweroff"].get("password_enc")))
                if rc != 0:
                    self.log.error(f"{s['name']}: shutdown command failed: {out[:200]}", name)
                    continue
                self.log.info(f"{s['name']}: shutdown command sent", name)
                if power.wait_for(s, 180, up=False):
                    self.log.info(f"{s['name']}: powered off", name)
                    off.append(s["name"])
                else:
                    self.log.warn(f"{s['name']}: still reachable 3 minutes after shutdown", name)
            except Exception as e:  # noqa: BLE001
                self.log.error(f"{s['name']}: shutdown failed: {e}", name)
        rt = {}
        if status == "ok" and tr.dry and p["mode"] in DESTRUCTIVE:
            rt["confirmed"] = True
            self.log.info("Dry run finished. Review the output, then run the profile for real.", name)
        if status == "ok" and p["mode"] == "mirror" and not tr.dry:
            rt["bisync_init"] = True
        rt["next_run"] = schedule.next_after(p, time.time()) if p.get("enabled", True) else None
        if self.store.get("profiles", p["id"]):
            self.store.patch_runtime("profiles", p["id"], **rt)
        for note in tr.attention():
            self.log.warn("Needs manual action: " + note, name)
        level = {"ok": "info", "warn": "warn"}.get(status, "error")
        getattr(self.log, level)(f"Finished ({status}): {summary}", name)
        self.db.add(p["id"], name, tr.started, status, tr.dry, tr.manual, summary, output)
        with self.lock:
            self.active.pop(tr.id, None)
        kind = {"ok": "ok", "warn": "warn", "stopped": "stopped"}.get(status, "error")
        self._notify(kind, tr, status, summary, output, woke=[s["name"] for s in woke], off=off)
        if off:
            self._notify("poweroff", tr, off=off)

    # ---- engines ---------------------------------------------------
    RS_BASE = commands.RS_BASE

    def _execute(self, tr, src_dir, dst_dir):
        p, dry = tr.profile, tr.dry
        mode, engine = p["mode"], p["engine"]
        s = src_dir.rstrip("/") + "/"
        d = dst_dir.rstrip("/") + "/"
        ex = p.get("excludes", [])
        tr.phase = tr.verb

        if mode == "snap":
            return self._snap(tr, s, dst_dir, ex)
        if mode == "archive":
            return self._archive(tr, src_dir, dst_dir, ex)

        if engine == "rsync":
            lst = None
            if mode == "move":
                files = self._old_files(src_dir, int(p["older_than_days"]), ex)
                if not files:
                    return "ok", f"No files older than {p['older_than_days']} days", ""
                lst = os.path.join(self.store.dir, f"move-{tr.id}.lst")
                with open(lst, "w", encoding="utf-8", errors="surrogateescape") as f:
                    f.write("\n".join(files) + "\n")
            argv = commands.rsync_argv(p, s, d, dry, lst)
            self.log.info("Command: " + commands.join(argv), p["name"])
            rc, out = self._rsync(tr, argv)
            return self._result(tr, engine, rc, out)
        else:
            argv = commands.rclone_argv(p, s, d, dry)
            self.log.info("Command: " + commands.join(argv), p["name"])
        rc, out = self._exec(tr, argv)
        return self._result(tr, engine, rc, out)

    def _rsync(self, tr, argv):
        """Run rsync with exact progress. A dry-run scan first finds how much really has to be copied."""
        if PRESCAN and not tr.dry:
            tr.phase = "Scanning for changes"
            files = nbytes = 0

            def count(line):
                nonlocal files, nbytes
                parts = line.split("|", 2)
                if len(parts) == 3 and len(parts[0]) >= 2 and parts[0][0] in "<>" and parts[0][1] == "f":
                    files += 1
                    try:
                        nbytes += int(parts[1])
                    except ValueError:
                        pass

            scan = [argv[0], "--dry-run", "--out-format=%i|%l|%n"] + argv[1:]
            rc, _ = self._exec(tr, scan, on_line=count)
            if tr.stopped:
                return rc, ""
            if rc in (0, 23, 24):
                tr.total_files, tr.total_bytes = files, nbytes
                self.log.info(f"Scan: {files} file(s), {human(nbytes)} to transfer", tr.profile["name"])
            tr.phase = tr.verb
        return self._exec(tr, [argv[0], "--info=name1,progress1,stats2"] + argv[1:])

    def _archive(self, tr, src_dir, dst_dir, ex):
        """Pack the source folder into a dated .tar.gz in the destination, then prune old archives."""
        p, dry = tr.profile, tr.dry
        prefix = p.get("prefix") or archive.slug(p["name"])
        tr.phase = "Scanning"
        entries, files, nbytes, fp = archive.scan(src_dir, ex)
        tr.total_files, tr.total_bytes = files, nbytes
        if not files:
            return "warn", "The source folder has no files to archive", ""
        if dry:
            listing = "\n".join(f"{e[0]}{'/' if e[2] else ''}" for e in entries[:500])
            return "ok", f"{files} file(s), {human(nbytes)} would be archived (dry run, nothing written)", listing
        os.makedirs(dst_dir, exist_ok=True)
        if p.get("skip_unchanged", True) and p.get("runtime", {}).get("archive_fp") == fp and archive.list_archives(dst_dir, prefix):
            return "ok", "No changes since the last archive: nothing to do", ""
        for old in [n for n in os.listdir(dst_dir) if n.startswith(".partial-" + prefix + "_")]:
            os.remove(os.path.join(dst_dir, old))  # left by a crashed run
        name = archive.unique_name(dst_dir, prefix)
        part = os.path.join(dst_dir, ".partial-" + name)
        tr.phase = tr.verb
        last = [0.0]

        def on_bytes(n):
            tr.cur += n
            now = time.time()
            if now - last[0] >= 0.5:
                last[0] = now
                self._progress(tr)

        def on_file():
            tr.files_done += 1

        try:
            skipped = archive.create(src_dir, part, entries, on_bytes, on_file, lambda: tr.stopped)
        except archive.Stopped:
            if os.path.exists(part):
                os.remove(part)
            return "stopped", "Stopped by user", ""
        except Exception:
            if os.path.exists(part):
                os.remove(part)
            raise
        final = os.path.join(dst_dir, name)
        os.rename(part, final)
        size = os.path.getsize(final)
        tr.files, tr.bytes, tr.pct = files - len(skipped), size, 100
        tr.stats.update(total_files=files, total_size=nbytes, transferred=files - len(skipped))
        summary = f"{name}: {files - len(skipped)} file(s), {human(nbytes)} packed into {human(size)}"
        tr.phase = "Removing old archives"
        removed = archive.prune(dst_dir, prefix, int(p.get("keep", 14)), log=lambda m: self.log.info(m, p["name"]))
        if removed:
            summary += f", {len(removed)} old archive(s) removed"
        if self.store.get("profiles", p["id"]):
            self.store.patch_runtime("profiles", p["id"], archive_fp=fp)
        if skipped:
            self.log.warn(f"{len(skipped)} file(s) could not be read and were left out, for example {skipped[0]}", p["name"])
            return "warn", f"{summary}; {len(skipped)} file(s) could not be read", "\n".join(skipped[:50])
        return "ok", summary, ""

    def _snap(self, tr, src_slash, dst_root, ex):
        p, dry = tr.profile, tr.dry
        existing = retention.list_snapshots(dst_root)
        name = retention.snap_name()
        part = os.path.join(dst_root, ".partial-" + name)
        for old in [n for n in os.listdir(dst_root) if n.startswith(".partial-")]:
            if not dry:  # a crashed run left this behind; start clean
                shutil.rmtree(os.path.join(dst_root, old), ignore_errors=True)
        argv = commands.snap_argv(p, src_slash, part + "/", os.path.join(dst_root, existing[-1]) if existing else None, dry)
        self.log.info("Command: " + commands.join(argv), p["name"])
        rc, out = self._rsync(tr, argv)
        status, summary, output = self._result(tr, "rsync", rc, out)
        if status in ("ok", "warn") and not dry:
            os.rename(part, os.path.join(dst_root, name))
            summary = f"Snapshot {name}: {summary}"
            r = p["retention"]
            tr.phase = "Pruning old snapshots"
            removed = retention.prune(dst_root, r["daily"], r["weekly"], r["monthly"],
                                      log=lambda m: self.log.info(m, p["name"]))
            if removed:
                summary += f", {len(removed)} old snapshot(s) removed"
        return status, summary, output

    def _old_files(self, root, days, excludes):
        cutoff = time.time() - days * 86400
        out = []
        for dp, dn, fn in os.walk(root):
            for f in fn:
                full = os.path.join(dp, f)
                rel = os.path.relpath(full, root)
                if any(fnmatch.fnmatch(rel, e) or fnmatch.fnmatch(f, e) for e in excludes):
                    continue
                try:
                    if os.lstat(full).st_mtime < cutoff:
                        out.append(rel)
                except OSError:
                    pass
        return out

    def _exec(self, tr, argv, on_line=None):
        if on_line is None:
            self.log.info("Running: " + " ".join(argv[:2]) + " ...", tr.profile["name"])
        feed = on_line or (lambda ln: self._parse(tr, ln))
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.env,
                                start_new_session=True)
        tr.proc = proc
        tail = deque(maxlen=200000)
        buf = ""
        fd = proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buf += chunk.decode("utf-8", "replace")
            parts = re.split(r"[\r\n]", buf)
            buf = parts.pop()
            for line in parts:
                if line.strip():
                    if not (RSYNC_PROG.match(line) or RCLONE_PROG.search(line)):  # progress ticks are not log
                        tail.append(line)
                    feed(line)
        if buf.strip():
            if not (RSYNC_PROG.match(buf) or RCLONE_PROG.search(buf)):
                tail.append(buf)
            feed(buf)
        rc = proc.wait()
        return rc, "\n".join(tail)

    def _parse(self, tr, line):
        m = VANISHED.match(line)
        if m:
            tr.vanished.append(re.sub(r"^/mnt/src/[^/]+/", "", m.group(1)))
            return
        if DEL_SKIPPED in line:
            tr.del_skipped = True
            return
        m = DEL_ERR.match(line) or DEL_NOTEMPTY.match(line)
        if m:
            path = m.group(1).lstrip("/")
            if m.lastindex and m.lastindex >= 2:
                tr.del_errs[m.group(2)] = tr.del_errs.get(m.group(2), 0) + 1
            else:
                tr.notempty += 1
            top = path.split("/")[0]
            if top and top not in tr.del_tops:
                tr.del_tops.append(top)
            return
        m = RSYNC_ERR.match(line) or RSYNC_ERR2.match(line)
        if m:
            reason = m.group(2)
            tr.errs[reason] = tr.errs.get(reason, 0) + 1
            if not tr.err_first:
                tr.err_first = os.path.dirname(re.sub(r"^/mnt/src/[^/]+", "", m.group(1))) or "/"
            return
        m = RSYNC_PROG.match(line)
        if m:
            if tr.total_bytes is not None:  # exact mode: per-file counters, totals from the scan
                tr.cur = int(m.group(1).replace(",", ""))
                self._progress(tr)
            else:
                tr.bytes = int(m.group(1).replace(",", ""))
                tr.done = human(tr.bytes)
                tr.pct, tr.speed, tr.eta = int(m.group(2)), m.group(3), m.group(4)
            return
        m = RCLONE_PROG.search(line)
        if m:
            tr.done = f"{m.group(1)} of {m.group(2)}"
            tr.pct, tr.speed, tr.eta = int(m.group(3)), m.group(4), m.group(5)
            return
        m = RCLONE_FILE.search(line)
        if m:
            tr.file = m.group(1)
            if m.group(2) == "Deleted":
                tr.deleted += 1
                tr.del_files += 1
                if len(tr.del_names) < 20:
                    tr.del_names.append(m.group(1))
            else:
                tr.files += 1
            return
        m = RS_FILES.search(line)
        if m:
            tr.files = int(m.group(1).replace(",", ""))
            tr.stats["transferred"] = tr.files
            return
        m = RS_TOTALF.match(line)
        if m:
            tr.stats["total_files"] = int((m.group(2) or m.group(1)).replace(",", ""))
            return
        m = RS_TOTALSZ.match(line)
        if m:
            tr.stats["total_size"] = int(m.group(1).replace(",", ""))
            return
        m = RS_SENT.match(line)
        if m:
            tr.stats["speed"] = float(m.group(3).replace(",", ""))
            return
        m = RS_DEL.match(line)
        if m:
            tr.stats["deleted"] = int(m.group(1).replace(",", ""))
            return
        m = RS_SIZE.search(line)
        if m:
            tr.bytes = int(m.group(1).replace(",", ""))
            return
        if line.startswith("deleting "):
            tr.deleted += 1
            name = line[9:]
            if name.endswith("/"):
                tr.del_dirs += 1
            else:
                tr.del_files += 1
            if len(tr.del_names) < 20:
                tr.del_names.append(name)
            tr.file = line
        elif tr.profile["engine"] == "rsync" and not line.startswith(RS_SKIP + ("sending ",)):
            tr.file = line.strip()
            if tr.total_bytes is not None:  # a new file starts: the previous one is complete
                tr.done_prev += tr.cur
                tr.cur = 0
                if tr.open_file:
                    tr.files_done += 1
                tr.open_file = not line.endswith("/")
                self._progress(tr)

    def _progress(self, tr):
        done = tr.done_prev + tr.cur
        now = time.time()
        if tr.t0 is None:
            tr.t0 = now
        tr.samples.append((now, done))
        while len(tr.samples) > 1 and now - tr.samples[0][0] > 10:
            tr.samples.popleft()
        t0, d0 = tr.samples[0]
        if now - t0 >= 1:
            tr.bps = max(0.0, (done - d0) / (now - t0))
        tr.speed = human(tr.bps) + "/s" if tr.bps > 1 else ""
        total = tr.total_bytes or 0
        tr.done = f"{human(done)} of {human(total)}" if total else human(done)
        if total:
            tr.pct = min(99, int(done * 100 / total))
            tr.eta = fmt_eta(max(0, total - done) / tr.bps) if tr.bps > 1 and now - tr.t0 >= 3 else ""

    def _result(self, tr, engine, rc, out):
        if tr.stopped:
            return "stopped", "Stopped by user", out
        parts = [f"{tr.files} file(s)"]
        if tr.bytes:
            parts.append(human(tr.bytes))
        if tr.deleted:
            parts.append(f"{tr.deleted} deleted" + (f" ({tr.del_files} files, {tr.del_dirs} folders)" if tr.del_dirs else ""))
        summary = ", ".join(parts) + (" (dry run, nothing changed)" if tr.dry else "")
        if rc == 0:
            tr.pct = 100
            return "ok", summary, out
        if engine == "rsync" and rc in (23, 24) and tr.attention() and not tr.errs:
            return "warn", f"{summary}; needs manual action: " + "; ".join(tr.attention()), out
        if engine == "rsync" and rc in (23, 24):
            why = "some files vanished during the run" if rc == 24 else "some files could not be transferred"
            if rc == 24 and tr.vanished:
                why = (f"{len(tr.vanished)} file(s) vanished from the source during the run (deleted or renamed meanwhile): "
                       + ", ".join(tr.vanished[:3]))
            if tr.errs:
                top = max(tr.errs, key=tr.errs.get)
                why = f"{sum(tr.errs.values())} file(s) failed: {top}"
                if tr.err_first:
                    why += f" (first in {tr.err_first})"
                if "ermission" in top:
                    why += ". The destination refuses writes there: check owner and permissions of that folder (NFS root squash? SMB user rights?)"
            if tr.attention():
                why += "; needs manual action: " + "; ".join(tr.attention())
            return "warn", f"{summary}; {why}", out
        last = out.strip().splitlines()[-1] if out.strip() else "no output"
        return "error", f"{engine} exited with code {rc}: {last}", out

    # ---- source test -----------------------------------------------
    def test_source(self, s, wake=False):
        steps = []
        if s["type"] == "local":
            ok = os.path.isdir(s["path"])
            return {"ok": ok, "message": "Folder is available" if ok else f"{s['path']} does not exist (bind-mount it into the container)"}
        if not power.reachable(s):
            w = s.get("wol", {})
            if wake and w.get("enabled"):
                power.send_wol(w["mac"], w.get("broadcast") or "255.255.255.255")
                if not power.wait_for(s, min(int(w.get("timeout", 300)), 300)):
                    return {"ok": False, "message": "Host did not come up after Wake-on-LAN"}
                steps.append("woke host")
            elif w.get("enabled"):
                return {"ok": False, "message": "Host is in standby. Use 'Wake and test' to send Wake-on-LAN first."}
            else:
                return {"ok": False, "message": f"{s['host']} is not reachable on its file-sharing port"}
        try:
            mp = self.mounts.acquire(s)
        except MountError as e:
            return {"ok": False, "message": f"Mount failed: {e}"}
        try:
            n = len(os.listdir(mp))
            self._record_usage(s, mp)
            steps.append(f"mounted, {n} item(s) at the top level")
        finally:
            self.mounts.release(s)
        return {"ok": True, "message": "OK: " + ", ".join(steps) if steps else "OK: mounted and readable"}


class Scheduler(threading.Thread):
    def __init__(self, store, runner, logbuf):
        super().__init__(daemon=True, name="scheduler")
        self.store, self.runner, self.log = store, runner, logbuf
        self.stop_evt = threading.Event()

    def run(self):
        while not self.stop_evt.wait(10):
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001
                self.log.error(f"Scheduler error: {e}")

    def tick(self):
        now = time.time()
        for p in self.store.all("profiles"):
            if not p.get("enabled", True) or p.get("interval", "off") == "off":
                continue
            nxt = p.get("runtime", {}).get("next_run")
            if nxt is None:
                self.store.patch_runtime("profiles", p["id"], next_run=schedule.next_after(p, now))
                continue
            if now >= nxt and not self.runner.is_active(p["id"]):
                ok, _ = self.runner.start(p["id"], manual=False)
                if not ok:  # skipped or failed to start: try again after one interval
                    self.store.patch_runtime("profiles", p["id"], next_run=schedule.next_after(p, now))
