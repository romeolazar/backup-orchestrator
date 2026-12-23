"""Telegram and e-mail (SMTP, HTML) notifications, plus the global settings they live in."""
import copy
import html
import json
import os
import smtplib
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

EVENTS = ("start", "ok", "warn", "error", "stopped", "woke", "poweroff", "space")
DEFAULTS = {
    "appearance": {"accent": "green", "traffic_bars": False},
    "telegram": {"enabled": False, "token_enc": "", "chat_id": ""},
    "email": {"enabled": False, "host": "", "port": 587, "security": "starttls", "user": "",
              "password_enc": "", "sender": "", "to": "", "attach_log": "problems"},
    "events": {"start": False, "ok": True, "warn": True, "error": True, "stopped": False, "woke": False, "poweroff": False, "space": True},
    "dry_runs": False,
    "space_alert": 90,  # percent used at which a repository is reported as almost full; 0 = never
}
PRESETS = ("green", "teal", "blue", "purple", "orange", "pink")

# kind -> (headline, colour, telegram marker)
LOOK = {
    "start": ("started", "#0D4A8F", "▶️"),
    "ok": ("finished successfully", "#14663B", "✅"),
    "warn": ("finished with warnings", "#9A5B00", "⚠️"),
    "error": ("failed", "#B42318", "❌"),
    "stopped": ("was stopped", "#5B6472", "⏹"),
    "woke": ("woke a standby host", "#0D4A8F", "⏰"),
    "poweroff": ("powered a host off", "#5B6472", "🔌"),
    "space": ("is almost full", "#9A5B00", "💾"),
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def human_bytes(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def human_duration(s):
    s = int(s)
    h, r = divmod(s, 3600)
    m, sec = divmod(r, 60)
    return f"{h} h {m} min" if h else f"{m} min {sec} s" if m else f"{sec} s"


class Notifier:
    def __init__(self, store, log):
        self.store, self.log = store, log

    # ---- settings -----------------------------------------------------
    def cfg(self):
        saved = self.store.settings()
        ap = saved.get("appearance") or {}
        if "traffic_bars" not in ap and ap.get("neutral_bars"):  # name used up to 0.4.9
            ap["traffic_bars"] = True
        c = _merge(DEFAULTS, saved)
        c["appearance"] = {k: c["appearance"][k] for k in DEFAULTS["appearance"]}
        return c

    def public(self):
        c = self.cfg()
        t, e = c["telegram"], c["email"]
        return {
            "appearance": c["appearance"], "events": c["events"], "dry_runs": c["dry_runs"], "space_alert": c["space_alert"],
            "telegram": {"enabled": t["enabled"], "chat_id": t["chat_id"], "has_token": bool(t["token_enc"])},
            "email": {**{k: e[k] for k in ("enabled", "host", "port", "security", "user", "sender", "to", "attach_log")},
                      "has_password": bool(e["password_enc"])},
        }

    def update(self, body):
        c = self.cfg()
        sec = self.store.secrets
        ap = body.get("appearance") or {}
        accent = str(ap.get("accent", c["appearance"]["accent"]))
        if accent not in PRESETS and not (len(accent) == 7 and accent[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in accent[1:])):
            raise ValueError("Invalid accent colour")
        c["appearance"] = {"accent": accent, "traffic_bars": bool(ap.get("traffic_bars", c["appearance"]["traffic_bars"]))}
        tg = body.get("telegram") or {}
        c["telegram"]["enabled"] = bool(tg.get("enabled", c["telegram"]["enabled"]))
        c["telegram"]["chat_id"] = str(tg.get("chat_id", c["telegram"]["chat_id"])).strip()
        if tg.get("token"):
            c["telegram"]["token_enc"] = sec.enc(str(tg["token"]).strip())
        em = body.get("email") or {}
        e = c["email"]
        e["enabled"] = bool(em.get("enabled", e["enabled"]))
        for k in ("host", "user", "sender", "to"):
            if k in em:
                e[k] = str(em[k]).strip()
        if "port" in em:
            try:
                e["port"] = int(em["port"])
            except (TypeError, ValueError):
                raise ValueError("SMTP port must be a number")
        if "security" in em:
            if em["security"] not in ("none", "starttls", "ssl"):
                raise ValueError("Invalid SMTP security")
            e["security"] = em["security"]
        if "attach_log" in em:
            if em["attach_log"] not in ("never", "problems", "always"):
                raise ValueError("Invalid log attachment choice")
            e["attach_log"] = em["attach_log"]
        if em.get("password"):
            e["password_enc"] = sec.enc(em["password"])
        if "events" in body:
            c["events"] = {k: bool((body["events"] or {}).get(k, c["events"][k])) for k in EVENTS}
        if "space_alert" in body:
            try:
                pct = int(body["space_alert"] or 0)
            except (TypeError, ValueError):
                raise ValueError("The space alert must be a percentage")
            if pct and not 50 <= pct <= 99:
                raise ValueError("The space alert must be between 50 and 99 percent, or 0 to turn it off")
            c["space_alert"] = pct
        if "dry_runs" in body:
            c["dry_runs"] = bool(body["dry_runs"])
        self.store.set_settings(c)
        return self.public()

    # ---- sending ------------------------------------------------------
    def notify(self, kind, ctx):
        """Fire and forget: never blocks or breaks a job."""
        threading.Thread(target=self._dispatch, args=(kind, ctx), daemon=True, name="notify").start()

    def _dispatch(self, kind, ctx):
        c = self.cfg()
        if not c["events"].get(kind) or (ctx.get("dry") and not c["dry_runs"]):
            return
        if c["telegram"]["enabled"]:
            try:
                self.send_telegram(c["telegram"], telegram_text(kind, ctx))
            except Exception as e:  # noqa: BLE001
                self.log.warn(f"Telegram notification failed: {e}", ctx.get("name"))
        if c["email"]["enabled"]:
            try:
                att = log_attachment(kind, ctx, c["email"].get("attach_log", "problems"))
                subj, htm, txt = email_parts(kind, {**ctx, "attached": att[0] if att else ""})
                self.send_email(c["email"], subj, htm, txt, att)
            except Exception as e:  # noqa: BLE001
                self.log.warn(f"E-mail notification failed: {e}", ctx.get("name"))

    def send_telegram(self, t, text):
        token = self.store.secrets.dec(t.get("token_enc"))
        if not token or not t.get("chat_id"):
            raise RuntimeError("Telegram bot token and chat ID are required")
        data = urllib.parse.urlencode({"chat_id": t["chat_id"], "text": text, "parse_mode": "HTML",
                                       "disable_web_page_preview": "true"}).encode()
        try:
            with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=20) as r:
                r.read()
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read()).get("description", "")
            except Exception:  # noqa: BLE001
                detail = ""
            raise RuntimeError(f"Telegram answered {e.code}: {detail}")

    def telegram_chats(self, token):
        """Chats that recently wrote to the bot (to find the chat ID)."""
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20) as r:
            data = json.load(r)
        seen = {}
        for u in data.get("result", []):
            ch = (u.get("message") or u.get("channel_post") or {}).get("chat") or (u.get("my_chat_member") or {}).get("chat")
            if ch:
                seen[ch["id"]] = ch.get("title") or ch.get("username") or ch.get("first_name") or str(ch["id"])
        return [{"id": str(k), "name": v} for k, v in seen.items()]

    def send_email(self, e, subject, htm, txt, attachment=None):
        if not e.get("host") or not e.get("to"):
            raise RuntimeError("SMTP host and recipient are required")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = e.get("sender") or e.get("user") or "backup-orchestrator@localhost"
        msg["To"] = e["to"]
        msg.set_content(txt)
        msg.add_alternative(htm, subtype="html")
        if f"cid:{LOGO_CID}" in htm:  # inline image: mail programs do not show SVG or remote pictures reliably
            with open(LOGO_FILE, "rb") as f:
                msg.get_payload()[-1].add_related(f.read(), "image", "png", cid=f"<{LOGO_CID}>", disposition="inline", filename="logo.png")
        if attachment:
            msg.add_attachment(attachment[1].encode("utf-8", "replace"), maintype="text", subtype="plain", filename=attachment[0])
        port, sec = int(e.get("port") or 587), e.get("security", "starttls")
        ctx = ssl.create_default_context()
        if sec == "ssl":
            smtp = smtplib.SMTP_SSL(e["host"], port, timeout=25, context=ctx)
        else:
            smtp = smtplib.SMTP(e["host"], port, timeout=25)
        with smtp:
            smtp.ehlo()
            if sec == "starttls":
                smtp.starttls(context=ctx)
                smtp.ehlo()
            if e.get("user"):
                smtp.login(e["user"], self.store.secrets.dec(e.get("password_enc")))
            smtp.send_message(msg)

    def test(self, channel, body):
        """Send a sample message with unsaved form values merged over the saved ones."""
        c = self.cfg()
        sample = {"name": "Test profile", "mode_label": "Incremental", "route": "NAS-A:/data → NAS-B:/backup",
                  "summary": "This is a test message from Backup Orchestrator.", "files": 12, "bytes": 3 * 1024 ** 3,
                  "deleted": 0, "started": time.time() - 134, "ended": time.time(), "dry": False, "manual": True,
                  "woke": [], "poweroff": [], "output_tail": "", "output": "Sample log line 1\nSample log line 2\n", "dst_name": "NAS-B",
                  "stats": {"total_size": 1.2 * 1024 ** 4, "total_files": 6579, "transferred": 472, "deleted": 3,
                            "failed": 0, "speed": 73283153.0, "free": 2.3 * 1024 ** 4, "disk_total": 8 * 1024 ** 4}}
        if channel == "telegram":
            t = dict(c["telegram"])
            tg = body.get("telegram") or {}
            if tg.get("token"):
                t["token_enc"] = self.store.secrets.enc(tg["token"])
            if "chat_id" in tg:
                t["chat_id"] = str(tg["chat_id"]).strip()
            self.send_telegram(t, telegram_text("ok", sample))
        elif channel == "email":
            e = dict(c["email"])
            em = body.get("email") or {}
            for k in ("host", "user", "sender", "to", "security"):
                if k in em:
                    e[k] = em[k]
            if "port" in em:
                e["port"] = em["port"]
            if em.get("password"):
                e["password_enc"] = self.store.secrets.enc(em["password"])
            att = log_attachment("ok", sample, e.get("attach_log", "problems"))
            self.send_email(e, *email_parts("ok", {**sample, "attached": att[0] if att else ""}), att)
        else:
            raise ValueError("Unknown channel")


# ---- message builders ---------------------------------------------------------
def _x(s):
    return html.escape(str(s if s is not None else ""))


def stat_rows(ctx):
    """(label, value, emoji) for the run statistics we know about."""
    st = ctx.get("stats") or {}
    dry = bool(ctx.get("dry"))  # a dry run changes nothing: say what would happen, and skip the meaningless speed
    rows = []
    if st.get("total_size") is not None:
        rows.append(("Total source size", human_bytes(st["total_size"]), "📦"))
    if st.get("total_files") is not None:
        rows.append(("Total files", f"{st['total_files']:,}", "📂"))
    if st.get("transferred") is not None and (st["transferred"] or st.get("total_files") is not None):
        rows.append(("Would transfer" if dry else "Transferred", f"{st['transferred']:,}", "🆕"))
    if st.get("deleted"):
        rows.append(("Would delete" if dry else "Deleted", f"{st['deleted']:,}" + deleted_detail(st), "🗑️"))
    if st.get("failed"):
        rows.append(("Failed", f"{st['failed']:,}", "⚠️"))
    if ctx.get("bytes"):
        rows.append(("Would send" if dry else "Data sent", human_bytes(ctx["bytes"]), "📊"))
    if st.get("speed") and not dry:
        rows.append(("Speed", human_bytes(st["speed"]) + "/s", "🚀"))
    if ctx.get("ended") and ctx.get("started"):
        rows.append(("Duration", human_duration(ctx["ended"] - ctx["started"]), "⏱️"))
    if st.get("free") is not None and st.get("disk_total"):
        used = round(100 * (st["disk_total"] - st["free"]) / st["disk_total"])
        rows.append((f"{ctx.get('dst_name') or 'Destination'} free space", f"{human_bytes(st['free'])} ({used}% used)", "💾"))
    return rows


def deleted_detail(st):
    return f" ({st['deleted_files']:,} files, {st['deleted_dirs']:,} folders)" if st.get("deleted_dirs") else ""


def deleted_sample(ctx, limit):
    """The first deletions (names only), or [] when there is nothing to list."""
    st = ctx.get("stats") or {}
    return [x for x in (st.get("deleted_sample") or [])][:limit] if st.get("deleted") else []


def telegram_text(kind, ctx):
    """Short, sectioned message: headline, route, what needs attention, key numbers, details."""
    head, _, mark = LOOK[kind]
    st = ctx.get("stats") or {}
    dry = bool(ctx.get("dry"))
    out = [f"{mark} <b>{_x(ctx['name'])}</b> {head}",
           f"<i>{_x(ctx.get('mode_label', ''))}{' (dry run)' if dry else ''}</i> · {_x(ctx.get('route', ''))}"]
    if kind in ("woke", "poweroff"):
        out += ["", ", ".join(_x(h) for h in (ctx.get("woke") if kind == "woke" else ctx.get("poweroff")) or [])]
        return "\n".join(out)
    if kind == "start":
        return "\n".join(out)
    if kind == "space":
        return "\n".join(out + ["", _x(ctx.get("summary", ""))])
    if ctx.get("summary") and kind in ("warn", "error", "stopped") and not (st.get("attention") and kind == "warn"):
        out += ["", _x(ctx["summary"])]
    if st.get("attention") and kind in ("ok", "warn", "error"):
        out += ["", "🛠️ <b>Needs manual action</b>"] + [f"• {_x(t)}" for t in st["attention"]]
    if kind in ("ok", "warn", "error", "stopped"):
        lines = []
        if st.get("transferred") is not None and (st["transferred"] or st.get("total_files") is not None):
            size = f" · {human_bytes(ctx['bytes'])}" if ctx.get("bytes") else ""
            lines.append(f"🆕 <b>{st['transferred']:,}</b> {'to transfer' if dry else 'transferred'}{size}")
        if st.get("deleted"):
            lines.append(f"🗑️ <b>{st['deleted']:,}</b> {'would be deleted' if dry else 'deleted'}{deleted_detail(st)}")
        if st.get("failed"):
            lines.append(f"⚠️ <b>{st['failed']:,}</b> failed")
        timing = []
        if ctx.get("ended") and ctx.get("started"):
            timing.append(f"⏱️ {human_duration(ctx['ended'] - ctx['started'])}")
        if st.get("speed") and not dry:
            timing.append(f"🚀 {human_bytes(st['speed'])}/s")
        if timing:
            lines.append(" · ".join(timing))
        if st.get("free") is not None and st.get("disk_total"):
            used = round(100 * (st["disk_total"] - st["free"]) / st["disk_total"])
            lines.append(f"💾 {_x(ctx.get('dst_name') or 'Destination')}: {human_bytes(st['free'])} free ({used}% used)")
        if st.get("total_size") is not None:
            files = f" · {st['total_files']:,} files" if st.get("total_files") is not None else ""
            lines.append(f"📦 Source: {human_bytes(st['total_size'])}{files}")
        if ctx.get("summary") and kind == "ok" and st.get("transferred") is None:
            out += ["", _x(ctx["summary"])]
        if lines:
            out += [""] + lines
    sample = deleted_sample(ctx, 8) if kind in ("ok", "warn", "stopped") else []
    if sample:
        total = st.get("deleted", len(sample))
        title = "Would delete" if dry else "Deleted"
        more = f"\n... and {total - len(sample):,} more" if total > len(sample) else ""
        out += ["", f"<b>{title}, first {len(sample)}:</b>", "<pre>" + _x("\n".join(x[:70] for x in sample) + more) + "</pre>"]
    if kind == "error" and ctx.get("output_tail"):
        out += ["", "<pre>" + _x("\n".join(ctx["output_tail"].splitlines()[-6:])[-600:]) + "</pre>"]
    return "\n".join(out)


def log_attachment(kind, ctx, mode):
    """(filename, text) with the run output, or None. mode: never | problems | always."""
    out = (ctx.get("output") or "").strip()
    if not out or kind not in ("ok", "warn", "error", "stopped") or mode == "never":
        return None
    if mode == "problems" and kind == "ok":
        return None
    slug = "-".join("".join(ch if ch.isalnum() else " " for ch in ctx["name"]).lower().split()) or "run"
    stamp = time.strftime("%Y%m%d-%H%M", time.localtime(ctx["started"]))
    head = (f"{ctx['name']} - {LOOK[kind][0]}\n{ctx.get('mode_label', '')}{' (dry run)' if ctx.get('dry') else ''} - {ctx.get('route', '')}\n"
            f"Started {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ctx['started']))}\n{'-' * 60}\n")
    return f"{slug}-{stamp}.log", head + out[-400000:] + "\n"


EVENT_LABEL = {"start": "Started", "ok": "Finished successfully", "warn": "Finished with warnings", "error": "Failed",
        "stopped": "Stopped", "woke": "Host woken", "poweroff": "Host powered off", "space": "Almost full"}
LOGO_CID = "bo-logo"
LOGO_FILE = os.path.join(os.path.dirname(__file__), "static", "email-logo.png")
# The app's font. Apple Mail loads it from Google Fonts; Gmail and Outlook ignore that and use the monospace fallbacks.
FONT = "'JetBrains Mono',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
FONT_LINK = '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600;700&amp;display=swap">'


def _tile(label, value, sub=""):
    sub_html = f'<div style="font:12px {FONT};color:#6B7585;margin-top:2px">{_x(sub)}</div>' if sub else ""
    return (f'<td width="33%" valign="top" style="padding:6px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="background:#F6F8FB;border:1px solid #E3E8EF;border-radius:10px"><tr><td style="padding:12px 14px">'
            f'<div style="font:600 11px {FONT};letter-spacing:.06em;text-transform:uppercase;color:#6B7585">{_x(label)}</div>'
            f'<div style="font:700 20px {FONT};color:#10151C;margin-top:4px">{_x(value)}</div>{sub_html}'
            f'</td></tr></table></td>')


def email_parts(kind, ctx):
    head, colour, _ = LOOK[kind]
    label = EVENT_LABEL[kind]
    name = ctx["name"]
    subject = f"[Backup Orchestrator] {name} {head}"
    finished = kind in ("ok", "warn", "error", "stopped")
    dur = human_duration(ctx["ended"] - ctx["started"]) if ctx.get("ended") else ""
    dry = bool(ctx.get("dry"))
    st = ctx.get("stats") or {}

    # headline numbers
    tiles = []
    if finished:
        if st.get("transferred") is not None:
            tiles.append(("Would transfer" if dry else "Transferred", f"{st['transferred']:,}", "files"))
        if ctx.get("bytes"):
            tiles.append(("Would send" if dry else "Data sent", human_bytes(ctx["bytes"]), ""))
        if st.get("deleted"):
            tiles.append(("Would delete" if dry else "Deleted", f"{st['deleted']:,}",
                          f"{st['deleted_files']:,} files, {st['deleted_dirs']:,} folders" if st.get("deleted_dirs") else "files"))
        if st.get("failed"):
            tiles.append(("Failed", f"{st['failed']:,}", "files"))
        if dur:
            tiles.append(("Duration", dur, ""))
        if st.get("speed") and not dry:
            tiles.append(("Speed", human_bytes(st["speed"]) + "/s", ""))
        if st.get("total_size") is not None:
            tiles.append(("Source", human_bytes(st["total_size"]), f"{st['total_files']:,} files" if st.get("total_files") is not None else ""))
    rows_html = ""
    for i in range(0, len(tiles), 3):
        chunk = tiles[i:i + 3]
        cells = "".join(_tile(*t) for t in chunk) + '<td width="33%" style="padding:6px"></td>' * (3 - len(chunk))
        rows_html += f"<tr>{cells}</tr>"
    tiles_html = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:4px -6px 0">{rows_html}</table>' if rows_html else "")

    # destination space bar
    space = ""
    if finished and st.get("free") is not None and st.get("disk_total"):
        used = max(0, min(100, round(100 * (st["disk_total"] - st["free"]) / st["disk_total"])))
        bar = "#B42318" if used >= 90 else "#9A5B00" if used >= 80 else colour
        space = (f'<div style="margin-top:18px;font:600 12px {FONT};color:#3B4350">{_x(ctx.get("dst_name") or "Destination")} free space: '
                 f'<span style="color:#10151C">{_x(human_bytes(st["free"]))}</span> of {_x(human_bytes(st["disk_total"]))} ({used}% used)</div>'
                 f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:6px"><tr>'
                 f'<td width="{used}%" height="8" style="background:{bar};border-radius:4px"></td><td height="8" style="background:#E3E8EF;border-radius:4px"></td></tr></table>')

    # details
    details = [("Profile", name), ("Type", ctx.get("mode_label", "") + (" (dry run)" if dry else "")), ("Route", ctx.get("route", ""))]
    if finished and ctx.get("summary"):
        details.append(("Result", ctx["summary"]))
    details += [("Started", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ctx["started"]))),
                ("Trigger", "Manual" if ctx.get("manual") else "Schedule")]
    if ctx.get("woke"):
        details.append(("Hosts woken", ", ".join(ctx["woke"])))
    if ctx.get("poweroff"):
        details.append(("Hosts powered off", ", ".join(ctx["poweroff"])))
    if kind == "space":
        details = [("Repository", name), ("Address", ctx.get("route", "")), ("Space", ctx.get("summary", ""))]
    drows = "".join(
        f'<tr><td style="padding:9px 0;width:130px;font:13px {FONT};color:#6B7585;border-bottom:1px solid #EEF1F5" valign="top">{_x(k)}</td>'
        f'<td style="padding:9px 0;font:13px {FONT};color:#10151C;border-bottom:1px solid #EEF1F5;word-break:break-word">{_x(v)}</td></tr>' for k, v in details)

    tail = ""
    if ctx.get("output_tail") and kind in ("warn", "error"):
        lines = "\n".join(ctx["output_tail"].splitlines()[-15:])
        tail = (f'<div style="margin-top:22px;font:600 12px {FONT};letter-spacing:.06em;text-transform:uppercase;color:#6B7585">Last lines of the log</div>'
                f'<pre style="margin:8px 0 0;background:#0F1318;color:#D8DEE9;padding:14px;border-radius:10px;font:12px/1.55 {FONT};white-space:pre-wrap;word-break:break-word">{_x(lines)}</pre>')
    sample = deleted_sample(ctx, 20) if finished and kind != "error" else []
    if sample:
        total = st.get("deleted", len(sample))
        more = f"\n... and {total - len(sample):,} more" if total > len(sample) else ""
        tail += (f'<div style="margin-top:22px;font:600 12px {FONT};letter-spacing:.06em;text-transform:uppercase;color:#6B7585">'
                 f'{"Would be deleted" if dry else "Deleted"}, first {len(sample)}</div>'
                 f'<pre style="margin:8px 0 0;background:#0F1318;color:#D8DEE9;padding:14px;border-radius:10px;font:12px/1.55 {FONT};'
                 f'white-space:pre-wrap;word-break:break-word">{_x(chr(10).join(sample) + more)}</pre>')
    if st.get("attention") and finished:
        items = "".join(f'<li style="margin:4px 0">{_x(t)}</li>' for t in st["attention"])
        tail = (f'<div style="margin-top:18px;padding:14px 16px;background:#FCEFD2;border:1px solid #E8C97A;border-radius:10px;font:13px {FONT};color:#5C3A00">'
                f'<div style="font:700 13px {FONT};margin-bottom:4px">Needs manual action</div><ul style="margin:6px 0 0;padding-left:18px">{items}</ul></div>') + tail
    note = ""
    if ctx.get("attached"):
        note = f'<div style="margin-top:14px;font:12px {FONT};color:#6B7585">The full log is attached: {_x(ctx["attached"])}</div>'

    htm = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{FONT_LINK}</head>
<body style="margin:0;background:#EEF1F5;font-family:{FONT}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="640" cellpadding="0" cellspacing="0" style="max-width:640px;width:100%;background:#FFFFFF;border-radius:14px;overflow:hidden;border:1px solid #DDE2E9">
<tr><td bgcolor="{colour}" style="background:{colour};padding:18px 28px">
<table role="presentation" cellpadding="0" cellspacing="0"><tr>
<td width="56" valign="middle"><img src="cid:{LOGO_CID}" width="56" height="56" alt="" style="display:block;border:0"></td>
<td valign="middle" style="padding-left:16px">
<div style="font:700 19px {FONT};color:#FFFFFF">Backup Orchestrator</div>
<div style="font:600 14px {FONT};color:#FFFFFF;margin-top:4px">{_x(label)}{' · dry run' if dry else ''}</div>
</td></tr></table></td></tr>
<tr><td style="padding:22px 28px 6px"><div style="font:700 24px {FONT};color:#10151C">{_x(name)}</div></td></tr>
<tr><td style="padding:12px 28px 4px">{tiles_html}{space}</td></tr>
<tr><td style="padding:16px 28px 8px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{drows}</table>{tail}{note}</td></tr>
<tr><td style="padding:16px 28px;background:#F6F8FB;border-top:1px solid #E3E8EF;font:12px {FONT};color:#6B7585">Sent by Backup Orchestrator {_x(ctx.get("version", ""))}</td></tr>
</table></td></tr></table></body></html>"""

    lines_txt = [f"Backup Orchestrator: {name} - {label}{' (dry run)' if dry else ''}", ""]
    lines_txt += [f"{k}: {v}" for k, v in details]
    for label, value, sub in tiles:
        lines_txt.append(f"{label}: {value}{' ' + sub if sub else ''}")
    if finished and st.get("free") is not None and st.get("disk_total"):
        lines_txt.append(f"{ctx.get('dst_name') or 'Destination'} free space: {human_bytes(st['free'])} of {human_bytes(st['disk_total'])}")
    for t in (st.get("attention") or []) if finished else []:
        lines_txt.append("NEEDS MANUAL ACTION: " + t)
    if finished and deleted_sample(ctx, 20):
        lines_txt.append(f"{'Would be deleted' if dry else 'Deleted'}, first items: " + "; ".join(deleted_sample(ctx, 10)))
    txt = "\n".join(lines_txt)
    if ctx.get("output_tail") and kind in ("warn", "error"):
        txt += "\n\nLast lines of the log:\n" + "\n".join(ctx["output_tail"].splitlines()[-15:])
    if ctx.get("attached"):
        txt += f"\n\nThe full log is attached: {ctx['attached']}"
    return subject, htm, txt
