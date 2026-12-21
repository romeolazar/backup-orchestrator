"""In-memory ring buffer of log events, mirrored to stdout and a rotating file."""
import logging
import logging.handlers
import os
import threading
import time
from collections import deque

LEVELS = {"INFO": 20, "WARN": 30, "ERROR": 40}


class LogBuf:
    def __init__(self, path=None, maxlen=3000):
        self.q = deque(maxlen=maxlen)
        self.lock = threading.Lock()
        self.n = 0
        self.logger = logging.getLogger("backup-orchestrator")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        if not self.logger.handlers:
            fmt = logging.Formatter("%(asctime)s %(levelname)-5s %(message)s")
            sh = logging.StreamHandler()
            sh.setFormatter(fmt)
            self.logger.addHandler(sh)
            if path:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                fh = logging.handlers.RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3)
                fh.setFormatter(fmt)
                self.logger.addHandler(fh)

    def add(self, level, msg, profile=None):
        level = level if level in LEVELS else "INFO"
        with self.lock:
            self.n += 1
            self.q.append({"id": self.n, "ts": time.time(), "level": level, "msg": msg, "profile": profile})
        prefix = f"[{profile}] " if profile else ""
        self.logger.log(LEVELS[level], prefix + msg)

    def info(self, msg, profile=None):
        self.add("INFO", msg, profile)

    def warn(self, msg, profile=None):
        self.add("WARN", msg, profile)

    def error(self, msg, profile=None):
        self.add("ERROR", msg, profile)

    def query(self, level=None, profile=None, limit=300):
        with self.lock:
            items = list(self.q)
        out = []
        for e in reversed(items):
            if level and e["level"] != level.upper():
                continue
            if profile and e["profile"] != profile:
                continue
            out.append(e)
            if len(out) >= limit:
                break
        return out
