"""Telegram and e-mail (SMTP, HTML) notifications, plus the global settings they live in."""
import copy
import html
import json
import smtplib
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

EVENTS = ("start", "ok", "warn", "error", "stopped", "woke", "poweroff")
DEFAULTS = {
    "appearance": {"accent": "green", "neutral_title": False},
    "telegram": {"enabled": False, "token_enc": "", "chat_id": ""},
    "email": {"enabled": False, "host": "", "port": 587, "security": "starttls", "user": "",
              "password_enc": "", "sender": "", "to": ""},
    "events": {"start": False, "ok": True, "warn": True, "error": True, "stopped": False, "woke": False, "poweroff": False},
    "dry_runs": False,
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
        return _merge(DEFAULTS, self.store.settings())

    def public(self):
        c = self.cfg()
        t, e = c["telegram"], c["email"]
        return {
            "appearance": c["appearance"], "events": c["events"], "dry_runs": c["dry_runs"],
            "telegram": {"enabled": t["enabled"], "chat_id": t["chat_id"], "has_token": bool(t["token_enc"])},
            "email": {**{k: e[k] for k in ("enabled", "host", "port", "security", "user", "sender", "to")},
                      "has_password": bool(e["password_enc"])},
        }

    def update(self, body):
        c = self.cfg()
        sec = self.store.secrets
        ap = body.get("appearance") or {}
        accent = str(ap.get("accent", c["appearance"]["accent"]))
        if accent not in PRESETS and not (len(accent) == 7 and accent[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in accent[1:])):
            raise ValueError("Invalid accent colour")
        c["appearance"] = {"accent": accent, "neutral_title": bool(ap.get("neutral_title", c["appearance"]["neutral_title"]))}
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
        if em.get("password"):
            e["password_enc"] = sec.enc(em["password"])
        if "events" in body:
            c["events"] = {k: bool((body["events"] or {}).get(k, c["events"][k])) for k in EVENTS}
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
                subj, htm, txt = email_parts(kind, ctx)
                self.send_email(c["email"], subj, htm, txt)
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

    def send_email(self, e, subject, htm, txt):
        if not e.get("host") or not e.get("to"):
            raise RuntimeError("SMTP host and recipient are required")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = e.get("sender") or e.get("user") or "backup-orchestrator@localhost"
        msg["To"] = e["to"]
        msg.set_content(txt)
        msg.add_alternative(htm, subtype="html")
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
        sample = {"name": "Test profile", "mode_label": "Backup (incremental)", "route": "NAS-A:/data → NAS-B:/backup",
                  "summary": "This is a test message from Backup Orchestrator.", "files": 12, "bytes": 3 * 1024 ** 3,
                  "deleted": 0, "started": time.time() - 134, "ended": time.time(), "dry": False, "manual": True,
                  "woke": [], "poweroff": [], "output_tail": "", "dst_name": "NAS-B",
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
            self.send_email(e, *email_parts("ok", sample))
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
        rows.append(("Would delete" if dry else "Deleted", f"{st['deleted']:,}", "🗑️"))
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


def telegram_text(kind, ctx):
    head, _, mark = LOOK[kind]
    lines = [f"{mark} <b>{_x(ctx['name'])}</b> {head}"]
    if kind in ("woke", "poweroff"):
        lines.append(", ".join(_x(h) for h in (ctx.get("woke") if kind == "woke" else ctx.get("poweroff")) or []))
    if ctx.get("summary") and kind not in ("start", "woke", "poweroff"):
        lines.append(_x(ctx["summary"]))
    lines.append(f"<i>{_x(ctx.get('mode_label', ''))}{' (dry run)' if ctx.get('dry') else ''}</i> · {_x(ctx.get('route', ''))}")
    if kind in ("ok", "warn", "error", "stopped"):
        rows = stat_rows(ctx)
        if rows:
            lines.append("━━━━━━━━━━━━━━━━━")
            lines += [f"{e} <b>{_x(k)}:</b> {_x(v)}" for k, v, e in rows]
    if kind == "error" and ctx.get("output_tail"):
        lines.append("<pre>" + _x("\n".join(ctx["output_tail"].splitlines()[-6:])[-600:]) + "</pre>")
    return "\n".join(lines)


def email_parts(kind, ctx):
    head, colour, _ = LOOK[kind]
    name = ctx["name"]
    subject = f"[Backup Orchestrator] {name} {head}"
    dur = human_duration(ctx["ended"] - ctx["started"]) if ctx.get("ended") else ""
    rows = [("Profile", name), ("Type", ctx.get("mode_label", "") + (" (dry run)" if ctx.get("dry") else "")),
            ("Route", ctx.get("route", "")), ("Result", ctx.get("summary", "")),
            ("Started", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ctx["started"]))), ("Duration", dur),
            ("Trigger", "Manual" if ctx.get("manual") else "Schedule")]
    rows[5:5] = [(k, v) for k, v, _ in stat_rows(ctx) if k != "Duration"]
    if ctx.get("woke"):
        rows.append(("Hosts woken", ", ".join(ctx["woke"])))
    if ctx.get("poweroff"):
        rows.append(("Hosts powered off", ", ".join(ctx["poweroff"])))
    trs = "".join(
        f'<tr><td style="padding:8px 12px;color:#5B6472;border-bottom:1px solid #EEF1F5;white-space:nowrap">{_x(k)}</td>'
        f'<td style="padding:8px 12px;border-bottom:1px solid #EEF1F5;color:#14181F">{_x(v)}</td></tr>' for k, v in rows)
    tail = ""
    if ctx.get("output_tail") and kind in ("warn", "error"):
        tail = ('<p style="margin:20px 0 6px;font-weight:600">Last output</p><pre style="background:#14181F;color:#E6EAF0;'
                'padding:12px;border-radius:8px;font-size:12px;white-space:pre-wrap">' + _x("\n".join(ctx["output_tail"].splitlines()[-15:])) + "</pre>")
    htm = f"""<!doctype html><html><body style="margin:0;background:#F4F6F9;font-family:Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;background:#fff;border-radius:10px;overflow:hidden;border:1px solid #DDE2E9">
<tr><td style="background:{colour};color:#fff;padding:18px 24px"><div style="font-size:13px;opacity:.85">Backup Orchestrator</div>
<div style="font-size:20px;font-weight:700;margin-top:4px">{_x(name)} {_x(head)}</div></td></tr>
<tr><td style="padding:20px 24px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:14px">{trs}</table>{tail}</td></tr>
<tr><td style="padding:14px 24px;background:#F4F6F9;color:#5B6472;font-size:12px">Sent by Backup Orchestrator</td></tr>
</table></td></tr></table></body></html>"""
    txt = f"{name} {head}\n\n" + "\n".join(f"{k}: {v}" for k, v in rows)
    if ctx.get("output_tail") and kind in ("warn", "error"):
        txt += "\n\nLast output:\n" + "\n".join(ctx["output_tail"].splitlines()[-15:])
    return subject, htm, txt
