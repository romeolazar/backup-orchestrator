"""Config store (JSON, atomic writes), secret encryption and run history (SQLite)."""
import copy
import json
import os
import sqlite3
import threading
import time

from cryptography.fernet import Fernet, InvalidToken

DATA = os.environ.get("BO_DATA", "/data")


class Secrets:
    def __init__(self, data_dir):
        os.makedirs(data_dir, exist_ok=True)
        path = os.path.join(data_dir, "secret.key")
        if not os.path.exists(path):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(Fernet.generate_key())
        with open(path, "rb") as f:
            self.f = Fernet(f.read().strip())

    def enc(self, s):
        return self.f.encrypt(s.encode()).decode() if s else ""

    def dec(self, s):
        if not s:
            return ""
        try:
            return self.f.decrypt(s.encode()).decode()
        except InvalidToken:
            return ""


class Store:
    KINDS = ("sources", "profiles")

    def __init__(self, data_dir=None):
        self.dir = data_dir or DATA
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, "config.json")
        self.lock = threading.RLock()
        self.data = {"sources": [], "profiles": [], "settings": {}}
        if os.path.exists(self.path):
            with open(self.path) as f:
                loaded = json.load(f)
            for k in self.KINDS:
                self.data[k] = loaded.get(k, [])
            self.data["settings"] = loaded.get("settings", {})
        self.secrets = Secrets(self.dir)

    def _save(self):
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.data, f, indent=2)
        os.replace(tmp, self.path)

    def settings(self):
        with self.lock:
            return copy.deepcopy(self.data["settings"])

    def set_settings(self, d):
        with self.lock:
            self.data["settings"] = copy.deepcopy(d)
            self._save()

    def all(self, kind):
        with self.lock:
            return copy.deepcopy(self.data[kind])

    def get(self, kind, id_):
        with self.lock:
            for o in self.data[kind]:
                if o["id"] == id_:
                    return copy.deepcopy(o)
        return None

    def put(self, kind, obj):
        with self.lock:
            items = self.data[kind]
            for i, o in enumerate(items):
                if o["id"] == obj["id"]:
                    items[i] = copy.deepcopy(obj)
                    break
            else:
                items.append(copy.deepcopy(obj))
            self._save()

    def delete(self, kind, id_):
        with self.lock:
            self.data[kind] = [o for o in self.data[kind] if o["id"] != id_]
            self._save()

    def patch_runtime(self, kind, id_, **kw):
        with self.lock:
            for o in self.data[kind]:
                if o["id"] == id_:
                    o.setdefault("runtime", {}).update(kw)
                    self._save()
                    return


MAX_OUTPUT = 4_000_000
HEAD_OUTPUT = 400_000


def shrink_output(text):
    """Keep the whole log when it is reasonable; otherwise its start and its end with a marker between."""
    if len(text) <= MAX_OUTPUT:
        return text
    cut = len(text) - MAX_OUTPUT
    return text[:HEAD_OUTPUT] + f"\n... {cut:,} characters omitted ...\n" + text[-(MAX_OUTPUT - HEAD_OUTPUT):]


class RunDB:
    def __init__(self, data_dir=None):
        d = data_dir or DATA
        os.makedirs(d, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(os.path.join(d, "runs.db"), check_same_thread=False)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS runs(
            id INTEGER PRIMARY KEY AUTOINCREMENT, profile_id TEXT, profile_name TEXT,
            started REAL, ended REAL, status TEXT, dry INTEGER, manual INTEGER,
            summary TEXT, output TEXT)"""
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS runs_p ON runs(profile_id, id)")
        self.db.commit()

    def add(self, profile_id, profile_name, started, status, dry, manual, summary, output):
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO runs(profile_id,profile_name,started,ended,status,dry,manual,summary,output)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (profile_id, profile_name, started, time.time(), status, int(dry), int(manual), summary, shrink_output(output)),
            )
            self.db.commit()
            return cur.lastrowid

    def _row(self, r, with_output=False):
        d = {"id": r[0], "profile_id": r[1], "profile_name": r[2], "started": r[3], "ended": r[4],
             "status": r[5], "dry": bool(r[6]), "manual": bool(r[7]), "summary": r[8]}
        if with_output:
            d["output"] = r[9]
        return d

    COLS = "id,profile_id,profile_name,started,ended,status,dry,manual,summary,output"

    def last(self, profile_id):
        with self.lock:
            r = self.db.execute(f"SELECT {self.COLS} FROM runs WHERE profile_id=? ORDER BY id DESC LIMIT 1", (profile_id,)).fetchone()
        return self._row(r) if r else None

    def get(self, run_id):
        with self.lock:
            r = self.db.execute(f"SELECT {self.COLS} FROM runs WHERE id=?", (run_id,)).fetchone()
        return self._row(r, True) if r else None

    def count(self, profile_id=None):
        q, args = "SELECT COUNT(*) FROM runs", []
        if profile_id:
            q += " WHERE profile_id=?"
            args.append(profile_id)
        with self.lock:
            return self.db.execute(q, args).fetchone()[0]

    def recent(self, profile_id=None, limit=50):
        q = f"SELECT {self.COLS} FROM runs"
        args = []
        if profile_id:
            q += " WHERE profile_id=?"
            args.append(profile_id)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.lock:
            rows = self.db.execute(q, args).fetchall()
        return [self._row(r) for r in rows]
