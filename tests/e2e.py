"""Smoke test against a running instance:  python3 tests/e2e.py http://localhost:8080 <smb-host> <smb-share> <user> <pass>"""
import json, sys, time, urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"_error": e.code, **json.load(e)}


def wait(pid):
    for _ in range(120):
        st = call("GET", "/api/state")
        p = [x for x in st["profiles"] if x["id"] == pid][0]
        if not p["active"]:
            return p["last_run"]
        time.sleep(1)


if __name__ == "__main__":
    host, share, user, pw = sys.argv[2:6]
    src = call("POST", "/api/sources", {"type": "local", "name": "Host src", "path": "/host/src"})
    smb = call("POST", "/api/sources", {"type": "smb", "name": "NAS-smb", "host": host, "share": share, "username": user, "password": pw, "version": "3.0"})
    print("add smb:", smb.get("status"), smb.get("_error"))
    print("test smb:", call("POST", f"/api/sources/{smb['id']}/test"))
    p = call("POST", "/api/profiles", {"name": "src to smb", "mode": "backup", "engine": "rsync", "interval": "off",
                                       "src": {"source": src["id"], "path": "/"}, "dst": {"source": smb["id"], "path": "/backup"}})
    print("run:", call("POST", f"/api/profiles/{p['id']}/run", {"dry": False}))
    print("result:", wait(p["id"]))
    p2 = call("POST", "/api/profiles", {"name": "src to smb snaps", "mode": "snap", "engine": "rsync", "interval": "off",
                                        "src": {"source": src["id"], "path": "/"}, "dst": {"source": smb["id"], "path": "/snaps"}})
    print("run snap:", call("POST", f"/api/profiles/{p2['id']}/run", {}))
    print("result snap:", wait(p2["id"]))
