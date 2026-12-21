"""Calendar schedules: daily, weekly, every N days, monthly and cron expressions (server local time)."""
import calendar
import re
import time
from datetime import date, datetime, timedelta
from datetime import time as dtime

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
KINDS = ("daily", "weekly", "days", "monthly", "cron")
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class ScheduleError(ValueError):
    pass


# ---- cron ------------------------------------------------------------------
def _field(expr, lo, hi, what):
    out = set()
    for part in expr.split(","):
        m = re.fullmatch(r"(\*|\d+(?:-\d+)?)(?:/(\d+))?", part)
        if not m:
            raise ScheduleError(f"Invalid cron {what}: {part!r}")
        rng, step = m.group(1), int(m.group(2) or 1)
        if step < 1:
            raise ScheduleError(f"Invalid cron step in {what}")
        if rng == "*":
            a, b = lo, hi
        elif "-" in rng:
            a, b = (int(x) for x in rng.split("-"))
        else:
            a = int(rng)
            b = hi if m.group(2) else a
        if a < lo or b > hi or a > b:
            raise ScheduleError(f"Cron {what} must be between {lo} and {hi}")
        out.update(range(a, b + 1, step))
    return out


def parse_cron(expr):
    f = str(expr or "").split()
    if len(f) != 5:
        raise ScheduleError("Cron needs 5 fields: minute hour day-of-month month day-of-week")
    mi, ho = _field(f[0], 0, 59, "minute"), _field(f[1], 0, 23, "hour")
    dom, mon = _field(f[2], 1, 31, "day of month"), _field(f[3], 1, 12, "month")
    dow = {d % 7 for d in _field(f[4], 0, 7, "day of week")}
    return {"min": sorted(mi), "hour": sorted(ho), "dom": dom, "mon": mon, "dow": dow,
            "dom_any": f[2].startswith("*"), "dow_any": f[4].startswith("*")}


def _cron_day(c, d):
    if d.month not in c["mon"]:
        return False
    dom_ok, dow_ok = d.day in c["dom"], ((d.weekday() + 1) % 7) in c["dow"]
    if c["dom_any"] or c["dow_any"]:
        return dom_ok and dow_ok
    return dom_ok or dow_ok  # both restricted: either matches, as in classic cron


# ---- calendar rules -----------------------------------------------------------
def _hm(t):
    m = TIME_RE.match(str(t or ""))
    if not m:
        raise ScheduleError("Time must look like 03:00")
    return int(m.group(1)), int(m.group(2))


def _day_ok(s, d):
    k = s["kind"]
    if k == "daily":
        return True
    if k == "weekly":
        return d.weekday() in s["weekdays"]
    if k == "days":
        delta = (d - date.fromisoformat(s["anchor"])).days
        return delta >= 0 and delta % s["every"] == 0
    if k == "monthly":
        return d.day == min(s["dom"], calendar.monthrange(d.year, d.month)[1])
    return False


def _ts(d, hh, mm):
    return time.mktime(datetime.combine(d, dtime(hh, mm)).timetuple())


def next_run(s, after):
    """Epoch of the first run strictly after `after`, or None."""
    d0 = date.fromtimestamp(after)
    if s["kind"] == "cron":
        c = parse_cron(s["cron"])
        for i in range(0, 366 * 5):
            d = d0 + timedelta(days=i)
            if not _cron_day(c, d):
                continue
            for h in c["hour"]:
                for m in c["min"]:
                    t = _ts(d, h, m)
                    if t > after:
                        return t
        return None
    hh, mm = _hm(s["time"])
    for i in range(0, 800):
        d = d0 + timedelta(days=i)
        if _day_ok(s, d):
            t = _ts(d, hh, mm)
            if t > after:
                return t
    return None


def clean(body, old=None):
    """Validate the schedule part of a profile body and return the stored form."""
    b = body or {}
    kind = b.get("kind") or "weekly"
    if kind not in KINDS:
        raise ScheduleError("Invalid schedule type")
    out = {"kind": kind}
    if kind == "cron":
        parse_cron(b.get("cron"))
        out["cron"] = " ".join(str(b["cron"]).split())
        return out
    hh, mm = _hm(b.get("time") or "03:00")
    out["time"] = f"{hh:02d}:{mm:02d}"
    if kind == "weekly":
        days = sorted({int(x) for x in (b.get("weekdays") or []) if str(x).isdigit() and 0 <= int(x) <= 6})
        if not days:
            raise ScheduleError("Choose at least one day of the week")
        out["weekdays"] = days
    elif kind == "days":
        try:
            every = int(b.get("every"))
        except (TypeError, ValueError):
            raise ScheduleError("Enter how many days")
        if not 1 <= every <= 365:
            raise ScheduleError("Days must be between 1 and 365")
        out["every"] = every
        same = old and old.get("kind") == "days" and old.get("every") == every and old.get("anchor")
        out["anchor"] = old["anchor"] if same else date.today().isoformat()
    elif kind == "monthly":
        try:
            dom = int(b.get("dom"))
        except (TypeError, ValueError):
            raise ScheduleError("Enter the day of the month")
        if not 1 <= dom <= 31:
            raise ScheduleError("Day of month must be between 1 and 31")
        out["dom"] = dom
    return out


def describe(s):
    k = s["kind"]
    if k == "cron":
        return f"Cron: {s['cron']}"
    at = f"at {s['time']}"
    if k == "daily":
        return f"Every day {at}"
    if k == "weekly":
        d = s["weekdays"]
        if d == [0, 1, 2, 3, 4]:
            return f"Weekdays {at}"
        return "Every " + ", ".join(DAYS[i] for i in d) + f" {at}"
    if k == "days":
        return f"Every {s['every']} days {at}" if s["every"] > 1 else f"Every day {at}"
    return f"Monthly on day {s['dom']} {at}"


def next_after(p, after):
    """Next scheduled start for a profile (interval or calendar), or None when it is manual only."""
    iv = p.get("interval", "off")
    if iv == "off":
        return None
    if iv == "schedule":
        return next_run(p["schedule"], after)
    mins = int(p.get("custom_minutes") or 0) if iv == "custom" else int(iv)
    return after + mins * 60 if mins else None
