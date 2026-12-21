"""The exact commands a profile runs. The runner executes these and the profile dialog shows them,
so what you read before saving is what happens."""
import shlex

RS_BASE = ["rsync", "-rltD", "--modify-window=2", "--no-inc-recursive"]


def _excludes(p):
    return list(p.get("excludes") or [])


def rsync_argv(p, s, d, dry, files_from=None):
    argv = list(RS_BASE) + [f"--exclude={x}" for x in _excludes(p)]
    if dry:
        argv.append("--dry-run")
    if p["mode"] == "sync":
        argv.append("--delete")
    if p["mode"] == "move":
        argv += [f"--files-from={files_from}", "--remove-source-files"]
        if p.get("verify"):
            argv.append("--checksum")
    return argv + [s, d]


def rclone_argv(p, s, d, dry):
    mode = p["mode"]
    if mode == "mirror":
        conflict = {"newer": "newer", "a": "path1", "b": "path2"}[p["conflict"]]
        argv = ["rclone", "bisync", s, d, "--conflict-resolve", conflict, "--conflict-loser", "num",
                "--max-delete", "50", "--resilient", "--recover", "--create-empty-src-dirs"]
        if not (p.get("runtime") or {}).get("bisync_init"):
            argv.append("--resync")
    elif mode == "move":
        argv = ["rclone", "move", s, d, "--min-age", f"{int(p['older_than_days'])}d"]
        if p.get("verify"):
            argv.append("--checksum")
    else:
        argv = ["rclone", "sync" if mode == "sync" else "copy", s, d]
    argv += ["-v", "--stats", "2s", "--stats-one-line", "--stats-log-level", "NOTICE"]
    argv += [x for e in _excludes(p) for x in ("--exclude", e)]
    if dry:
        argv.append("--dry-run")
    return argv


def snap_argv(p, s, part, link_dest, dry):
    argv = list(RS_BASE) + [f"--exclude={x}" for x in _excludes(p)]
    if link_dest:
        argv.append(f"--link-dest={link_dest}")
    if dry:
        argv.append("--dry-run")
    return argv + [s, part]


def join(argv):
    return shlex.join(argv)


def preview(p, src_label, dst_label):
    """What a run will execute, with repository names instead of mount paths. Returns {command, notes}."""
    sp, dp = "/" + p["src"]["path"].strip("/"), "/" + p["dst"]["path"].strip("/")
    s = f"{src_label}:{sp.rstrip('/')}/"
    d = f"{dst_label}:{dp.rstrip('/')}/"
    mode, notes = p["mode"], []
    if mode == "archive":
        return {"command": "", "notes": [
            f"Packs {s} into a dated .tar.gz in {d} (done by the app itself, no external command).",
            "A dry run lists what would be packed and writes nothing."]}
    if mode == "snap":
        part = f"{dst_label}:{dp.rstrip('/')}/.partial-<date>/"
        argv = snap_argv(p, s, part, f"{dst_label}:{dp.rstrip('/')}/<previous snapshot>", False)
        notes.append("--link-dest is only added when an earlier snapshot exists: unchanged files become hard links, so they take no extra space.")
        notes.append("When the copy finishes, the folder is renamed to the snapshot date and old snapshots are pruned by the retention rules.")
    elif p["engine"] == "rsync":
        argv = rsync_argv(p, s, d, False, files_from=f"<files older than {p.get('older_than_days')} days>")
        if mode == "sync":
            notes.append("--delete removes files from the destination that are not in the source. Review a dry run first.")
        if mode == "move":
            notes.append("--remove-source-files deletes each file from the source after it was copied.")
    else:
        argv = rclone_argv(p, s, d, False)
        if mode == "mirror":
            notes.append("--resync is added only on the first run, to build the baseline. Changes then flow both ways.")
    notes.append("A dry run adds --dry-run and changes nothing.")
    return {"command": join(argv), "notes": notes}
