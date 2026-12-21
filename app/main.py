"""HTTP API and static UI."""
import base64
import hmac
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, browse, commands, power, schedule, sshkey
from .notify import Notifier
from .logbuf import LogBuf
from .mounts import MountError, Mounts
from .runner import Runner, Scheduler
from .store import DATA, RunDB, Store
from . import validate
from .validate import SEMANTIC, ValidationError, clean_profile, clean_source, interval_minutes

store = Store()
logbuf = LogBuf(os.path.join(DATA, "logs", "backup-orchestrator.log"))
db = RunDB()
mounts = Mounts(store)
notifier = Notifier(store, logbuf)
runner = Runner(store, mounts, logbuf, db, notifier)
scheduler = Scheduler(store, runner, logbuf)
browser = browse.Browser(mounts)
reach = {}  # source id -> bool, refreshed in the background (never wakes anything)


def monitor_loop():
    while True:
        try:
            srcs = [s for s in store.all("sources") if s["type"] != "local"]
            with ThreadPoolExecutor(8) as ex:
                for s, ok in zip(srcs, ex.map(lambda s: power.reachable(s, 2.0), srcs)):
                    reach[s["id"]] = ok
        except Exception as e:  # noqa: BLE001
            logbuf.error(f"Monitor error: {e}")
        time.sleep(30)


@asynccontextmanager
async def lifespan(_app):
    scheduler.start()
    threading.Thread(target=monitor_loop, daemon=True, name="monitor").start()
    threading.Thread(target=browser.loop, daemon=True, name="browse-reaper").start()
    logbuf.info(f"Backup Orchestrator {__version__} started")
    yield


app = FastAPI(title="Backup Orchestrator", version=__version__, lifespan=lifespan)

AUTH_USER, AUTH_PASS = os.environ.get("BO_USER", ""), os.environ.get("BO_PASSWORD", "")


@app.middleware("http")
async def no_stale_ui(request: Request, call_next):
    """The UI files change with every release: make browsers revalidate instead of reusing old copies."""
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    if AUTH_USER and AUTH_PASS and request.url.path != "/api/health":
        ok = False
        h = request.headers.get("authorization", "")
        if h.lower().startswith("basic "):
            try:
                u, _, p = base64.b64decode(h[6:]).decode().partition(":")
                ok = hmac.compare_digest(u, AUTH_USER) and hmac.compare_digest(p, AUTH_PASS)
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            return JSONResponse({"error": "Authentication required"}, status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="Backup Orchestrator"'})
    return await call_next(request)


def bad(msg, code=400):
    raise HTTPException(code, msg)


@app.exception_handler(HTTPException)
async def http_err(_req, exc):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


# ---- views -----------------------------------------------------------
def source_status(s):
    if s["type"] == "local":
        return "available" if os.path.isdir(s["path"]) else "missing"
    if mounts.in_use(s["id"]):
        return "mounted"
    if s["id"] in runner.waking:
        return "waking"
    r = reach.get(s["id"])
    if r is None:
        return "checking"
    if r:
        return "online"
    return "standby" if s.get("wol", {}).get("enabled") else "offline"


def public_source(s):
    d = {k: v for k, v in s.items() if k not in ("password_enc", "runtime")}
    d["has_password"] = bool(s.get("password_enc"))
    po = s.get("poweroff") or {}
    d["poweroff"] = {**{k: v for k, v in po.items() if k != "password_enc"}, "has_password": bool(po.get("password_enc"))}
    d["usage"] = s.get("runtime", {}).get("usage")
    d["status"] = source_status(s)
    return d


def public_profile(p):
    rt = p.get("runtime", {})
    d = {k: v for k, v in p.items() if k != "runtime"}
    d["route"] = runner.route(p)
    d["last_run"] = db.last(p["id"])
    d["next_run"] = rt.get("next_run") if p.get("enabled", True) else None
    d["schedule_text"] = schedule.describe(p["schedule"]) if p.get("interval") == "schedule" and p.get("schedule") else ""
    d["needs_dry_run"] = runner.needs_dry_run(p)
    d["active"] = runner.is_active(p["id"])
    return d


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__}


@app.get("/api/state")
def state():
    return {"version": __version__, "now": time.time(),
            "sources": [public_source(s) for s in store.all("sources")],
            "profiles": [public_profile(p) for p in store.all("profiles")],
            "transfers": runner.transfers(), "settings": notifier.public(),
            "timezone": time.strftime("%Z") or "UTC"}


# ---- sources ---------------------------------------------------------
@app.post("/api/sources")
def create_source(body: dict):
    # "Add share on this host": reuse the saved passwords of an existing repository on the same host
    base = {}
    if body.get("copy_from"):
        src = store.get("sources", str(body["copy_from"])) or {}
        base = {"password_enc": src.get("password_enc", ""),
                "poweroff": {"password_enc": (src.get("poweroff") or {}).get("password_enc", "")}}
    try:
        s = clean_source(body, store.secrets, base or None)
    except ValidationError as e:
        bad(str(e))
    store.put("sources", s)
    logbuf.info(f"Source added: {s['name']} ({s['type'].upper()})")
    return public_source(s)


@app.put("/api/sources/{sid}")
def update_source(sid: str, body: dict):
    old = store.get("sources", sid)
    if not old:
        bad("Source not found", 404)
    try:
        s = clean_source(body, store.secrets, old)
    except ValidationError as e:
        bad(str(e))
    browser.drop(sid)
    store.put("sources", s)
    reach.pop(sid, None)
    return public_source(s)


@app.delete("/api/sources/{sid}")
def delete_source(sid: str):
    users = [p["name"] for p in store.all("profiles") if sid in (p["src"]["source"], p["dst"]["source"])]
    if users:
        bad("Used by profile(s): " + ", ".join(users), 409)
    browser.drop(sid)
    store.delete("sources", sid)
    return {"ok": True}


@app.post("/api/sources/{sid}/test")
def test_source(sid: str, wake: bool = False):
    s = store.get("sources", sid)
    if not s:
        bad("Source not found", 404)
    return runner.test_source(s, wake)


@app.post("/api/sources/test")
def test_unsaved_source(body: dict, wake: bool = False):
    """Test a source from the dialog before saving it."""
    existing = store.get("sources", body.get("id")) if body.get("id") else None
    try:
        s = clean_source(body, store.secrets, existing)
    except ValidationError as e:
        bad(str(e))
    s["id"] = "test-" + s["id"]
    return runner.test_source(s, wake)


# ---- folder browsing ---------------------------------------------------
def _browse_call(fn):
    try:
        return fn()
    except FileNotFoundError:
        bad("Folder not found", 404)
    except PermissionError:
        bad("Permission denied", 403)
    except ValidationError as e:
        bad(str(e))
    except MountError as e:
        bad(f"Mount failed: {e}", 502)
    except RuntimeError as e:
        bad(str(e), 502)


def _source_root(sid):
    s = store.get("sources", sid)
    if not s:
        bad("Source not found", 404)
    if s["type"] == "local":
        return s["path"]
    if not power.reachable(s):
        hint = " It is in standby: wake it first (edit the source, 'Wake and test')." if s.get("wol", {}).get("enabled") else ""
        bad(f"{s['name']} is not reachable.{hint}", 409)
    return _browse_call(lambda: browser.mountpoint(s))


@app.get("/api/browse/local")
def browse_local(path: str = "/"):
    """Browse folders inside the container (for choosing a Local source path)."""
    return _browse_call(lambda: browse.list_dirs("/", path))


@app.get("/api/sources/{sid}/browse")
def browse_source(sid: str, path: str = "/"):
    root = _source_root(sid)
    return _browse_call(lambda: browse.list_dirs(root, path))


@app.post("/api/sources/{sid}/mkdir")
def mkdir_source(sid: str, body: dict):
    root = _source_root(sid)
    new = _browse_call(lambda: browse.make_dir(root, body.get("path", "/"), body.get("name")))
    return {"path": new}


@app.post("/api/discover")
def discover(body: dict):
    """List SMB shares or NFS exports of a host (before the source is saved)."""
    host = str(body.get("host") or "").strip()
    if not host or not validate.HOST_RE.match(host):
        bad("Enter the host first")
    if body.get("type") == "smb":
        pw = body.get("password") or ""
        if not pw and body.get("id"):
            old = store.get("sources", body["id"])
            pw = store.secrets.dec(old.get("password_enc")) if old else ""
        items = _browse_call(lambda: browse.discover_smb(host, str(body.get("username") or ""), pw))
    elif body.get("type") == "nfs":
        items = _browse_call(lambda: browse.discover_nfs(host))
    else:
        bad("Only SMB and NFS can be discovered")
    return {"items": items}


# ---- profiles --------------------------------------------------------
def _reschedule(p):
    p.setdefault("runtime", {})["next_run"] = schedule.next_after(p, time.time()) if p["enabled"] else None


@app.post("/api/schedule/preview")
def schedule_preview(body: dict):
    try:
        sc = schedule.clean(body.get("schedule"))
    except schedule.ScheduleError as e:
        bad(str(e))
    runs, t = [], time.time()
    for _ in range(4):
        t = schedule.next_run(sc, t)
        if t is None:
            break
        runs.append(time.strftime("%a %d %b %Y, %H:%M", time.localtime(t)))
    return {"text": schedule.describe(sc), "runs": runs, "timezone": time.strftime("%Z") or "UTC"}


@app.post("/api/profiles/preview-command")
def preview_command(body: dict):
    ids = {s["id"] for s in store.all("sources")}
    try:
        p = clean_profile({**body, "name": (body.get("name") or "profile")}, ids)
    except ValidationError as e:
        return {"error": str(e)}
    src, dst = store.get("sources", p["src"]["source"]), store.get("sources", p["dst"]["source"])
    return commands.preview(p, src["name"], dst["name"])


@app.post("/api/profiles")
def create_profile(body: dict):
    ids = {s["id"] for s in store.all("sources")}
    try:
        p = clean_profile(body, ids)
    except ValidationError as e:
        bad(str(e))
    _reschedule(p)
    store.put("profiles", p)
    logbuf.info("Profile created", p["name"])
    return public_profile(p)


@app.put("/api/profiles/{pid}")
def update_profile(pid: str, body: dict):
    old = store.get("profiles", pid)
    if not old:
        bad("Profile not found", 404)
    if runner.is_active(pid):
        bad("Profile is running, stop it first", 409)
    ids = {s["id"] for s in store.all("sources")}
    try:
        p = clean_profile(body, ids, old)
    except ValidationError as e:
        bad(str(e))
    if any(p[k] != old[k] for k in SEMANTIC):
        p["runtime"] = {**old.get("runtime", {}), "confirmed": False, "bisync_init": False}
    if (p["interval"], p["custom_minutes"], p["enabled"], p.get("schedule")) != (old["interval"], old["custom_minutes"], old["enabled"], old.get("schedule")):
        _reschedule(p)
    store.put("profiles", p)
    return public_profile(p)


@app.delete("/api/profiles/{pid}")
def delete_profile(pid: str):
    if runner.is_active(pid):
        bad("Profile is running, stop it first", 409)
    store.delete("profiles", pid)
    return {"ok": True}


@app.post("/api/profiles/{pid}/enabled")
def set_enabled(pid: str, body: dict):
    p = store.get("profiles", pid)
    if not p:
        bad("Profile not found", 404)
    p["enabled"] = bool(body.get("enabled"))
    _reschedule(p)
    store.put("profiles", p)
    return public_profile(p)


@app.post("/api/profiles/{pid}/run")
def run_profile(pid: str, body: dict | None = None):
    ok, msg = runner.start(pid, manual=True, dry=bool((body or {}).get("dry")))
    if not ok:
        bad(msg, 409)
    return {"transfer": msg}


@app.post("/api/transfers/{tid}/stop")
def stop_transfer(tid: str):
    if not runner.stop(tid):
        bad("Transfer not found", 404)
    return {"ok": True}


# ---- logs / history --------------------------------------------------
@app.get("/api/logs")
def logs(level: str | None = None, profile: str | None = None, limit: int = 300):
    return logbuf.query(level, profile, min(limit, 1000))


@app.get("/api/runs")
def runs(profile: str | None = None, limit: int = 50):
    return db.recent(profile, min(limit, 1000))


@app.get("/api/runs/count")
def runs_count(profile: str | None = None):
    return {"total": db.count(profile)}


@app.get("/api/runs/{rid}/log")
def run_log(rid: int):
    from fastapi.responses import PlainTextResponse
    r = db.get(rid)
    if not r:
        bad("Run not found", 404)
    slug = "".join(ch if ch.isalnum() else "-" for ch in r["profile_name"]).strip("-").lower() or "run"
    stamp = time.strftime("%Y%m%d-%H%M", time.localtime(r["started"]))
    head = (f"{r['profile_name']}{' (dry run)' if r['dry'] else ''} - {r['status']}\n{r['summary']}\n"
            f"Started {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['started']))}\n{'-' * 60}\n")
    return PlainTextResponse(head + (r.get("output") or "") + "\n",
                             headers={"Content-Disposition": f'attachment; filename="{slug}-{stamp}.log"'})


@app.get("/api/runs/{rid}")
def run_detail(rid: int):
    r = db.get(rid)
    if not r:
        bad("Run not found", 404)
    return r


# ---- settings and notifications ----------------------------------------
@app.get("/api/settings")
def get_settings():
    return notifier.public()


@app.put("/api/settings")
def put_settings(body: dict):
    try:
        return notifier.update(body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/settings/test/{channel}")
def test_notification(channel: str, body: dict):
    try:
        notifier.test(channel, body)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, str(e))
    return {"ok": True}


@app.post("/api/settings/telegram-chats")
def telegram_chats(body: dict):
    token = (body.get("token") or "").strip() or store.secrets.dec(notifier.cfg()["telegram"]["token_enc"])
    if not token:
        raise HTTPException(400, "Enter the bot token first")
    try:
        return {"chats": notifier.telegram_chats(token)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Telegram error: {e}")


# ---- ssh key for power-off commands -----------------------------------
@app.get("/api/ssh-key")
def ssh_key():
    key, pub = sshkey.ensure()
    return {"public_key": pub, "private_key_path": key}


app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True), name="ui")
