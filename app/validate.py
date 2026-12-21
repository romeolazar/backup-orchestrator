"""Input validation / normalisation for sources and profiles."""
import re
import uuid

from . import archive as arc
from . import schedule as sched

MODES = ("backup", "snap", "sync", "mirror", "archive", "move")  # "move" only for profiles made before Archive existed
ENGINES = ("rsync", "rclone", "tar")
DESTRUCTIVE = ("sync", "mirror", "move")  # first run is always a dry run
INTERVALS = ("5", "15", "30", "60", "120", "custom", "schedule", "off")
SRC_TYPES = ("smb", "nfs", "sftp", "local")

HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9._:-]*[A-Za-z0-9])?$")
MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
OPT_RE = re.compile(r"^[A-Za-z0-9_=,.:/@+-]*$")
SMB_VERS = ("3.1.1", "3.0", "2.1", "2.0", "1.0")
NFS_VERS = ("4.2", "4.1", "4.0", "3")
CONFLICTS = ("newer", "a", "b")


class ValidationError(ValueError):
    pass


def new_id():
    return uuid.uuid4().hex[:10]


def clean_path(p):
    parts = [x for x in str(p or "").replace("\\", "/").split("/") if x]
    if any(x in (".", "..") for x in parts):
        raise ValidationError("Paths may not contain '.' or '..'")
    return "/" + "/".join(parts)


def _int(v, lo, hi, name, default=None):
    if v in (None, ""):
        if default is None:
            raise ValidationError(f"{name} is required")
        return default
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValidationError(f"{name} must be a number")
    if not lo <= n <= hi:
        raise ValidationError(f"{name} must be between {lo} and {hi}")
    return n


def _text(v, name, maxlen=80, required=True):
    v = str(v or "").strip()
    if required and not v:
        raise ValidationError(f"{name} is required")
    if len(v) > maxlen or "\n" in v or "\r" in v:
        raise ValidationError(f"{name} is invalid")
    return v


def clean_source(body, secrets, existing=None):
    existing = existing or {}
    t = body.get("type")
    if t not in SRC_TYPES:
        raise ValidationError("Type must be smb, nfs, sftp or local")
    s = {"id": existing.get("id") or new_id(), "type": t, "name": _text(body.get("name"), "Name", 60),
         "runtime": existing.get("runtime", {}),
         "group": _text(body.get("group"), "Group", 60, required=False)}
    if t == "local":
        p = clean_path(body.get("path"))
        if p == "/":
            raise ValidationError("Local path is required")
        s["path"] = p
    else:
        host = _text(body.get("host"), "Host", 120)
        if not HOST_RE.match(host):
            raise ValidationError("Host is not a valid name or IP")
        s["host"] = host
        share = _text(body.get("share") or ("/" if t == "sftp" else ""), {"smb": "Share", "nfs": "Export path"}.get(t, "Remote path"), 200)
        if t == "sftp":
            s["share"] = clean_path(share)
            s["port"] = _int(body.get("port"), 1, 65535, "Port", 22)
            s["username"] = _text(body.get("username"), "Username", 80)
            pw = body.get("password")
            s["password_enc"] = secrets.enc(pw) if pw else existing.get("password_enc", "")
            s["version"] = ""
        elif t == "smb":
            if any(c in share for c in '\\:*?"<>|') or share.startswith("/"):
                raise ValidationError("Share name is invalid")
            s["share"] = share
            s["username"] = _text(body.get("username"), "Username", 80, required=False)
            s["domain"] = _text(body.get("domain"), "Domain", 80, required=False)
            pw = body.get("password")
            s["password_enc"] = secrets.enc(pw) if pw else existing.get("password_enc", "")
            v = body.get("version") or "3.1.1"
            if v not in SMB_VERS:
                raise ValidationError("Unsupported SMB version")
            s["version"] = v
        else:
            s["share"] = clean_path(share)
            v = body.get("version") or "4.2"
            if v not in NFS_VERS:
                raise ValidationError("Unsupported NFS version")
            s["version"] = v
        opts = _text(body.get("options"), "Mount options", 200, required=False)
        if not OPT_RE.match(opts):
            raise ValidationError("Mount options contain invalid characters")
        s["options"] = opts
    wol = body.get("wol") or {}
    w = {"enabled": bool(wol.get("enabled")) and t != "local"}
    if w["enabled"]:
        mac = _text(wol.get("mac"), "MAC address", 17)
        if not MAC_RE.match(mac):
            raise ValidationError("MAC address is invalid")
        w["mac"] = mac.replace("-", ":").lower()
        w["broadcast"] = _text(wol.get("broadcast") or "255.255.255.255", "Broadcast", 45)
        w["timeout"] = _int(wol.get("timeout"), 30, 1800, "Boot timeout", 300)
        w["delay"] = _int(wol.get("delay"), 0, 300, "Settle delay", 10)
    s["wol"] = w
    po = body.get("poweroff") or {}
    p = {"enabled": bool(po.get("enabled")) and t != "local"}
    if p["enabled"]:
        p["command"] = _text(po.get("command"), "Shutdown command", 400)
        pw = po.get("password")
        p["password_enc"] = secrets.enc(pw) if pw else (existing.get("poweroff") or {}).get("password_enc", "")
    s["poweroff"] = p
    return s


def clean_profile(body, source_ids, existing=None):
    existing = existing or {}
    mode = body.get("mode")
    if mode not in MODES:
        raise ValidationError("Unknown profile type")
    if mode == "move" and existing.get("mode") != "move":
        raise ValidationError("Move was replaced by Archive")
    engine = "tar" if mode == "archive" else (body.get("engine") or ("rclone" if mode == "mirror" else "rsync"))
    if engine not in ENGINES:
        raise ValidationError("Unknown engine")
    if mode == "snap" and engine != "rsync":
        raise ValidationError("Snapshot needs the rsync engine")
    if mode == "mirror" and engine != "rclone":
        raise ValidationError("Mirror needs the rclone engine")
    ends = {}
    for k in ("src", "dst"):
        e = body.get(k) or {}
        if e.get("source") not in source_ids:
            raise ValidationError(f"Choose a {'source' if k == 'src' else 'destination'}")
        ends[k] = {"source": e["source"], "path": clean_path(e.get("path"))}
    if ends["src"] == ends["dst"]:
        raise ValidationError("Source and destination are the same folder")
    if mode == "archive" and ends["src"]["source"] == ends["dst"]["source"]:
        sp, dp = ends["src"]["path"].rstrip("/"), ends["dst"]["path"].rstrip("/")
        if sp == "" or dp == sp or dp.startswith(sp + "/"):
            raise ValidationError("The archive destination must be outside the source folder")
    interval = str(body.get("interval") or "off")
    if interval not in INTERVALS:
        raise ValidationError("Invalid interval")
    schedule = None
    if interval == "schedule":
        try:
            schedule = sched.clean(body.get("schedule"), existing.get("schedule"))
        except sched.ScheduleError as e:
            raise ValidationError(str(e))
    ret = body.get("retention") or {}
    excludes = [x.strip() for x in (body.get("excludes") or []) if str(x).strip()]
    if any("\n" in x or len(x) > 200 for x in excludes):
        raise ValidationError("Invalid exclude pattern")
    conflict = body.get("conflict") or "newer"
    if conflict not in CONFLICTS:
        raise ValidationError("Invalid conflict rule")
    return {
        "id": existing.get("id") or new_id(),
        "name": _text(body.get("name"), "Name", 60),
        "mode": mode, "engine": engine,
        "src": ends["src"], "dst": ends["dst"],
        "interval": interval,
        "schedule": schedule,
        "custom_minutes": _int(body.get("custom_minutes"), 1, 100000, "Minutes", 60),
        "enabled": bool(body.get("enabled", True)),
        "retention": {"daily": _int(ret.get("daily"), 0, 3650, "Daily", 7),
                      "weekly": _int(ret.get("weekly"), 0, 520, "Weekly", 4),
                      "monthly": _int(ret.get("monthly"), 0, 240, "Monthly", 6)},
        "conflict": conflict,
        "keep": _int(body.get("keep"), 0, 10000, "Keep", 14),
        "skip_unchanged": bool(body.get("skip_unchanged", True)),
        "prefix": existing.get("prefix") or arc.slug(_text(body.get("name"), "Name", 60)),
        "older_than_days": _int(body.get("older_than_days"), 1, 36500, "Age", 90),
        "verify": bool(body.get("verify", True)),
        "excludes": excludes,
        "notify": bool(body.get("notify", True)),
        "runtime": existing.get("runtime", {}),
    }


# fields that change what a run does; changing them requires a new dry run
SEMANTIC = ("mode", "engine", "src", "dst", "conflict", "older_than_days", "excludes")


def interval_minutes(p):
    iv = p.get("interval", "off")
    if iv == "off":
        return 0
    if iv == "custom":
        return int(p.get("custom_minutes") or 0)
    return int(iv)
