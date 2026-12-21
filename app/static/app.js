"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const MODES = {
  backup: {
    label: "Backup (incremental)", engines: ["rsync", "rclone"],
    title: "Backup (incremental)",
    lines: [
      "Copies new and changed files from the source to the destination.",
      "Nothing is ever deleted in the destination: a file you remove from the source stays in the backup.",
      "Smallest and safest option. Runs as often as you set below.",
    ],
  },
  snap: {
    label: "Backup with snapshots", engines: ["rsync"],
    title: "Backup with snapshots",
    lines: [
      "Each run creates a dated folder in the destination, for example 2026-12-21_023000.",
      "Files that did not change are hard-linked to the previous snapshot, so only changes use extra space, yet every snapshot looks like a full copy.",
      "Old snapshots are removed by the retention rule: it keeps the newest snapshot of each of the last N days, weeks and months. If you run several times a day, only the last one of each day is kept. The newest snapshot is never removed.",
      "The destination must support hard links: local disks and NFS do; an SMB share only if its server does (Samba on ext4 or btrfs does).",
    ],
  },
  sync: {
    label: "Sync (one-way)", engines: ["rsync", "rclone"],
    title: "Sync (one-way)",
    lines: [
      "Makes the destination an exact copy of the source.",
      "Files deleted or renamed in the source are also deleted in the destination.",
      "Anything changed directly in the destination is overwritten.",
      "The first run is always a dry run: it lists what would happen and changes nothing. Scheduled runs wait until you have run it.",
    ],
  },
  mirror: {
    label: "Two-way mirror", engines: ["rclone"],
    title: "Two-way mirror",
    lines: [
      "Changes on either side are copied to the other side, including deletions and renames.",
      "If the same file changed on both sides, the conflict rule decides which version wins. The other version is renamed, not deleted.",
      "Aborts if more than 50% of the files would be deleted (protects against an empty or unmounted side).",
      "The first run is a dry run. The first real run then builds a baseline by merging both sides without deleting anything.",
    ],
  },
  move: {
    label: "Move / archive", engines: ["rsync", "rclone"],
    title: "Move / archive",
    lines: [
      "Copies files older than the chosen age from the source to the destination.",
      "Each file is deleted from the source only after it was transferred successfully. With 'Verify with checksums' on, files are compared by checksum instead of size and time.",
      "Newer files stay where they are. Empty folders are left behind in the source.",
      "Use it to free space on your main NAS by archiving old files to a cheaper or offline one.",
      "The first run is always a dry run: it lists the files that would be moved and changes nothing.",
    ],
  },
};
const INTERVAL_LABEL = { 5: "Every 5 min", 15: "Every 15 min", 30: "Every 30 min", 60: "Every 60 min", 120: "Every 120 min", off: "Manual only" };

let S = { sources: [], profiles: [], transfers: [], now: 0 };
let logLevel = "All", logProfile = "";
const lastHtml = {};

// ---------- helpers ----------
async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  let data = null;
  try { data = await r.json(); } catch (e) { /* empty */ }
  if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
  return data;
}
function toast(msg) {
  const d = document.createElement("div"); d.textContent = msg; $("#toast").append(d);
  setTimeout(() => d.remove(), 5000);
}
function setHtml(id, html) { if (lastHtml[id] !== html) { lastHtml[id] = html; $(id).innerHTML = html; } }
function ago(ts) {
  const s = Math.max(0, S.now - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
function inTime(ts) {
  const s = ts - S.now;
  if (s < 60) return "in <1 min";
  if (s < 3600) return `in ${Math.round(s / 60)} min`;
  if (s < 86400) return `in ${Math.round(s / 3600)} h`;
  return `in ${Math.round(s / 86400)} d`;
}
function bytes(n) {
  const u = ["B", "KB", "MB", "GB", "TB", "PB"]; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i > 1 ? 1 : 0)} ${u[i]}`;
}
const clock = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour12: false });
const srcName = (id) => (S.sources.find((s) => s.id === id) || { name: "?" }).name;

// ---------- render ----------
const STATUS = {
  mounted: ["Mounted", "ok"], online: ["Online", "ok"], available: ["Available", "ok"],
  standby: ["Standby", "idle"], waking: ["Waking…", "run"], checking: ["Checking…", "idle"],
  offline: ["Offline", "err"], missing: ["Folder missing", "err"],
};
function addr(s) {
  return s.type === "smb" ? `//${s.host}/${s.share}` : s.type === "nfs" ? `${s.host}:${s.share}` : s.path;
}
function renderSources() {
  if (!S.sources.length) return `<div class="card empty" style="flex:1">No sources yet. Add an SMB share, an NFS export or a local folder to begin.</div>`;
  return S.sources.map((s) => {
    const [label, cls] = STATUS[s.status] || [s.status, "idle"];
    const type = s.type === "local" ? "Local" : `${s.type.toUpperCase()} ${s.version}`;
    let power = s.type === "local" ? "Docker host" : "Always on";
    if (s.wol && s.wol.enabled) power = s.poweroff.enabled ? "WoL · power-off after job" : "WoL";
    const u = s.usage;
    const usage = u ? `<div><div class="split small mute" style="margin-bottom:6px"><span>Used</span><span>${bytes(u.used)} / ${bytes(u.total)}</span></div>
      <div class="track" style="height:6px"><div class="fill" style="width:${Math.min(100, Math.round(u.used / u.total * 100))}%"></div></div></div>`
      : `<div class="small mute">Usage shows after the first mount</div>`;
    return `<div class="card">
      <div class="split"><div style="min-width:0"><h3 style="font:600 16px Inter,sans-serif">${esc(s.name)}</h3>
        <div class="mono small" style="margin-top:4px;word-break:break-all;color:var(--ink2)">${esc(addr(s))}</div></div>
        <span class="badge b-${cls}">${label}</span></div>
      <div class="row" style="gap:6px"><span class="badge b-run">${esc(type)}</span><span class="badge ${power.startsWith("WoL") ? "b-warn" : "b-idle"}">${esc(power)}</span></div>
      ${usage}
      <div class="row"><button class="btn sm" data-act="test-source" data-id="${s.id}">Test</button><button class="btn sm" data-act="edit-source" data-id="${s.id}">Edit</button></div>
    </div>`;
  }).join("");
}
function renderTransfers() {
  return S.transfers.map((t) => {
    const w = t.pct == null ? 0 : t.pct;
    return `<div class="card">
      <div class="split"><div><h3 style="font:600 16px Inter,sans-serif">${esc(t.name)} ${t.dry ? '<span class="badge b-warn">dry run</span>' : ""}</h3>
        <div class="mono small" style="margin-top:4px;color:var(--ink2)">${esc(t.route)} · ${esc(t.engine)}</div></div>
        <button class="btn sm" data-act="stop" data-id="${t.id}">Stop</button></div>
      <div><div class="split" style="font-weight:600;margin-bottom:6px"><span>${esc(t.phase)}</span><span>${t.pct == null ? "" : t.pct + "%"}</span></div>
        <div class="track" style="height:10px"><div class="fill ${t.pct == null ? "indet" : ""}" style="width:${w}%"></div></div></div>
      <div class="mono small" style="line-height:1.7;color:var(--ink2)">${esc(t.file || " ")}<br>${esc([t.done, t.speed, t.eta && "ETA " + t.eta].filter(Boolean).join(" · ") || " ")}</div>
    </div>`;
  }).join("");
}
function lastRunBadge(p) {
  const r = p.last_run;
  if (p.active) return `<span class="badge b-run">Running now</span>`;
  if (p.needs_dry_run && !r) return `<span class="badge b-warn">Needs dry run</span>`;
  if (!r) return `<span class="badge b-idle">Never run</span>`;
  const cls = { ok: "ok", warn: "warn", error: "err", stopped: "idle" }[r.status] || "idle";
  const word = { ok: "OK", warn: "Warning", error: "Failed", stopped: "Stopped" }[r.status] || r.status;
  return `<button class="link" data-act="run-output" data-id="${r.id}" title="Show output"><span class="badge b-${cls}">${word}${r.dry ? " (dry)" : ""} · ${ago(r.ended)}</span></button>`;
}
function renderProfiles() {
  if (!S.profiles.length) return `<div class="empty">No profiles yet. A profile says what to copy from one source to another, and when.</div>`;
  const rows = S.profiles.map((p) => {
    const auto = p.interval === "off" ? "Manual only" : p.interval === "custom" ? `Every ${p.custom_minutes} min` : INTERVAL_LABEL[p.interval];
    const next = p.enabled && p.next_run && !p.active ? `<div class="small mute">next ${inTime(p.next_run)}</div>` : "";
    const warn = p.needs_dry_run ? `<div class="small" style="color:var(--warn-fg)">Run a dry run first</div>` : "";
    return `<tr>
      <td style="font-weight:600">${esc(p.name)}${warn}</td>
      <td><span class="badge b-run">${esc(MODES[p.mode].label)}</span></td>
      <td class="mono small" style="line-height:1.6">${esc(p.route).replace(" → ", "<br>→ ").replace(" ⇄ ", "<br>⇄ ")}</td>
      <td>${esc(p.mode === "mirror" ? "rclone bisync" : p.engine)}</td>
      <td>${esc(auto)}${next}</td>
      <td>${lastRunBadge(p)}</td>
      <td><label class="switch" title="Automatic runs"><input type="checkbox" data-act="toggle" data-id="${p.id}" ${p.enabled ? "checked" : ""} aria-label="Enable ${esc(p.name)}"><i></i></label></td>
      <td style="white-space:nowrap"><button class="btn sm" data-act="run" data-id="${p.id}" ${p.active ? "disabled" : ""}>Run now</button>
        <button class="btn sm" data-act="dry" data-id="${p.id}" ${p.active ? "disabled" : ""}>Dry run</button>
        <button class="btn sm" data-act="edit-profile" data-id="${p.id}">Edit</button></td></tr>`;
  }).join("");
  return `<table><thead><tr><th>Profile</th><th>Type</th><th>Route</th><th>Engine</th><th>Auto transfer</th><th>Last run</th><th>On</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
}
function renderSummary() {
  const bad = S.sources.filter((s) => ["offline", "missing"].includes(s.status)).length;
  const lastBad = S.profiles.filter((p) => p.last_run && ["error", "warn"].includes(p.last_run.status) && !p.active).length;
  const parts = [`${S.sources.length} source${S.sources.length === 1 ? "" : "s"}`, `${S.profiles.length} profile${S.profiles.length === 1 ? "" : "s"}`,
    `${S.transfers.length} running`];
  if (bad) parts.push(`${bad} unreachable`);
  if (lastBad) parts.push(`${lastBad} with warnings or errors`);
  $("#summary").textContent = parts.join(" · ");
}
function render() {
  setHtml("#sources", renderSources());
  setHtml("#transfers", renderTransfers());
  $("#transfersSec").hidden = !S.transfers.length;
  setHtml("#profiles", renderProfiles());
  renderSummary();
}
async function renderLogs() {
  const q = new URLSearchParams({ limit: "200" });
  if (logLevel !== "All") q.set("level", logLevel);
  if (logProfile) q.set("profile", logProfile);
  const logs = await api("GET", "/api/logs?" + q);
  const box = $("#logs");
  const html = logs.length ? logs.map((l) => `<div class="logline"><span class="t">${clock(l.ts)}</span><span class="l-${l.level}">${l.level}</span>${l.profile ? `<span class="p">[${esc(l.profile)}]</span>` : ""}<span>${esc(l.msg)}</span></div>`).join("")
    : `<div class="logline">No log entries.</div>`;
  if (lastHtml.logs !== html) { lastHtml.logs = html; box.innerHTML = html; }
  const names = [...new Set(S.profiles.map((p) => p.name))];
  const sel = $("#logProfile");
  const opts = `<option value="">All profiles</option>` + names.map((n) => `<option ${n === logProfile ? "selected" : ""}>${esc(n)}</option>`).join("");
  if (lastHtml.logopts !== opts) { lastHtml.logopts = opts; sel.innerHTML = opts; }
  const lv = ["All", "INFO", "WARN", "ERROR"].map((l) => `<button class="btn sm" type="button" data-act="level" data-l="${l}" aria-pressed="${l === logLevel}">${l === "All" ? "All" : l[0] + l.slice(1).toLowerCase()}</button>`).join("");
  if (lastHtml.lv !== lv) { lastHtml.lv = lv; $("#logLevels").innerHTML = lv; }
}
async function refresh() {
  try { S = await api("GET", "/api/state"); render(); await renderLogs(); } catch (e) { $("#summary").textContent = "Cannot reach the server: " + e.message; }
}

// ---------- source dialog ----------
let editSrc = null, srcType = "smb";
function showSrcType(t) {
  srcType = t;
  $$("#srcTypes button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.type === t));
  $$("#srcForm [data-for]").forEach((e) => { e.hidden = !e.dataset.for.split(" ").includes(t); });
  $("#s_share_l").textContent = t === "nfs" ? "Export path" : "Share name";
  $("#s_share").placeholder = t === "nfs" ? "/volume1/data" : "backups";
  $("#wolFields").hidden = !$("#s_wol").checked;
  $("#poFields").hidden = !$("#s_po").checked;
  $("#srcWake").hidden = !($("#s_wol").checked && t !== "local");
}
function srcMsg(text, ok) { const m = $("#srcMsg"); m.hidden = !text; m.textContent = text || ""; m.className = "msg " + (ok ? "ok" : "err"); }
function openSource(id) {
  editSrc = id ? S.sources.find((s) => s.id === id) : null;
  const s = editSrc || { type: "smb", wol: {}, poweroff: {} };
  $("#srcTitle").textContent = editSrc ? "Edit source" : "New source";
  $("#s_name").value = s.name || ""; $("#s_host").value = s.host || ""; $("#s_share").value = s.share || ""; $("#s_path").value = s.path || "";
  $("#s_user").value = s.username || ""; $("#s_pass").value = ""; $("#s_pass").placeholder = s.has_password ? "Saved (leave empty to keep)" : "";
  $("#s_domain").value = s.domain || ""; $("#s_smbv").value = s.type === "smb" ? s.version : "3.1.1"; $("#s_nfsv").value = s.type === "nfs" ? s.version : "4.2";
  $("#s_opts").value = s.options || "";
  $("#s_wol").checked = !!(s.wol && s.wol.enabled); $("#s_mac").value = (s.wol && s.wol.mac) || ""; $("#s_bc").value = (s.wol && s.wol.broadcast) || "";
  $("#s_bt").value = (s.wol && s.wol.timeout) || 300; $("#s_delay").value = s.wol && s.wol.delay != null ? s.wol.delay : 10;
  $("#s_po").checked = !!(s.poweroff && s.poweroff.enabled); $("#s_cmd").value = (s.poweroff && s.poweroff.command) || "";
  $("#sshKey").hidden = true; srcMsg("");
  $("#srcDel").hidden = !editSrc;
  showSrcType(s.type);
  $("#srcDlg").showModal();
}
function srcBody() {
  const b = { type: srcType, name: $("#s_name").value, host: $("#s_host").value, share: $("#s_share").value, path: $("#s_path").value,
    username: $("#s_user").value, password: $("#s_pass").value, domain: $("#s_domain").value,
    version: srcType === "nfs" ? $("#s_nfsv").value : $("#s_smbv").value, options: $("#s_opts").value,
    wol: { enabled: $("#s_wol").checked, mac: $("#s_mac").value, broadcast: $("#s_bc").value, timeout: $("#s_bt").value, delay: $("#s_delay").value },
    poweroff: { enabled: $("#s_po").checked, command: $("#s_cmd").value } };
  if (editSrc) b.id = editSrc.id;
  return b;
}
async function saveSource() {
  try {
    if (editSrc) await api("PUT", "/api/sources/" + editSrc.id, srcBody()); else await api("POST", "/api/sources", srcBody());
    $("#srcDlg").close(); refresh();
  } catch (e) { srcMsg(e.message, false); }
}
async function testSourceForm(wake) {
  srcMsg(wake ? "Waking host and testing…" : "Testing…", true);
  try { const r = await api("POST", "/api/sources/test" + (wake ? "?wake=true" : ""), srcBody()); srcMsg(r.message, r.ok); } catch (e) { srcMsg(e.message, false); }
}

// ---------- profile dialog ----------
let editProf = null, profMode = "backup";
function renderModeUi() {
  const m = MODES[profMode];
  $$("#p_modes button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.mode === profMode));
  $("#modeDesc").innerHTML = `<strong>${esc(m.title)}</strong><ul>${m.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`;
  const cur = $("#p_engine").value;
  $("#p_engine").innerHTML = m.engines.map((e) => `<option value="${e}">${profMode === "mirror" ? "rclone bisync" : e}</option>`).join("");
  $("#p_engine").value = m.engines.includes(cur) ? cur : m.engines[0];
  $("#p_engine").disabled = m.engines.length === 1;
  $("#p_src_l").textContent = profMode === "mirror" ? "Side A" : "From";
  $("#p_dst_l").textContent = profMode === "mirror" ? "Side B" : "To";
  $("#f_snap").hidden = profMode !== "snap"; $("#f_mirror").hidden = profMode !== "mirror"; $("#f_move").hidden = profMode !== "move";
  $("#f_custom").hidden = $("#p_interval").value !== "custom";
}
function openProfile(id) {
  if (!S.sources.length) { toast("Add a source first."); return; }
  editProf = id ? S.profiles.find((p) => p.id === id) : null;
  const p = editProf || { mode: "backup", engine: "rsync", src: { path: "/" }, dst: { path: "/" }, interval: "15", custom_minutes: 45, enabled: true, retention: { daily: 7, weekly: 4, monthly: 6 }, conflict: "newer", older_than_days: 90, verify: true, excludes: [] };
  $("#profTitle").textContent = editProf ? "Edit profile" : "New profile";
  const opts = S.sources.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
  $("#p_src").innerHTML = opts; $("#p_dst").innerHTML = opts;
  if (p.src.source) $("#p_src").value = p.src.source;
  $("#p_dst").value = p.dst.source || (S.sources[1] || S.sources[0]).id;
  $("#p_name").value = p.name || ""; $("#p_srcpath").value = p.src.path; $("#p_dstpath").value = p.dst.path;
  $("#p_interval").value = p.interval; $("#p_custom").value = p.custom_minutes;
  $("#p_rd").value = p.retention.daily; $("#p_rw").value = p.retention.weekly; $("#p_rm").value = p.retention.monthly;
  $("#p_conflict").value = p.conflict; $("#p_age").value = String(p.older_than_days); $("#p_verify").checked = p.verify;
  $("#p_ex").value = (p.excludes || []).join(", "); $("#p_enabled").checked = p.enabled;
  profMode = p.mode; $("#p_engine").innerHTML = `<option value="${p.engine}">${p.engine}</option>`; $("#p_engine").value = p.engine;
  $("#profDel").hidden = !editProf; $("#profMsg").hidden = true;
  renderModeUi(); $("#profDlg").showModal();
}
async function saveProfile() {
  const body = { name: $("#p_name").value, mode: profMode, engine: $("#p_engine").value,
    src: { source: $("#p_src").value, path: $("#p_srcpath").value }, dst: { source: $("#p_dst").value, path: $("#p_dstpath").value },
    interval: $("#p_interval").value, custom_minutes: $("#p_custom").value,
    retention: { daily: $("#p_rd").value, weekly: $("#p_rw").value, monthly: $("#p_rm").value },
    conflict: $("#p_conflict").value, older_than_days: $("#p_age").value, verify: $("#p_verify").checked,
    excludes: $("#p_ex").value.split(",").map((x) => x.trim()).filter(Boolean), enabled: $("#p_enabled").checked };
  try {
    if (editProf) await api("PUT", "/api/profiles/" + editProf.id, body); else await api("POST", "/api/profiles", body);
    $("#profDlg").close(); refresh();
  } catch (e) { const m = $("#profMsg"); m.hidden = false; m.textContent = e.message; }
}
async function showOutput(id) {
  const r = await api("GET", "/api/runs/" + id);
  $("#outTitle").textContent = `${r.profile_name}${r.dry ? " (dry run)" : ""}`;
  $("#outMeta").textContent = `${new Date(r.started * 1000).toLocaleString()} · ${r.status.toUpperCase()} · ${r.summary}`;
  $("#outPre").textContent = r.output || "(no output)";
  $("#outDlg").showModal();
}

// ---------- folder / share picker ----------
const FOLDER_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
let pick = null;
const joinPath = (a, b) => (a === "/" ? "" : a) + "/" + b;
function pickError(msg) { const m = $("#pickMsg"); m.hidden = !msg; m.textContent = msg || ""; }
async function pickLoad(path) {
  pickError("");
  $("#pickList").innerHTML = '<div class="empty">Loading…</div>';
  try {
    const r = await pick.load(path);
    pick.path = r.path;
    $("#pickPath").textContent = (pick.prefix || "") + r.path;
    const up = r.parent != null ? `<button class="pickrow up" type="button" data-p="${esc(r.parent)}">${FOLDER_SVG}<span>.. (up)</span></button>` : "";
    const rows = r.dirs.map((d) => `<button class="pickrow" type="button" role="option" data-p="${esc(joinPath(r.path, d))}">${FOLDER_SVG}<span>${esc(d)}</span></button>`).join("");
    $("#pickList").innerHTML = up + rows + (!r.dirs.length ? '<div class="empty">No sub-folders here</div>' : "") + (r.truncated ? '<div class="empty">List truncated</div>' : "");
  } catch (e) {
    $("#pickList").innerHTML = "";
    pickError(e.message);
  }
}
function openPicker(opts) {
  pick = opts; pick.path = "/";
  $("#pickTitle").textContent = opts.title;
  $("#pickNew").hidden = !opts.mkdir;
  $("#pickOk").hidden = false; $("#pickOk").textContent = "Select this folder";
  $("#pickDlg").showModal();
  pickLoad(opts.start || "/");
}
async function openList(title, fetcher, onPick) {
  pick = { list: true };
  $("#pickTitle").textContent = title; $("#pickPath").textContent = "Detected on the host";
  $("#pickNew").hidden = true; $("#pickOk").hidden = true; pickError("");
  $("#pickList").innerHTML = '<div class="empty">Looking…</div>';
  $("#pickDlg").showModal();
  try {
    const r = await fetcher();
    $("#pickList").innerHTML = r.items.map((i) => `<button class="pickrow" type="button" role="option" data-v="${esc(i)}">${FOLDER_SVG}<span>${esc(i)}</span></button>`).join("");
    pick.onPick = onPick;
  } catch (e) { $("#pickList").innerHTML = ""; pickError(e.message); }
}
$("#pickList").addEventListener("click", (e) => {
  const b = e.target.closest(".pickrow");
  if (!b) return;
  if (pick.list) { pick.onPick(b.dataset.v); $("#pickDlg").close(); } else pickLoad(b.dataset.p);
});
$("#pickOk").addEventListener("click", () => { pick.onSelect(pick.path); $("#pickDlg").close(); });
$("#pickNew").addEventListener("click", async () => {
  const name = prompt("New folder name");
  if (!name) return;
  try { const r = await pick.mkdir(pick.path, name); pickLoad(r.path); } catch (e) { pickError(e.message); }
});
$("#pathBrowse").addEventListener("click", () => openPicker({
  title: "Choose a folder on the Docker host", prefix: "", start: $("#s_path").value.trim() || "/",
  load: (p) => api("GET", "/api/browse/local?path=" + encodeURIComponent(p)),
  onSelect: (p) => { $("#s_path").value = p; if (!$("#s_name").value) $("#s_name").value = p.split("/").pop() || "Local"; },
}));
$("#shareBrowse").addEventListener("click", () => {
  const body = { type: srcType, host: $("#s_host").value.trim(), username: $("#s_user").value, password: $("#s_pass").value, id: editSrc && editSrc.id };
  openList(srcType === "nfs" ? "NFS exports on " + (body.host || "…") : "SMB shares on " + (body.host || "…"),
    () => api("POST", "/api/discover", body), (v) => { $("#s_share").value = v; });
});
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-browse]");
  if (!b) return;
  const side = b.dataset.browse, sid = $(side === "src" ? "#p_src" : "#p_dst").value, input = $(side === "src" ? "#p_srcpath" : "#p_dstpath");
  openPicker({
    title: `Choose a folder on ${srcName(sid)}`, prefix: srcName(sid) + ":", start: input.value.trim() || "/",
    load: (p) => api("GET", `/api/sources/${sid}/browse?path=` + encodeURIComponent(p)),
    mkdir: (p, name) => api("POST", `/api/sources/${sid}/mkdir`, { path: p, name }),
    onSelect: (p) => { input.value = p; },
  });
});

// ---------- events ----------
document.addEventListener("click", async (e) => {
  const t = e.target.closest("[data-act],[data-close],[data-type],[data-mode]");
  if (!t) return;
  if (t.hasAttribute("data-close")) { t.closest("dialog").close(); return; }
  if (t.dataset.type) { showSrcType(t.dataset.type); return; }
  if (t.dataset.mode) { profMode = t.dataset.mode; renderModeUi(); return; }
  const id = t.dataset.id;
  try {
    switch (t.dataset.act) {
      case "add-source": openSource(); break;
      case "edit-source": openSource(id); break;
      case "test-source": toast("Testing " + srcName(id) + "…"); { const r = await api("POST", `/api/sources/${id}/test`); toast(srcName(id) + ": " + r.message); } refresh(); break;
      case "add-profile": openProfile(); break;
      case "edit-profile": openProfile(id); break;
      case "run": {
        const p = S.profiles.find((x) => x.id === id);
        if (p.needs_dry_run) { await api("POST", `/api/profiles/${id}/run`, { dry: true }); toast("First run of this type is a dry run."); }
        else if (confirm(`Run "${p.name}" now?`)) { await api("POST", `/api/profiles/${id}/run`, { dry: false }); }
        refresh(); break;
      }
      case "dry": await api("POST", `/api/profiles/${id}/run`, { dry: true }); refresh(); break;
      case "stop": await api("POST", `/api/transfers/${id}/stop`); refresh(); break;
      case "run-output": showOutput(id); break;
      case "level": logLevel = t.dataset.l; delete lastHtml.lv; renderLogs(); break;
    }
  } catch (err) { toast(err.message); }
});
document.addEventListener("change", async (e) => {
  const t = e.target;
  if (t.dataset.act === "toggle") {
    try { await api("POST", `/api/profiles/${t.dataset.id}/enabled`, { enabled: t.checked }); refresh(); } catch (err) { toast(err.message); t.checked = !t.checked; }
  }
});
$("#logProfile").addEventListener("change", (e) => { logProfile = e.target.value; renderLogs(); });
$("#p_interval").addEventListener("change", renderModeUi);
$("#s_wol").addEventListener("change", () => showSrcType(srcType));
$("#s_po").addEventListener("change", () => showSrcType(srcType));
$("#srcSave").addEventListener("click", saveSource);
$("#srcTest").addEventListener("click", () => testSourceForm(false));
$("#srcWake").addEventListener("click", () => testSourceForm(true));
$("#srcDel").addEventListener("click", async () => {
  if (!confirm(`Delete source "${editSrc.name}"?`)) return;
  try { await api("DELETE", "/api/sources/" + editSrc.id); $("#srcDlg").close(); refresh(); } catch (e) { srcMsg(e.message, false); }
});
$("#profSave").addEventListener("click", saveProfile);
$("#profDel").addEventListener("click", async () => {
  if (!confirm(`Delete profile "${editProf.name}"? Copied files are not touched.`)) return;
  try { await api("DELETE", "/api/profiles/" + editProf.id); $("#profDlg").close(); refresh(); } catch (e) { const m = $("#profMsg"); m.hidden = false; m.textContent = e.message; }
});
$("#sshKeyBtn").addEventListener("click", async () => {
  try { const k = await api("GET", "/api/ssh-key"); const pre = $("#sshKey"); pre.hidden = false; pre.textContent = k.public_key + "\n\nPrivate key path in the container: " + k.private_key_path; } catch (e) { srcMsg(e.message, false); }
});
function applyTheme(t) {
  document.documentElement.dataset.theme = t; localStorage.setItem("bo-theme", t);
  $("#themeBtn").textContent = t === "dark" ? "Light theme" : "Dark theme";
}
$("#themeBtn").addEventListener("click", () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
$("#p_modes").innerHTML = Object.entries(MODES).map(([k, m]) => `<button class="btn" type="button" data-mode="${k}">${esc(m.label)}</button>`).join("");
applyTheme(document.documentElement.dataset.theme);
refresh();
setInterval(refresh, 2000);
