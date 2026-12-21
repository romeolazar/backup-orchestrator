"""Snapshot naming and retention (grandfather-father-son style)."""
import os
import re
import shutil
from datetime import datetime

SNAP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}$")
FMT = "%Y-%m-%d_%H%M%S"


def snap_name(now=None):
    return (now or datetime.now()).strftime(FMT)


def parse(name):
    return datetime.strptime(name, FMT)


def list_snapshots(root):
    """Snapshot folder names under root, oldest first."""
    try:
        names = [n for n in os.listdir(root) if SNAP_RE.match(n) and os.path.isdir(os.path.join(root, n))]
    except FileNotFoundError:
        return []
    return sorted(names)


def select_keep(names, daily, weekly, monthly):
    """Return the set of snapshot names to keep.

    Keeps the newest snapshot of each of the last `daily` days, `weekly` ISO weeks
    and `monthly` months (counting only periods that have snapshots). The newest
    snapshot is always kept. With all three at zero nothing is ever pruned.
    """
    names = sorted(names)
    if not names:
        return set()
    if not (daily or weekly or monthly):
        return set(names)
    keep = {names[-1]}
    newest_first = list(reversed(names))

    def bucket(keyfn, count):
        seen = []
        for n in newest_first:
            k = keyfn(parse(n))
            if k not in seen:
                if len(seen) >= count:
                    break
                seen.append(k)
                keep.add(n)  # newest snapshot of this period

    if daily:
        bucket(lambda d: d.date(), daily)
    if weekly:
        bucket(lambda d: d.isocalendar()[:2], weekly)
    if monthly:
        bucket(lambda d: (d.year, d.month), monthly)
    return keep


def prune(root, daily, weekly, monthly, log=lambda m: None, dry=False):
    names = list_snapshots(root)
    keep = select_keep(names, daily, weekly, monthly)
    removed = []
    for n in names:
        if n in keep:
            continue
        removed.append(n)
        if dry:
            continue
        shutil.rmtree(os.path.join(root, n), ignore_errors=False)
        log(f"Removed old snapshot {n}")
    return removed
