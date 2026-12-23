"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const MODES = {
  backup: {
    icon: "copy", tag: 'Copy new and changed files', summary: 'Copies new and changed files. Nothing is ever deleted in the destination.',
    label: "Incremental", engines: ["rsync", "rclone"],
    title: "Incremental",
    lines: [
      "Copies new and changed files from the source to the destination.",
      "Nothing is ever deleted in the destination: a file you remove from the source stays in the backup.",
      "Smallest and safest option. Runs as often as you set below.",
    ],
  },
  snap: {
    icon: "layers", tag: 'Dated snapshots with retention', summary: 'Each run creates a dated, space-efficient snapshot. Old snapshots are pruned by your retention rule.',
    label: "Snapshot", engines: ["rsync"],
    title: "Snapshot",
    lines: [
      "Each run creates a dated folder in the destination, for example 2026-12-21_023000.",
      "Files that did not change are hard-linked to the previous snapshot, so only changes use extra space, yet every snapshot looks like a full copy.",
      "Old snapshots are removed by the retention rule: it keeps the newest snapshot of each of the last N days, weeks and months. If you run several times a day, only the last one of each day is kept. The newest snapshot is never removed.",
      "The destination must support hard links: local disks and NFS do; an SMB share only if its server does (Samba on ext4 or btrfs does).",
    ],
  },
  sync: {
    icon: "sync", tag: 'Exact one-way copy', summary: 'Makes the destination an exact copy of the source, including deletions. The first run is a dry run.',
    label: "Sync", engines: ["rsync", "rclone"],
    title: "Sync",
    lines: [
      "Makes the destination an exact copy of the source.",
      "Files deleted or renamed in the source are also deleted in the destination.",
      "Anything changed directly in the destination is overwritten.",
      "The first run is always a dry run: it lists what would happen and changes nothing. Scheduled runs wait until you have run it.",
    ],
  },
  mirror: {
    icon: "mirror", tag: 'Changes flow both ways', summary: 'Changes on either side are copied to the other, including deletions. The first run is a dry run.',
    label: "Mirror", engines: ["rclone"],
    title: "Mirror",
    lines: [
      "Changes on either side are copied to the other side, including deletions and renames.",
      "If the same file changed on both sides, the conflict rule decides which version wins. The other version is renamed, not deleted.",
      "Aborts if more than 50% of the files would be deleted (protects against an empty or unmounted side).",
      "The first run is a dry run. The first real run then builds a baseline by merging both sides without deleting anything.",
    ],
  },
  archive: {
    icon: "move", tag: "Dated tar.gz archives", summary: "Packs the source folder into one compressed .tar.gz file per run. Nothing in the source is changed or removed.",
    label: "Archive", engines: ["tar"],
    title: "Archive (tar.gz)",
    lines: [
      "Packs the whole source folder into one compressed file (.tar.gz) in the destination, named like Config-files_2026-12-21_030000.tar.gz.",
      "Every run creates a new dated archive. The source is only read, never changed.",
      "Keeps the newest N archives and removes older ones. Only archives made by this profile are ever removed. Set 0 to keep everything.",
      "If nothing changed since the last archive, the run is skipped (you can turn this off).",
      "Ideal for configuration files and small folders. For big media libraries use Backup or Snapshots.",
      "To restore, extract with: tar -xzf <archive>.tar.gz",
    ],
  },
  move: {
    legacy: true,
    icon: "move", tag: 'Old profiles only', summary: 'Moves files older than the chosen age to the destination, then removes them from the source. The first run is a dry run.',
    label: "Move old files", engines: ["rsync", "rclone"],
    title: "Move old files",
    lines: [
      "Copies files older than the chosen age from the source to the destination.",
      "Each file is deleted from the source only after it was transferred successfully. With 'Verify with checksums' on, files are compared by checksum instead of size and time.",
      "Newer files stay where they are. Empty folders are left behind in the source.",
      "Use it to free space on your main NAS by archiving old files to a cheaper or offline one.",
      "The first run is always a dry run: it lists the files that would be moved and changes nothing.",
    ],
  },
};
const INTERVAL_LABEL = { 5: "Every 5 min", 15: "Every 15 min", 30: "Every 30 min", 60: "Every 60 min", 120: "Every 120 min", off: "Manual" };

const IC = {
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  monitor: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  test: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  chev: '<path d="m6 9 6 6 6-6"/>',
  play: '<path d="M6 4l14 8-14 8z"/>',
  flask: '<path d="M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2.2h12.4a1.5 1.5 0 0 0 1.3-2.2L14 9V3"/><path d="M7.5 15h9"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="1.5"/>',
  copy: '<rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 12 10 5 10-5"/><path d="m2 17 10 5 10-5"/>',
  sync: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  mirror: '<path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/><path d="M20 17H4"/>',
  move: '<rect x="2" y="3" width="20" height="5" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/><path d="M10 12h4"/>',
  arrow: '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h5"/>',
  smb: '<rect x="2" y="3" width="20" height="8" rx="2"/><rect x="2" y="13" width="20" height="8" rx="2"/><path d="M6 7h.01M6 17h.01"/>',
  sftp: '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
  nfs: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  video: '<rect x="2" y="5" width="14" height="14" rx="2"/><path d="m16 10 6-3v10l-6-3z"/>',
  music: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
  photo: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21"/>',
  doc: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h8M8 9h2"/>',
  zip: '<path d="M21 8v13H3V8"/><path d="M1 3h22v5H1z"/><path d="M10 12h4"/>',
  db: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  code: '<path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/>',
  config: '<path d="M4 6h10M18 6h2M4 12h2M10 12h10M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="8" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  phone: '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/>',
  mail: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 7-10 6L2 7"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5M12 15V3"/>',
  game: '<rect x="2" y="6" width="20" height="12" rx="4"/><path d="M6 12h4M8 10v4M15 11h.01M18 13h.01"/>',
  folder: '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.7-.9l-.8-1.2A2 2 0 0 0 7.9 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2z"/>',
  local: '<path d="M22 12H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.7 4H7.3a2 2 0 0 0-1.8 1.1z"/><path d="M6 16h.01M10 16h.01"/>',
};
const svg = (n, sz = 20) => `<svg class="ic" width="${sz}" height="${sz}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IC[n]}</svg>`;
const ibtn = (act, id, icon, label, { cls = "", off = false } = {}) => `<button class="ibtn sm ${cls}" data-act="${act}" data-id="${id}" title="${label}" aria-label="${label}"${off ? " disabled" : ""}>${svg(icon, 18)}</button>`;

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
  if (s.type === "sftp") return `sftp://${s.username}@${s.host}${s.port && s.port !== 22 ? ":" + s.port : ""}${s.share}`;
  return s.type === "smb" ? `//${s.host}/${s.share}` : s.type === "nfs" ? `${s.host}:${s.share}` : s.path;
}
// A card per host: repositories with the same group (or, by default, the same host or "Docker host") sit together.
function groupOf(s) { return (s.group || "").trim() || (s.type === "local" ? "Docker host" : s.host); }
function groupList() {
  const m = new Map();
  S.sources.forEach((s) => { const k = groupOf(s).toLowerCase(); if (!m.has(k)) m.set(k, { key: "g:" + k, name: groupOf(s), items: [] }); m.get(k).items.push(s); });
  return [...m.values()];
}
$("#icoSearch").innerHTML = svg("search", 16);
let repoFilter = { q: "", status: "", type: "", power: "" };
function statusGroup(s) {
  const cls = (STATUS[s.status] || [0, "idle"])[1];
  return cls === "ok" ? "ok" : s.status === "standby" ? "standby" : cls === "err" ? "err" : "";
}
let repoSort = { key: "", dir: 1 };
function fullness(u) {
  const limit = S.settings ? S.settings.space_alert : 90, used = 100 * (u.total - (u.free ?? u.total - u.used)) / u.total;
  return !limit || used < limit ? "" : used >= Math.max(95, limit) ? "crit" : "high";
}
const REPO_COLS = [["name", "Name"], ["type", "Type"], ["addr", "Address"], ["power", "Power"], ["used", "Used"], ["status", "Status"]];
const REPO_FILTERS = {
  type: [["", "All"], ["smb", "SMB"], ["nfs", "NFS"], ["sftp", "SFTP"], ["local", "LOCAL"]],
  status: [["", "All"], ["ok", "Online"], ["standby", "Standby"], ["err", "Problem"]],
  power: [["", "All"], ["Always on", "Always on"], ["Docker host", "Docker host"], ["WoL", "WoL"], ["WoL · power-off after job", "WoL · power-off"]],
};
const powerOf = (s) => (s.type === "local" ? "Docker host" : s.wol && s.wol.enabled ? (s.poweroff.enabled ? "WoL · power-off after job" : "WoL") : "Always on");
const repoKey = {
  name: (s) => s.name.toLowerCase(), type: (s) => s.type + " " + (s.version || ""), addr: (s) => addr(s).toLowerCase(),
  power: (s) => powerOf(s), used: (s) => (s.usage ? s.usage.used / s.usage.total : -1), status: (s) => (STATUS[s.status] || [s.status])[0],
};
const FUNNEL = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 5h18l-7 8v6l-4 2v-8z"/></svg>';
function renderRepoHead() {
  const cells = REPO_COLS.map(([k, label]) => {
    const sorted = repoSort.key === k;
    const arrow = `<span class="sarr${sorted ? " on" : ""}">${sorted ? (repoSort.dir > 0 ? "▲" : "▼") : "⇅"}</span>`;
    const filt = REPO_FILTERS[k] ? `<button type="button" class="hf${repoFilter[k] ? " on" : ""}" data-hf="${k}" aria-label="Filter by ${label.toLowerCase()}" title="Filter">${FUNNEL}</button>` : "";
    return `<th aria-sort="${sorted ? (repoSort.dir > 0 ? "ascending" : "descending") : "none"}"><span class="hcell"><button type="button" class="hs${sorted ? " on" : ""}" data-sort="${k}">${label}${arrow}</button>${filt}</span></th>`;
  }).join("") + "<th></th>";
  const html = `<tr>${cells}</tr>`;
  if (lastHtml.repohead !== html) { lastHtml.repohead = html; $("#repoHead").innerHTML = html; }
}
function closeHf() { const m = $("#hfMenu"); if (m) m.remove(); }
function openHf(btn) {
  const k = btn.dataset.hf, had = $("#hfMenu") && $("#hfMenu").dataset.k === k;
  closeHf(); if (had) return;
  const m = document.createElement("div"); m.id = "hfMenu"; m.dataset.k = k; m.className = "hfmenu"; m.setAttribute("role", "menu");
  m.innerHTML = REPO_FILTERS[k].map(([v, l]) => `<button type="button" role="menuitemradio" aria-checked="${repoFilter[k] === v}" class="${repoFilter[k] === v ? "on" : ""}" data-v="${v}">${l}</button>`).join("");
  document.body.appendChild(m);
  const r = btn.getBoundingClientRect();
  m.style.top = window.scrollY + r.bottom + 6 + "px"; m.style.left = Math.max(8, window.scrollX + r.left - 8) + "px";
  m.addEventListener("click", (e) => { const b = e.target.closest("button[data-v]"); if (!b) return; repoFilter[k] = b.dataset.v; closeHf(); render(); });
}
document.addEventListener("click", (e) => {
  const s = e.target.closest("[data-sort]"), f = e.target.closest("[data-hf]");
  if (s) { const k = s.dataset.sort; repoSort = repoSort.key === k ? (repoSort.dir > 0 ? { key: k, dir: -1 } : { key: "", dir: 1 }) : { key: k, dir: 1 }; closeHf(); render(); return; }
  if (f) { openHf(f); return; }
  if (!e.target.closest("#hfMenu")) closeHf();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeHf(); });
function renderSources() {
  renderRepoHead();
  let all = S.sources.slice().sort((x, y) => groupOf(x).toLowerCase().localeCompare(groupOf(y).toLowerCase()));
  if (repoSort.key) { const f = repoKey[repoSort.key]; all = S.sources.slice().sort((x, y) => { const a = f(x), b = f(y); return (a < b ? -1 : a > b ? 1 : 0) * repoSort.dir; }); }
  const q = repoFilter.q.trim().toLowerCase();
  const list = all.filter((s) => (!repoFilter.type || s.type === repoFilter.type) && (!repoFilter.status || statusGroup(s) === repoFilter.status) && (!repoFilter.power || powerOf(s) === repoFilter.power)
    && (!q || [s.name, s.group, addr(s), s.type].join(" ").toLowerCase().includes(q)));
  const n = list.length === all.length ? `${all.length} repositor${all.length === 1 ? "y" : "ies"}` : `${list.length} of ${all.length}`;
  if ($("#repoCount").textContent !== n) $("#repoCount").textContent = n;
  if (!all.length) return `<tr><td colspan="7" class="empty">No repositories yet. Add an SMB share, an NFS export or a local folder to begin.</td></tr>`;
  if (!list.length) return `<tr><td colspan="7" class="empty">No repository matches the filters.</td></tr>`;
  return list.map((s) => {
    const [label, cls] = STATUS[s.status] || [s.status, "idle"];
    const type = s.type === "local" ? "LOCAL" : s.type === "sftp" ? "SFTP" : `${s.type.toUpperCase()} ${s.version}`;
    const power = powerOf(s);
    const u = s.usage;
    const used = u ? `<div class="useb"><div class="track" style="height:6px"><div class="fill ${fullness(u)}" style="width:${Math.min(100, Math.round(u.used / u.total * 100))}%"></div></div>
      <span class="small mute">${bytes(u.used)} / ${bytes(u.total)}</span></div>` : `<span class="small mute">after first mount</span>`;
    const dflt = s.type === "local" ? "Docker host" : s.host;
    const where = s.group && s.group.toLowerCase() !== dflt.toLowerCase() ? `<div class="small mute">${esc(s.group)}</div>` : "";
    return `<tr>
      <td><div class="nm"><span class="rico">${svg(s.type, 18)}</span><span><b>${esc(s.name)}</b>${where}</span></div></td>
      <td><span class="badge b-run">${esc(type)}</span></td>
      <td class="mono small" style="overflow-wrap:anywhere">${esc(addr(s))}</td>
      <td><span class="badge ${power.startsWith("WoL") ? "b-warn" : "b-idle"}">${esc(power)}</span></td>
      <td>${used}</td>
      <td><span class="badge b-${cls}">${label}</span></td>
      <td><div class="acts">${ibtn("test-source", s.id, "test", "Test connection")}${ibtn("edit-source", s.id, "edit", "Edit repository")}</div></td></tr>`;
  }).join("");
}
function renderTransfers() {
  return S.transfers.map((t) => {
    const w = t.pct == null ? 0 : t.pct;
    const files = t.total_files != null ? `${t.files_done} of ${t.total_files} files` : "";
    const stats = [t.done, files, t.speed, t.eta && "ETA " + t.eta].filter(Boolean).join(" · ");
    return `<div class="card">
      <div class="split"><div><h3 style="font:600 16px var(--font)">${esc(t.name)} ${t.dry ? '<span class="badge b-warn">dry run</span>' : ""}</h3>
        <div class="mono small" style="margin-top:4px;color:var(--ink2);overflow-wrap:anywhere">${esc(t.route)} · ${esc(t.engine === "tar" ? "tar.gz" : t.engine)}</div></div>
        <button class="btn sm danger" data-act="stop" data-id="${t.id}">${svg("stop", 14)}Stop</button></div>
      <div><div class="split" style="font-weight:600;margin-bottom:6px"><span>${esc(t.phase)}</span><span class="eta">${t.pct == null ? "" : t.pct + "%"}</span></div>
        <div class="track" style="height:10px" role="progressbar" aria-label="${esc(t.phase)}" ${t.pct == null ? "" : `aria-valuemin="0" aria-valuemax="100" aria-valuenow="${t.pct}"`}><div class="fill ${t.pct == null ? "indet" : ""}" style="width:${w}%"></div></div></div>
      <div class="mono small" style="line-height:1.7;color:var(--ink2)"><div style="overflow-wrap:anywhere;word-break:break-all">${esc(t.file || " ")}</div><div class="eta">${esc(stats || " ")}</div></div>
    </div>`;
  }).join("");
}
// Compact age that stays short for months: 5m, 1h, 3d, 3mo, 2y
function agoShort(ts) {
  const s = Math.max(0, S.now - ts);
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  if (s < 30 * 86400) return `${Math.floor(s / 86400)}d ago`;
  if (s < 365 * 86400) return `${Math.floor(s / (30 * 86400))}mo ago`;
  return `${Math.floor(s / (365 * 86400))}y ago`;
}
function lastRunBadge(p) {
  const r = p.last_run;
  if (p.active) return `<span class="badge b-run">Running now</span>`;
  if (p.needs_dry_run && !r) return `<span class="badge b-warn">Needs dry run</span>`;
  if (!r) return `<span class="badge b-idle">Never run</span>`;
  const word = { ok: "Finished OK", warn: "Finished with warnings", error: "Failed", stopped: "Stopped" }[r.status] || r.status;
  const t = agoShort(r.ended) + (r.dry ? " · dry" : "");
  const label = `${word}${r.dry ? " (dry run)" : ""}, ${agoShort(r.ended)}`;
  // OK is plain text; only problems get a colour: yellow for warnings, red for failures
  const inner = r.status === "warn" ? `<span class="badge b-warn">${t}</span>` : r.status === "error" ? `<span class="badge b-err">${t}</span>`
    : r.status === "stopped" ? `<span class="badge b-idle">${t}</span>` : `<span class="lr">${t}</span>`;
  return `<button class="link" data-act="run-output" data-id="${r.id}" title="${label}. Show output" aria-label="${label}. Show output">${inner}</button>`;
}

// Pick a small icon for a profile from keywords in its name (first match wins).
const PROFILE_ICONS = [
  ["video", /video|movie|\bfilms?\b|\btv\b|series|\bshows?\b|media|cinema|clip|stream|plex|jellyfin|camera|cctv/],
  ["music", /music|audio|song|mp3|podcast|sound|playlist|radio|album/],
  ["photo", /photo|picture|image|pics?\b|gallery|camera roll|screenshot/],
  ["db", /database|\bdb\b|sql|postgres|mysql|mariadb|mongo|dump/],
  ["code", /\bcode\b|\brepo|\bgit|project|\bdev\b|\bsource|script|website|\bweb\b/],
  ["config", /config|setting|system|docker|vm\b|proxmox|server|appdata/],
  ["phone", /phone|iphone|android|mobile|tablet|ipad/],
  ["mail", /e?mail|outlook/],
  ["game", /game|steam|rom\b|emulator/],
  ["download", /download|torrent/],
  ["doc", /doc|document|office|pdf|paper|invoice|finance|accounting|\bwork\b|\bscans?\b/],
  ["zip", /backup|archive|offline|snapshot|\bzip\b|tar\b|vault|cold/],
];
// Files and folders nobody wants in a backup: NAS recycle bins, macOS and Windows system files.
const COMMON_EXCLUDES = ["#recycle", "@eaDir", "#snapshot", ".DS_Store", "._*", ".AppleDouble", ".Spotlight-V100", ".fseventsd", ".TemporaryItems", ".Trashes", ".Trash-*", "lost+found",
  "Thumbs.db", "ehthumbs.db", "desktop.ini", "$RECYCLE.BIN", "System Volume Information"];
function addCommonExcludes() {
  const cur = $("#p_ex").value.split(",").map((x) => x.trim()).filter(Boolean);
  const have = new Set(cur);
  $("#p_ex").value = cur.concat(COMMON_EXCLUDES.filter((x) => !have.has(x))).join(", ");
}
function profileIcon(name) {
  const n = String(name || "").toLowerCase();
  const hit = PROFILE_ICONS.find(([, re]) => re.test(n));
  return hit ? hit[0] : "folder";
}
function renderProfiles() {
  if (!S.profiles.length) return `<div class="empty">No profiles yet. A profile says what to copy from one source to another, and when.</div>`;
  const rows = S.profiles.map((p) => {
    const auto = p.interval === "schedule" ? p.schedule_text : p.interval === "off" ? "Manual" : p.interval === "custom" ? `Every ${p.custom_minutes} min` : INTERVAL_LABEL[p.interval];
    const next = p.enabled && p.next_run && !p.active ? `<div class="small mute">next ${inTime(p.next_run)}</div>` : "";
    const warn = p.needs_dry_run ? `<div class="small" style="color:var(--warn-fg)">Run a dry run first</div>` : "";
    return `<tr>
      <td><div class="nm"><span class="pico" aria-hidden="true">${svg(profileIcon(p.name), 16)}</span><span style="font-weight:600">${esc(p.name)}${warn}</span></div></td>
      <td><span class="badge b-run mtype">${svg(MODES[p.mode].icon, 14)}${esc(MODES[p.mode].label)}</span></td>
      <td class="mono small" style="line-height:1.6;overflow-wrap:anywhere">${esc(p.route).replace(" → ", "<br>→ ").replace(" ⇄ ", "<br>⇄ ")}</td>
      <td>${esc(p.mode === "mirror" ? "rclone bisync" : p.engine === "tar" ? "tar.gz" : p.engine)}</td>
      <td>${esc(auto)}${next}</td>
      <td>${lastRunBadge(p)}</td>
      <td><label class="switch" title="Automatic runs"><input type="checkbox" data-act="toggle" data-id="${p.id}" ${p.enabled ? "checked" : ""} aria-label="Enable ${esc(p.name)}"><i></i></label></td>
      <td><div class="acts">${ibtn("run", p.id, "play", "Run now", { cls: "pri", off: p.active })}${ibtn("dry", p.id, "flask", "Dry run (changes nothing)", { off: p.active })}${ibtn("edit-profile", p.id, "edit", "Edit profile")}</div></td></tr>`;
  }).join("");
  return `<table><thead><tr><th>Profile</th><th>Type</th><th>Route</th><th>Engine</th><th>Auto transfer</th><th>Last run</th><th>On</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
}
function renderSummary() {
  const bad = S.sources.filter((s) => ["offline", "missing"].includes(s.status)).length;
  const lastBad = S.profiles.filter((p) => p.last_run && ["error", "warn"].includes(p.last_run.status) && !p.active).length;
  const parts = [`${S.sources.length} repositor${S.sources.length === 1 ? "y" : "ies"}`, `${S.profiles.length} profile${S.profiles.length === 1 ? "" : "s"}`,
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
  try { S = await api("GET", "/api/state"); $("#ver").textContent = "v" + S.version; applyAppearance(); render(); await renderLogs(); await renderHistory(); } catch (e) { $("#summary").textContent = "Cannot reach the server: " + e.message; }
}

// ---------- source dialog ----------
let editSrc = null, srcType = "smb";
function showSrcType(t) {
  srcType = t;
  $$("#srcTypes button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.type === t));
  $$("#srcForm [data-for]").forEach((e) => { e.hidden = !e.dataset.for.split(" ").includes(t); });
  $("#s_share_l").textContent = t === "nfs" ? "Export path" : t === "sftp" ? "Remote path" : "Share name";
  $("#s_share").placeholder = t === "nfs" ? "/volume1/data" : t === "sftp" ? "/home/user" : "backups";
  $("#shareBrowse").hidden = t === "sftp";
  $("#wolFields").hidden = !$("#s_wol").checked;
  $("#poFields").hidden = !$("#s_po").checked;
  $("#srcWake").hidden = !($("#s_wol").checked && t !== "local");
}
function srcMsg(text, ok) { const m = $("#srcMsg"); m.hidden = !text; m.textContent = text || ""; m.className = "msg " + (ok ? "ok" : "err"); }
let srcCopy = null;
function openSource(id, from) {
  editSrc = id ? S.sources.find((s) => s.id === id) : null;
  srcCopy = from ? S.sources.find((x) => x.id === from) : null;
  // "Add share on this host": start from the sibling's connection settings, credentials are copied by the server
  const s = editSrc || (srcCopy ? { ...srcCopy, name: "", share: "", path: "", options: srcCopy.options, group: groupOf(srcCopy) } : { type: "smb", wol: {}, poweroff: {} });
  $("#s_group").value = s.group || "";
  $("#groupList").innerHTML = groupList().map((g) => `<option value="${esc(g.name)}">`).join("");
  $("#srcTitle").textContent = editSrc ? "Edit repository" : "New repository";
  $("#s_name").value = s.name || ""; $("#s_host").value = s.host || ""; $("#s_share").value = s.share || ""; $("#s_path").value = s.path || "";
  $("#s_port").value = s.port || 22;
  $("#s_user").value = s.username || ""; $("#s_pass").value = ""; $("#s_pass").placeholder = s.has_password ? (srcCopy && !editSrc ? "Same as the other share (leave empty)" : "Saved (leave empty to keep)") : "";
  $("#s_domain").value = s.domain || ""; $("#s_smbv").value = s.type === "smb" ? s.version : "3.1.1"; $("#s_nfsv").value = s.type === "nfs" ? s.version : "4.2";
  $("#s_opts").value = s.options || "";
  $("#s_wol").checked = !!(s.wol && s.wol.enabled); $("#s_mac").value = (s.wol && s.wol.mac) || ""; $("#s_bc").value = (s.wol && s.wol.broadcast) || "";
  $("#s_bt").value = (s.wol && s.wol.timeout) || 300; $("#s_delay").value = s.wol && s.wol.delay != null ? s.wol.delay : 10;
  $("#s_po").checked = !!(s.poweroff && s.poweroff.enabled); $("#s_cmd").value = (s.poweroff && s.poweroff.command) || "";
  $("#s_popass").value = ""; $("#s_popass").placeholder = s.poweroff && s.poweroff.has_password ? (srcCopy && !editSrc ? "Same as the other share (leave empty)" : "Saved (leave empty to keep)") : "";
  $("#sshKey").hidden = true; $("#sshKey2").hidden = true; srcMsg("");
  $("#srcDel").hidden = !editSrc;
  showSrcType(s.type);
  $("#srcDlg").showModal();
}
function srcBody() {
  const b = { type: srcType, name: $("#s_name").value, host: $("#s_host").value, share: $("#s_share").value, path: $("#s_path").value,
    username: $("#s_user").value, password: $("#s_pass").value, domain: $("#s_domain").value, port: $("#s_port").value,
    version: srcType === "nfs" ? $("#s_nfsv").value : $("#s_smbv").value, options: $("#s_opts").value,
    wol: { enabled: $("#s_wol").checked, mac: $("#s_mac").value, broadcast: $("#s_bc").value, timeout: $("#s_bt").value, delay: $("#s_delay").value },
    poweroff: { enabled: $("#s_po").checked, command: $("#s_cmd").value, password: $("#s_popass").value } };
  b.group = $("#s_group").value;
  if (editSrc) b.id = editSrc.id; else if (srcCopy) b.copy_from = srcCopy.id;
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
  $$("#p_modes .tile").forEach((b) => b.setAttribute("aria-checked", b.dataset.mode === profMode));
  $("#modeDesc").textContent = m.summary;
  $("#routeArrow").innerHTML = svg(profMode === "mirror" ? "mirror" : "arrow", 26);
  const cur = $("#p_engine").value;
  $("#p_engine").innerHTML = m.engines.map((e) => `<option value="${e}">${profMode === "mirror" ? "rclone bisync" : e === "tar" ? "tar.gz (built in)" : e}</option>`).join("");
  $("#p_engine").value = m.engines.includes(cur) ? cur : m.engines[0];
  $("#p_engine").disabled = m.engines.length === 1;
  $("#p_src_l").textContent = profMode === "mirror" ? "Side A" : "From";
  $("#p_dst_l").textContent = profMode === "mirror" ? "Side B" : "To";
  $("#f_archive").hidden = profMode !== "archive";
  const mv = $('#p_modes [data-mode="move"]'); if (mv) mv.hidden = profMode !== "move";
  $("#f_snap").hidden = profMode !== "snap"; $("#f_mirror").hidden = profMode !== "mirror"; $("#f_move").hidden = profMode !== "move";
  showSched();
}
const WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
$("#sc_wd").innerHTML = WD.map((d, i) => `<button type="button" class="chip" data-wd="${i}" aria-pressed="false">${d}</button>`).join("");
function schedBody() {
  return { kind: $("#sc_kind").value, time: $("#sc_time").value, weekdays: $$("#sc_wd .chip").filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => +b.dataset.wd),
    every: $("#sc_every").value, dom: $("#sc_dom").value, cron: $("#sc_cron").value };
}
function showSched() {
  const iv = $("#p_interval").value, k = $("#sc_kind").value;
  $("#f_custom").hidden = iv !== "custom"; $("#f_sched").hidden = iv !== "schedule";
  $("#f_sc_time").hidden = k === "cron"; $("#f_sc_weekly").hidden = k !== "weekly"; $("#f_sc_days").hidden = k !== "days";
  $("#f_sc_monthly").hidden = k !== "monthly"; $("#f_sc_cron").hidden = k !== "cron";
  if (iv === "schedule") previewSched();
}
let prevTimer;
function previewSched() {
  clearTimeout(prevTimer);
  prevTimer = setTimeout(async () => {
    const el = $("#sc_preview");
    try {
      const r = await api("POST", "/api/schedule/preview", { schedule: schedBody() });
      el.className = "preview"; el.innerHTML = `<b>${esc(r.text)}</b><br>Next runs: ${r.runs.map(esc).join(" · ")}<br><span class="mute">Server time zone: ${esc(r.timezone)}</span>`;
    } catch (e) { el.className = "preview err"; el.textContent = e.message; }
  }, 250);
}
function openProfile(id) {
  if (!S.sources.length) { toast("Add a repository first."); return; }
  editProf = id ? S.profiles.find((p) => p.id === id) : null;
  const p = editProf || { mode: "backup", engine: "rsync", src: { path: "/" }, dst: { path: "/" }, interval: "custom", custom_minutes: 15, schedule: null, enabled: true, retention: { daily: 7, weekly: 4, monthly: 6 }, conflict: "newer", older_than_days: 90, verify: true, excludes: COMMON_EXCLUDES.slice() };
  $("#profTitle").textContent = editProf ? "Edit profile" : "New profile";
  const opts = S.sources.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
  $("#p_src").innerHTML = opts; $("#p_dst").innerHTML = opts;
  if (p.src.source) $("#p_src").value = p.src.source;
  $("#p_dst").value = p.dst.source || (S.sources[1] || S.sources[0]).id;
  $("#p_name").value = p.name || ""; $("#p_srcpath").value = p.src.path; $("#p_dstpath").value = p.dst.path;
  // the old fixed choices (5, 15, 30, 60, 120 minutes) are now just "Every x minutes"
  const fixed = /^\d+$/.test(p.interval);
  $("#p_interval").value = fixed ? "custom" : p.interval; $("#p_custom").value = fixed ? p.interval : p.custom_minutes;
  const sc = p.schedule || { kind: "weekly", time: "03:00", weekdays: [5], every: 2, dom: 1, cron: "0 3 * * 6" };
  $("#sc_kind").value = sc.kind; $("#sc_time").value = sc.time || "03:00"; $("#sc_every").value = sc.every || 2; $("#sc_dom").value = sc.dom || 1; $("#sc_cron").value = sc.cron || "0 3 * * 6";
  $$("#sc_wd .chip").forEach((b) => b.setAttribute("aria-pressed", String((sc.weekdays || [5]).includes(+b.dataset.wd))));
  $("#p_rd").value = p.retention.daily; $("#p_rw").value = p.retention.weekly; $("#p_rm").value = p.retention.monthly;
  $("#p_conflict").value = p.conflict; $("#p_age").value = String(p.older_than_days); $("#p_verify").checked = p.verify;
  $("#p_keep").value = p.keep != null ? p.keep : 14; $("#p_skipun").checked = p.skip_unchanged !== false;
  $("#p_ex").value = (p.excludes || []).join(", "); $("#p_enabled").checked = p.enabled; $("#p_notify").checked = p.notify !== false;
  profMode = p.mode; $("#p_engine").innerHTML = `<option value="${p.engine}">${p.engine}</option>`; $("#p_engine").value = p.engine;
  $("#profDel").hidden = !editProf; $("#profMsg").hidden = true;
  renderModeUi(); $("#profDlg").showModal(); refreshCommand();
}
function profileBody() {
  return { name: $("#p_name").value, mode: profMode, engine: $("#p_engine").value,
    src: { source: $("#p_src").value, path: $("#p_srcpath").value }, dst: { source: $("#p_dst").value, path: $("#p_dstpath").value },
    interval: $("#p_interval").value, custom_minutes: $("#p_custom").value, schedule: $("#p_interval").value === "schedule" ? schedBody() : null,
    retention: { daily: $("#p_rd").value, weekly: $("#p_rw").value, monthly: $("#p_rm").value },
    conflict: $("#p_conflict").value, older_than_days: $("#p_age").value, verify: $("#p_verify").checked,
    excludes: $("#p_ex").value.split(",").map((x) => x.trim()).filter(Boolean), enabled: $("#p_enabled").checked, notify: $("#p_notify").checked,
    keep: $("#p_keep").value, skip_unchanged: $("#p_skipun").checked };
}
// navigator.clipboard only exists on https or localhost; the NAS is usually plain http, so fall back to execCommand.
async function copyText(text) {
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; } } catch { /* fall through */ }
  const ta = document.createElement("textarea");
  ta.value = text; ta.setAttribute("readonly", ""); ta.style.cssText = "position:fixed;top:0;left:0;opacity:0";
  const host = document.querySelector("dialog[open]") || document.body;  // inside the open dialog, or the page behind a modal blocks focus
  host.appendChild(ta); ta.select(); ta.setSelectionRange(0, text.length);
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { ok = false; }
  ta.remove();
  return ok;
}
let cmdTimer = 0, cmdSeq = 0;
function refreshCommand() {
  clearTimeout(cmdTimer);
  cmdTimer = setTimeout(async () => {
    const seq = ++cmdSeq;
    try {
      const r = await api("POST", "/api/profiles/preview-command", profileBody());
      if (seq !== cmdSeq) return;
      $("#cmdText").textContent = r.error ? "" : (r.command || "(no external command)");
      $("#cmdNotes").textContent = r.error ? r.error : (r.notes || []).join(" ");
      $("#cmdCopy").hidden = !!r.error || !r.command;
    } catch (e) { $("#cmdNotes").textContent = e.message; }
  }, 250);
}
$("#profDlg").addEventListener("input", refreshCommand);
$("#profDlg").addEventListener("change", refreshCommand);
$("#profDlg").addEventListener("click", (e) => { if (e.target.closest("[data-mode],#p_exAdd,.chip")) setTimeout(refreshCommand, 0); });
$("#cmdCopy").addEventListener("click", async () => { toast((await copyText($("#cmdText").textContent)) ? "Command copied" : "Select the command and copy it"); });
async function saveProfile() {
  const body = profileBody();
  try {
    if (editProf) await api("PUT", "/api/profiles/" + editProf.id, body); else await api("POST", "/api/profiles", body);
    $("#profDlg").close(); refresh();
  } catch (e) { const m = $("#profMsg"); m.hidden = false; m.textContent = e.message; }
}
async function showOutput(id) {
  const r = await api("GET", "/api/runs/" + id);
  $("#outTitle").textContent = `${r.profile_name}${r.dry ? " (dry run)" : ""}`;
  $("#outMeta").textContent = `${new Date(r.started * 1000).toLocaleString()} · ${r.status.toUpperCase()} · ${r.summary}`;
  outLines = (r.output || "").split("\n");
  $("#outQ").value = ""; $("#outDl").href = `/api/runs/${id}/log`;
  renderOutput();
  $("#outDlg").showModal();
}
let outLines = [];
function renderOutput() {
  const q = $("#outQ").value.trim().toLowerCase();
  const all = outLines.filter((l) => !q || l.toLowerCase().includes(q));
  const shown = all.slice(0, 20000);
  $("#outPre").textContent = shown.length ? shown.join("\n") + (all.length > shown.length ? `\n... ${all.length - shown.length} more lines, use Download log` : "") : (q ? "(no line matches)" : "(no output)");
  $("#outCount").textContent = q ? `${all.length} of ${outLines.length} lines` : `${outLines.length} lines`;
}
$("#outQ").addEventListener("input", renderOutput);
$("#outDel").addEventListener("click", () => { $("#outQ").value = "deleting "; renderOutput(); });
$("#outAll").addEventListener("click", () => { $("#outQ").value = ""; renderOutput(); });
$("#outCopy").addEventListener("click", async () => {
  const q = $("#outQ").value.trim().toLowerCase();
  const text = outLines.filter((l) => !q || l.toLowerCase().includes(q)).join("\n");
  toast((await copyText(text)) ? "Copied " + (q ? "the filtered lines" : "the whole output") : "Could not copy, use Download log");
});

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
    $("#pickList").innerHTML = r.items.length ? r.items.map((i) => { const it = typeof i === "string" ? { v: i, t: i } : i; return `<button class="pickrow" type="button" role="option" data-v="${esc(it.v)}">${FOLDER_SVG}<span>${esc(it.t)}</span></button>`; }).join("") : `<div class="empty">${esc(r.empty || "Nothing found")}</div>`;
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

// ---------- info bubbles ----------
const pop = document.createElement("div");
pop.className = "pop"; pop.hidden = true; pop.setAttribute("role", "tooltip");
function infoHtml(k) {
  if (k === "mode") { const m = MODES[profMode]; return `<strong>${esc(m.title)}</strong><ul>${m.lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`; }
  const t = {
    repos: "Repositories are the places your data lives: SMB shares, NFS exports and folders on the Docker host. Profiles copy data between them.",
    profiles: "A profile says what to copy from one repository to another, with which method, and when it runs.",
    history: "Every run is recorded here, scheduled or manual. Click the file icon to read the full output of a run.",
    command: "The exact command the app runs for this profile, built from what you have set above. Repository names stand in for the real mount paths. A dry run runs the same command with --dry-run added, which changes nothing. Changing the type, folders, excludes or options updates it right away. Copy it if you want to read it or try it yourself.",
    poweroff: "Waking and powering off are separate. If the host is already running, the job simply uses it. When this switch is on, the host is shut down after the job in every case, also when it was already running, unless another running job still needs it. A host that is already off is skipped.",
    when: `Every x minutes repeats a fixed time after the previous run. A schedule starts at fixed days and times in the server time zone (${S.timezone || "UTC"}). If the container was off at that time, the run starts once when it is back.`,
  }[k] || "";
  return `<p>${esc(t)}</p>`;
}
function hideInfo() { pop.hidden = true; pop._btn = null; }
function showInfo(btn) {
  if (!pop.hidden && pop._btn === btn) { hideInfo(); return; }
  pop.innerHTML = infoHtml(btn.dataset.info);
  (btn.closest("dialog") || document.body).append(pop);
  pop.hidden = false; pop._btn = btn;
  const r = btn.getBoundingClientRect();
  pop.style.left = Math.max(12, Math.min(r.left, innerWidth - pop.offsetWidth - 12)) + "px";
  let top = r.bottom + 8;
  if (top + pop.offsetHeight > innerHeight - 12) top = Math.max(12, r.top - pop.offsetHeight - 8);
  pop.style.top = top + "px";
}
document.addEventListener("click", (e) => {
  const b = e.target.closest(".info");
  if (b) { showInfo(b); return; }
  if (!e.target.closest(".pop")) hideInfo();
}, true);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideInfo(); });

// ---------- history ----------
let histSize = Number(localStorage.getItem("bo.histSize")) || 25, histLimit = histSize, histProfile = "";
const dur = (a, b) => { const s = Math.max(0, Math.round(b - a)); return s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min` : s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`; };
async function renderHistory() {
  const q = new URLSearchParams({ limit: String(histLimit) });
  if (histProfile) q.set("profile", histProfile);
  const [runs, cnt] = await Promise.all([api("GET", "/api/runs?" + q), api("GET", "/api/runs/count" + (histProfile ? "?profile=" + encodeURIComponent(histProfile) : ""))]);
  const rows = runs.map((r) => {
    const cls = { ok: "ok", warn: "warn", error: "err", stopped: "idle" }[r.status] || "idle";
    const word = { ok: "OK", warn: "Warning", error: "Failed", stopped: "Stopped" }[r.status] || r.status;
    return `<tr><td class="small" style="white-space:nowrap">${new Date(r.started * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}</td>
      <td style="font-weight:600">${esc(r.profile_name)}</td>
      <td><span class="badge b-${cls}">${word}${r.dry ? " (dry run)" : ""}</span></td>
      <td class="small" style="min-width:220px">${esc(r.summary)}</td>
      <td class="small" style="white-space:nowrap">${dur(r.started, r.ended)}</td>
      <td class="small mute">${r.manual ? "Manual" : "Schedule"}</td>
      <td>${ibtn("run-output", r.id, "file", "Show output")}</td></tr>`;
  }).join("");
  setHtml("#history", runs.length ? `<table><thead><tr><th>Started</th><th>Profile</th><th>Result</th><th>Summary</th><th>Duration</th><th>Trigger</th><th></th></tr></thead><tbody>${rows}</tbody></table>` : `<div class="empty">No runs yet.</div>`);
  $("#histMore").hidden = runs.length >= cnt.total || runs.length < histLimit;
  const info = runs.length ? (runs.length >= cnt.total ? `${cnt.total} run${cnt.total === 1 ? "" : "s"}` : `Showing ${runs.length} of ${cnt.total} runs`) : "";
  if ($("#histInfo").textContent !== info) $("#histInfo").textContent = info;
  const opts = `<option value="">All profiles</option>` + S.profiles.map((p) => `<option value="${p.id}" ${p.id === histProfile ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  if (lastHtml.histopts !== opts) { lastHtml.histopts = opts; $("#histProfile").innerHTML = opts; }
}
$("#histProfile").addEventListener("change", (e) => { histProfile = e.target.value; histLimit = histSize; renderHistory(); });
$("#histSize").value = String(histSize);
$("#histSize").addEventListener("change", (e) => { histSize = Number(e.target.value); localStorage.setItem("bo.histSize", histSize); histLimit = histSize; renderHistory(); });
$("#histMore").addEventListener("click", () => { histLimit += histSize; renderHistory(); });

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
      case "add-to-group": openSource(null, id); break;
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
$("#repoQ").addEventListener("input", (e) => { repoFilter.q = e.target.value; render(); });
$("#logProfile").addEventListener("change", (e) => { logProfile = e.target.value; renderLogs(); });
$("#s_wol").addEventListener("change", () => showSrcType(srcType));
$("#p_exAdd").addEventListener("click", addCommonExcludes);
$("#s_po").addEventListener("change", () => showSrcType(srcType));
$("#srcSave").addEventListener("click", saveSource);
$("#srcTest").addEventListener("click", () => testSourceForm(false));
$("#srcWake").addEventListener("click", () => testSourceForm(true));
$("#srcDel").addEventListener("click", async () => {
  if (!confirm(`Delete repository "${editSrc.name}"?`)) return;
  try { await api("DELETE", "/api/sources/" + editSrc.id); $("#srcDlg").close(); refresh(); } catch (e) { srcMsg(e.message, false); }
});
$("#profSave").addEventListener("click", saveProfile);
$("#profDel").addEventListener("click", async () => {
  if (!confirm(`Delete profile "${editProf.name}"? Copied files are not touched.`)) return;
  try { await api("DELETE", "/api/profiles/" + editProf.id); $("#profDlg").close(); refresh(); } catch (e) { const m = $("#profMsg"); m.hidden = false; m.textContent = e.message; }
});
$("#sshKeyBtn2").addEventListener("click", async () => {
  try { const k = await api("GET", "/api/ssh-key"); const pre = $("#sshKey2"); pre.hidden = false; pre.textContent = k.public_key; } catch (e) { srcMsg(e.message, false); }
});
$("#sshKeyBtn").addEventListener("click", async () => {
  try { const k = await api("GET", "/api/ssh-key"); const pre = $("#sshKey"); pre.hidden = false; pre.textContent = k.public_key + "\n\nPrivate key path in the container: " + k.private_key_path; } catch (e) { srcMsg(e.message, false); }
});
const THEME_ICON = { system: "monitor", light: "sun", dark: "moon" };
const THEME_NAME = { system: "System", light: "Light", dark: "Dark" };
function paintThemeSeg() {
  const p = BOTheme.pref();
  $("#themeSeg").innerHTML = Object.keys(THEME_NAME).map((k) => `<button type="button" role="radio" data-theme="${k}" aria-checked="${p === k}">${svg(THEME_ICON[k], 16)}${THEME_NAME[k]}</button>`).join("");
}
$("#themeSeg").addEventListener("click", (e) => { const b = e.target.closest("[data-theme]"); if (b) { BOTheme.setPref(b.dataset.theme); paintThemeSeg(); } });
function showTab(t) {
  $$("#setDlg .tab").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === t)));
  $("#tab_appearance").hidden = t !== "appearance"; $("#tab_notifications").hidden = t !== "notifications";
}
$("#setDlg .tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) showTab(b.dataset.tab); });
$("#settingsBtn").innerHTML = svg("gear");

// ---------- settings ----------
const EVENTS = [["start", "A job starts"], ["ok", "A job finishes successfully"], ["warn", "A job finishes with warnings"], ["error", "A job fails"],
  ["stopped", "A job is stopped"], ["woke", "A standby host is woken"], ["poweroff", "A host is powered off"], ["space", "A repository is almost full"]];
let accentSel = "green";
function applyAppearance() {
  if (!S.settings || $("#setDlg").open) return;
  const a = S.settings.appearance, key = a.accent + "|" + a.neutral_title + "|" + a.neutral_bars;
  if (lastHtml.appearance !== key) { lastHtml.appearance = key; BOTheme.setAccent(a.accent, a.neutral_title, a.neutral_bars); }
}
function paintSwatches() {
  const hexOf = (a) => BOTheme.hex(a), custom = !BOTheme.PRESETS[accentSel];
  $("#swatches").innerHTML = Object.entries(BOTheme.PRESETS).map(([k, h]) => `<button class="sw" type="button" data-sw="${k}" style="background:${h}" aria-pressed="${accentSel === k}" title="${k[0].toUpperCase() + k.slice(1)}" aria-label="${k}"></button>`).join("")
    + `<span class="swc" data-on="${custom}" title="Custom colour"><input type="color" id="st_color" value="${hexOf(custom ? accentSel : "green").toLowerCase()}" aria-label="Custom colour"></span>`;
}
function setMsg(id, text, ok) { const m = $(id); m.hidden = !text; m.textContent = text || ""; m.className = "msg " + (ok ? "ok" : "err"); }
function openSettings() {
  const c = S.settings; if (!c) return;
  accentSel = c.appearance.accent; paintSwatches(); paintThemeSeg(); showTab("appearance");
  $("#st_neutral").checked = c.appearance.neutral_title; $("#st_bars").checked = c.appearance.neutral_bars;
  $("#evGrid").innerHTML = EVENTS.map(([k, t]) => `<label class="chk"><input type="checkbox" data-ev="${k}" ${c.events[k] ? "checked" : ""}> ${t}</label>`).join("");
  $("#st_dry").checked = c.dry_runs; $("#st_space").value = c.space_alert;
  $("#tg_on").checked = c.telegram.enabled; $("#tg_token").value = ""; $("#tg_token").placeholder = c.telegram.has_token ? "Saved (leave empty to keep)" : "123456:ABC… from @BotFather";
  $("#tg_chat").value = c.telegram.chat_id;
  const e = c.email;
  $("#em_on").checked = e.enabled; $("#em_host").value = e.host; $("#em_port").value = e.port; $("#em_sec").value = e.security;
  $("#em_user").value = e.user; $("#em_pass").value = ""; $("#em_pass").placeholder = e.has_password ? "Saved (leave empty to keep)" : ""; $("#em_from").value = e.sender; $("#em_to").value = e.to; $("#em_attach").value = e.attach_log || "problems";
  ["#tgMsg", "#emMsg", "#setMsg"].forEach((m) => setMsg(m, ""));
  $("#setDlg").showModal();
}
const tgBody = () => ({ telegram: { token: $("#tg_token").value, chat_id: $("#tg_chat").value } });
const emBody = () => ({ email: { host: $("#em_host").value, port: $("#em_port").value, security: $("#em_sec").value, user: $("#em_user").value, password: $("#em_pass").value, sender: $("#em_from").value, to: $("#em_to").value, attach_log: $("#em_attach").value } });
function settingsBody() {
  const events = {}; $$("#evGrid [data-ev]").forEach((i) => { events[i.dataset.ev] = i.checked; });
  return { appearance: { accent: accentSel, neutral_title: $("#st_neutral").checked, neutral_bars: $("#st_bars").checked }, events, dry_runs: $("#st_dry").checked, space_alert: $("#st_space").value,
    telegram: { enabled: $("#tg_on").checked, ...tgBody().telegram }, email: { enabled: $("#em_on").checked, ...emBody().email } };
}
$("#settingsBtn").addEventListener("click", openSettings);
$("#swatches").addEventListener("click", (e) => {
  const b = e.target.closest("[data-sw]"); if (!b) return;
  accentSel = b.dataset.sw; previewAccent(); paintSwatches();
});
$("#swatches").addEventListener("input", (e) => {
  if (e.target.id !== "st_color") return;
  accentSel = e.target.value.toUpperCase(); previewAccent();
  $$("#swatches .sw").forEach((b) => b.setAttribute("aria-pressed", "false")); $(".swc").dataset.on = "true";
});
const previewAccent = () => BOTheme.setAccent(accentSel, $("#st_neutral").checked, $("#st_bars").checked);
["#st_neutral", "#st_bars"].forEach((id) => $(id).addEventListener("change", previewAccent));
$("#setDlg").addEventListener("close", () => { delete lastHtml.appearance; if (S.settings) { const a = S.settings.appearance; BOTheme.setAccent(a.accent, a.neutral_title, a.neutral_bars); } });
$("#setSave").addEventListener("click", async () => {
  try { S.settings = await api("PUT", "/api/settings", settingsBody()); $("#setDlg").close(); toast("Settings saved."); }
  catch (e) { setMsg("#setMsg", e.message, false); }
});
async function sendTest(channel, body, msgId, btn) {
  btn.disabled = true; setMsg(msgId, "Sending…", true);
  try { await api("POST", "/api/settings/test/" + channel, body); setMsg(msgId, "Test message sent. Check " + (channel === "email" ? "your inbox." : "Telegram."), true); }
  catch (e) { setMsg(msgId, e.message, false); }
  btn.disabled = false;
}
$("#tgTest").addEventListener("click", (e) => sendTest("telegram", tgBody(), "#tgMsg", e.currentTarget));
$("#emTest").addEventListener("click", (e) => sendTest("email", emBody(), "#emMsg", e.currentTarget));
$("#tgFind").addEventListener("click", () => openList("Chats that wrote to the bot",
  async () => { const r = await api("POST", "/api/settings/telegram-chats", { token: $("#tg_token").value }); return { items: r.chats.map((c) => ({ v: c.id, t: `${c.name} (${c.id})` })), empty: "No chats yet. Send any message to your bot in Telegram, then try again." }; },
  (v) => { $("#tg_chat").value = v; }));
$("#em_sec").addEventListener("change", () => { const v = $("#em_sec").value; $("#em_port").value = v === "ssl" ? 465 : v === "none" ? 25 : 587; });

$("#p_modes").innerHTML = Object.entries(MODES).map(([k, m]) => `<button class="tile" type="button" role="radio" data-mode="${k}" aria-checked="false"${m.legacy ? " hidden" : ""}><span class="ti">${svg(m.icon, 20)}</span><b>${esc(m.label)}</b><small>${esc(m.tag)}</small></button>`).join("");
$("#profX").innerHTML = svg("x", 18); $("#setX").innerHTML = svg("x", 18);
$("#p_interval").addEventListener("change", showSched);
$("#sc_kind").addEventListener("change", showSched);
["#sc_time", "#sc_every", "#sc_dom", "#sc_cron"].forEach((i) => $(i).addEventListener("input", previewSched));
$("#sc_wd").addEventListener("click", (e) => { const b = e.target.closest(".chip"); if (!b) return; b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true")); previewSched(); });
refresh();
setInterval(refresh, 2000);
