"use strict";

/* ------------------------------------------------------------------ bridge */
const TOKEN = (location.hash.match(/token=([\w-]+)/) || [])[1] || "";
// Inside the Nil desktop window, unless Nil's own web server (browser demo, boot drive) marked the page.
const APP = !document.querySelector('meta[name="nil-mode"]') && !TOKEN;
function bridgeReady() {
  if (window.pywebview && window.pywebview.api && window.pywebview.api.info) return Promise.resolve();
  return new Promise(res => {
    window.addEventListener("pywebviewready", res, { once: true });
    const t = setInterval(() => { if (window.pywebview && window.pywebview.api && window.pywebview.api.info) { clearInterval(t); res(); } }, 50);
  });
}
async function call(name, ...args) {
  try {
    if (APP) { await bridgeReady(); return (await window.pywebview.api[name](...args)) || {}; }
    if (window.pywebview && window.pywebview.api) return (await window.pywebview.api[name](...args)) || {};
    const r = await fetch("/api/" + name, { method: "POST", headers: { "Content-Type": "application/json", "X-Nil-Token": TOKEN }, body: JSON.stringify(args) });
    if (!r.ok) return { error: "Nil's engine refused the request (" + r.status + ")." };
    return await r.json();
  } catch (e) {
    return { error: "Couldn't reach Nil's engine: " + (e && e.message || e) };
  }
}

/* ------------------------------------------------------------------ helpers */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

function size(n) {
  if (!n) return "";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0;
  while (n >= 1000 && i < u.length - 1) { n /= 1000; i++; }
  return (n >= 100 || i === 0 ? n.toFixed(0) : n.toFixed(1)) + " " + u[i];
}
function eta(s) {
  if (s == null || !isFinite(s)) return "";
  s = Math.max(0, Math.round(s));
  if (s >= 3600) return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min left`;
  if (s >= 60) return `${Math.floor(s / 60)} min ${s % 60} s left`;
  return `${s} s left`;
}
function toast(msg, bad) {
  const t = $("#toast"); t.textContent = msg; t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.className = ""), 3600);
}

const ICON = {
  hdd: '<svg viewBox="0 0 36 36"><rect x="5" y="7" width="26" height="22" rx="3" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="18" cy="17" r="6" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="18" cy="17" r="1.6" fill="currentColor"/><path d="M9 25h4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  nvme: '<svg viewBox="0 0 36 36"><rect x="3" y="13" width="30" height="10" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.8"/><rect x="8" y="15.5" width="6" height="5" fill="currentColor"/><rect x="16" y="15.5" width="6" height="5" fill="currentColor" opacity=".5"/><path d="M33 16v4" stroke="currentColor" stroke-width="3"/></svg>',
  ssd: '<svg viewBox="0 0 36 36"><rect x="6" y="6" width="24" height="24" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M11 12h14M11 17h14M11 22h8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  usb: '<svg viewBox="0 0 36 36"><rect x="10" y="13" width="20" height="12" rx="3" fill="none" stroke="currentColor" stroke-width="1.8"/><rect x="3" y="15" width="7" height="8" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M5 18h1.5M5 20.5h1.5" stroke="currentColor" stroke-width="1.4"/></svg>',
  sd: '<svg viewBox="0 0 36 36"><path d="M10 5h12l6 6v20H10z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M14 9v4M17.5 9v4M21 9v4" stroke="currentColor" stroke-width="1.6"/></svg>',
  android: '<svg viewBox="0 0 36 36"><rect x="10" y="3" width="16" height="30" rx="3" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M16 29h4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
  ios: '<svg viewBox="0 0 36 36"><rect x="10" y="3" width="16" height="30" rx="4.5" fill="none" stroke="currentColor" stroke-width="1.8"/><rect x="15" y="5.5" width="6" height="2" rx="1" fill="currentColor"/></svg>',
};

/* ------------------------------------------------------------------ drive map */
const DATA = ["#c9a27e", "#8fa6b8", "#b7867f", "#9db08a", "#a99bbd"];
const C = { free: "#e4e7e1", noise: "#c3cbe0", erased: "#ffffff", line: "#d5d9d2", ok: "#cfe8da", okLine: "#1e7a55" };

function rng(seed) {
  let h = 2166136261;
  for (const ch of seed) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
  return () => ((h = Math.imul(h ^ (h >>> 15), 2246822507) ^ Math.imul(h ^ (h >>> 13), 3266489909)) >>> 0) / 4294967296;
}

class DriveMap {
  constructor(canvas, { seed, rows = 13, spare = false, used = 0.72, cells = null, fake = false }) {
    this.cv = canvas; this.rows = rows; this.spareRows = spare ? 2 : 0; this.used = used; this.seed = seed;
    this.cells = cells; this.fake = fake;
    this.cell = 11; this.gap = 3;
    this.target = { rnd: 0, zero: 0, ver: 0, san: 0, fill: 0 };
    this.shown = { ...this.target };
    this.layout();
    this.ro = new ResizeObserver(() => { this.layout(); this.draw(); });
    this.ro.observe(canvas);
    this.loop = this.loop.bind(this); requestAnimationFrame(this.loop);
  }
  layout() {
    const w = this.cv.clientWidth || 600, s = this.cell + this.gap;
    this.cols = Math.max(10, Math.floor((w + this.gap) / s));
    this.labelH = this.spareRows ? 30 : 0;
    const h = this.rows * s + (this.spareRows ? this.labelH + this.spareRows * s : 0) - this.gap;
    const dpr = window.devicePixelRatio || 1;
    this.cv.width = Math.round(w * dpr); this.cv.height = Math.round(h * dpr); this.cv.style.height = h + "px";
    this.ctx = this.cv.getContext("2d"); this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const r = rng(this.seed), main = this.cols * this.rows, n = this.cols * (this.rows + this.spareRows);
    this.base = []; this.rank = []; this.freeRank = [];
    let run = 0, col = 0;
    for (let i = 0; i < n; i++) {
      if (i < main && !this.fake) {
        // Real drives: each cell shows what Nil actually read at that spot (see Api.peek).
        // Until that arrives the drive is shown as unknown (-1), never as made-up files.
        if (!this.cells) this.base.push(-1);
        else {
          const has = this.cells[Math.min(this.cells.length - 1, Math.floor(i * this.cells.length / main))];
          this.base.push(has ? 1 + (Math.floor(i / 9) * 7 + Math.floor(i / 23)) % DATA.length : 0);
        }
      } else if (i >= main) {               // hidden spare area: no software can read it, so it's unknown
        this.base.push(-1);
      } else {                              // phone illustration
        if (run <= 0) { run = 2 + Math.floor(r() * 14); col = r() < this.used ? 1 + Math.floor(r() * DATA.length) : 0; }
        this.base.push(col); run--;
      }
      this.rank.push(r());
    }
    const free = this.base.map((b, i) => (b === 0 ? i : -1)).filter(i => i >= 0);
    free.forEach((idx, k) => (this.freeRank[idx] = k / Math.max(1, free.length)));
  }
  set(t) { Object.assign(this.target, t); if (reduced) Object.assign(this.shown, this.target); }
  setCells(cells) { this.cells = cells; this.layout(); this.draw(); }
  loop() {
    if (!this.cv.isConnected) { this.ro.disconnect(); return; }
    let moving = false;
    for (const k in this.target) {
      const d = this.target[k] - this.shown[k];
      if (Math.abs(d) > 0.0005) { this.shown[k] += d * 0.18; moving = true; } else this.shown[k] = this.target[k];
    }
    if (moving || !this._drawn) { this.draw(); this._drawn = true; }
    requestAnimationFrame(this.loop);
  }
  colorFor(i, spare) {
    const s = this.shown, mainN = this.cols * this.rows, p = spare ? 0 : i / mainN, b = this.base[i];
    if (!spare && p < s.ver) return "ok";
    if (s.san > 0 && this.rank[i] < s.san) return s.ver > 0 && this.rank[i] < s.ver ? "ok" : "erased";
    if (!spare && p < s.zero) return "erased";
    if (!spare && p < s.rnd) return "noise";
    if (b === 0 && s.fill > 0 && this.freeRank[i] < s.fill) return "noise";
    return b === -1 ? "unknown" : b === 0 ? "free" : DATA[b - 1];
  }
  draw() {
    const g = this.ctx, s = this.cell + this.gap, w = this.cv.clientWidth;
    g.clearRect(0, 0, w, this.cv.height);
    const cellAt = (i, x, y, spare) => {
      const c = this.colorFor(i, spare);
      g.fillStyle = c === "ok" ? C.ok : c === "erased" ? C.erased : c === "noise" ? C.noise : c === "free" ? C.free : c === "unknown" ? "#eef0ec" : c;
      g.fillRect(x, y, this.cell, this.cell);
      if (c === "erased" || c === "ok") {
        g.strokeStyle = c === "ok" ? C.okLine : C.line; g.lineWidth = 1;
        g.strokeRect(x + 0.5, y + 0.5, this.cell - 1, this.cell - 1);
      }
    };
    let i = 0;
    for (let r = 0; r < this.rows; r++) for (let c = 0; c < this.cols; c++, i++) cellAt(i, c * s, r * s, false);
    if (this.spareRows) {
      const y0 = this.rows * s + this.labelH;
      g.fillStyle = "#5b6573"; g.font = '600 12px "Schibsted Grotesk", "Segoe UI", sans-serif';
      g.fillText("Hidden spare area: no software can read or erase it, only the drive's own firmware can. Its contents are unknown.", 0, y0 - 10);
      for (let r = 0; r < this.spareRows; r++) for (let c = 0; c < this.cols; c++, i++) {
        const x = c * s, y = y0 + r * s;
        cellAt(i, x, y, true);
        if (this.colorFor(i, true) !== "erased" && this.colorFor(i, true) !== "ok") {
          g.strokeStyle = "rgba(27,36,48,.35)"; g.beginPath(); g.moveTo(x, y + this.cell); g.lineTo(x + this.cell, y); g.stroke();
        }
      }
    }
  }
  fromJob(j) {
    const p = j.total ? j.done / j.total : 0, m = j.method_used || j.method, t = {};
    const random = m === "overwrite_random", sanitize = m && m.startsWith("sanitize");
    if (j.phase === "write_random") Object.assign(t, { rnd: p });
    if (j.phase === "write_zero" || j.phase === "smart") Object.assign(t, { rnd: random ? 1 : 0, zero: p });
    if (j.phase === "sanitize") Object.assign(t, { san: p });
    if (j.phase === "verify" && sanitize) Object.assign(t, { san: 1, ver: p });
    if (j.phase === "verify" && !sanitize) Object.assign(t, { rnd: random ? 1 : 0, zero: 1, ver: p });
    if (j.phase === "write_image") Object.assign(t, { rnd: p });
    if (j.phase === "verify" && j.method === "make_boot") { this.set({ rnd: 1, ver: p }); return; }
    if (j.method === "make_boot" && j.state === "done") { this.set({ rnd: 1, ver: 1 }); return; }
    if (j.phase === "fill") Object.assign(t, { fill: p });
    if (j.phase === "cleanup") Object.assign(t, { fill: 1 });
    if (j.state === "done" && !sanitize && m !== "fill") Object.assign(t, { zero: 1, ver: 1, rnd: random ? 1 : 0 });
    if (j.state === "done" && sanitize) Object.assign(t, { san: 1, ver: 1 });
    this.set(t);
  }
}

/* ------------------------------------------------------------------ state */
const S = { multi: false, picked: new Set(), view: {}, peeks: {}, tab: "drives", info: {}, drives: [], phones: [], tools: {}, sel: null, jobs: {}, snaps: {}, phoneDone: {}, map: null, healthAsked: {} };
const KINDS = [["hdd", "Hard drive"], ["ssd", "SATA SSD"], ["nvme", "NVMe SSD"], ["usb", "Pen drive"], ["sd", "SD / memory card"]];
const label = d => d.kind ? d.kind_label : "Type not confirmed";
const hasSpare = d => d.kind !== "hdd";

async function load() {
  S.info = await call("info");
  const i = S.info;
  document.body.classList.toggle("boot", !!i.boot);
  $("#mode").innerHTML = i.demo ? '<span class="demo-pill">Demo</span>Nothing real will be wiped.'
    : i.boot ? `<b>Nil Boot</b> is running from your pen drive. ${esc(i.boot_note || "")}`
    : i.admin ? "Running as <b>administrator</b>." : "<b>Not administrator.</b> Restart Nil to wipe drives.";
  if (i.boot) {
    $(".tabs").innerHTML = '<button role="tab" data-tab="drives" aria-selected="true">This computer\'s drives</button>';
    $(".foot-actions").innerHTML = '<button class="ghost" id="refresh">Refresh</button><button class="ghost" data-power="reboot">Restart</button><button class="ghost" data-power="off">Shut down</button>';
  }
  bindChrome();
  if (!i.boot) watchUpdates();
  watchDevices();          // start watching first, so a problem in the first scan can't stop it
  try { await refresh(); } catch (e) { reportError("first scan: " + (e && e.stack || e)); }
}

/* Nil updates itself in the background. This only shows what happened. */
async function watchUpdates() {
  const show = async () => {
    const u = await call("update_status").catch(() => null);
    const box = $("#upd"); if (!u || u.error && !u.version || !box) return;
    if (u.installed) {
      box.hidden = false;
      box.innerHTML = `<span><b>Nil ${esc(u.installed)}</b> is installed.</span><button class="quiet" id="upd-go">Restart now</button>`;
      $("#upd-go").onclick = async () => { const r = await call("restart_now"); if (r.error) toast(r.error, true); };
    } else {
      box.hidden = false;
      box.innerHTML = `<span class="small">Nil ${esc(u.version)}${u.auto ? (u.checking ? ", checking for updates" : ", updates itself") : ""}</span>`;
    }
  };
  await show();
  setInterval(show, 60000);
  // while a helper tool is still being set up, look again every few seconds so the phone tab updates by itself
  setInterval(() => {
    const t = S.tools || {};
    if (S.tab === "phones" && ["android", "iphone", "apple"].some(k => t[k] && !t[k].ready)) refresh(true);
  }, 8000);
}

function bindChrome() {
  $("#refresh").onclick = () => refresh().then(() => toast("Device list updated"));
  const certs = $("#certs"); if (certs) certs.onclick = () => openTab("history");
  const sets = $("#settings"); if (sets) sets.onclick = () => openTab("settings");
  document.querySelectorAll("[data-power]").forEach(b => b.onclick = async () => {
    const r = await call("power", b.dataset.power); if (r.error) toast(r.error, true);
  });
  document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => openTab(b.dataset.tab));
}

function openTab(tab) {
  S.tab = tab; S.multi = false;
  if (tab === "laptop") S._imgAsked = false;          // look again: a download may be due or may have finished
  document.querySelectorAll(".tabs button").forEach(x => x.setAttribute("aria-selected", x.dataset.tab === tab));
  document.querySelectorAll(".foot-actions [data-goto]").forEach(x => x.setAttribute("aria-pressed", x.dataset.goto === tab));
  S.sel = ["files", "history", "settings"].includes(tab) ? tab : defaultSel(); renderList(); renderStage();
}

function pool() { return S.tab === "phones" ? S.phones : S.tab === "laptop" ? S.drives.filter(d => d.boot_ok) : S.tab === "drives" ? S.drives : []; }
function defaultSel() { const p = pool(); return (p.find(x => !x.protected) || p[0] || {}).id || null; }

async function refresh(quiet = false) {
  const [d, p] = await Promise.all([call("drives"), S.info.boot ? { phones: [] } : call("phones")]);
  const before = new Map([...S.drives, ...S.phones].map(x => [x.id, x.name]));
  S.drives = d.drives || []; S.drivesError = d.error;
  S.phones = p.phones || []; S.tools = p.tools || {};
  const selGone = !pool().find(x => x.id === S.sel);
  if (selGone) S.sel = defaultSel();
  renderList();
  // A quiet (automatic) refresh never redraws the screen you're on, so a half-typed confirmation
  // code is never lost; it only does when the device you were looking at is gone or a new one
  // appeared on an empty screen.
  if (!quiet || selGone) renderStage();
  if (quiet) {
    const now = [...S.drives, ...S.phones];
    const added = now.filter(x => !before.has(x.id)), removed = [...before].filter(([id]) => !now.find(x => x.id === id));
    if (added.length) toast(`Connected: ${added.map(x => x.name).join(", ")}`);
    else if (removed.length) toast(`Removed: ${removed.map(([, n]) => n).join(", ")}`);
  }
}

// Watch for drives and phones being plugged in or removed. The check is cheap (no full scan);
// only when something changed does Nil rescan, twice, because Windows can take a moment to
// finish setting up a newly plugged drive.
let lastSig = null, catchUp = null;
// In the desktop app the engine itself watches for devices and calls this when something changes.
window.nilDevicesChanged = disks => { catchUp = { want: disks, until: Date.now() + 30000 }; };

async function watchDevices() {
  // This loop must never die: every step is guarded, and the next check is always scheduled.
  try {
    if (!APP) {                              // browser / boot drive: poll the engine for changes
      const r = await call("signature");
      if (r.sig != null) {
        if (lastSig !== null && r.sig !== lastSig) catchUp = { want: r.disks, until: Date.now() + 30000 };
        lastSig = r.sig;
      } else if (r.error) reportError("signature: " + r.error);
    }
    if (catchUp) {
      // Windows can take several seconds to add a new drive to its disk list: keep rescanning until
      // the list has as many disks as are actually connected, for up to 30 seconds.
      await refresh(true);
      const have = S.drives.filter(d => !d.demo).length;
      if (catchUp.want == null || have === catchUp.want || Date.now() > catchUp.until) catchUp = null;
    }
  } catch (e) {
    reportError("watcher: " + (e && e.stack || e));
  } finally {
    setTimeout(watchDevices, catchUp ? 2000 : 1000);
  }
}

function reportError(msg) { try { call("client_log", String(msg).slice(0, 2000)); } catch (_) {} }
window.addEventListener("error", e => reportError("js: " + e.message + " @" + e.lineno));
window.addEventListener("unhandledrejection", e => reportError("js promise: " + (e.reason && e.reason.stack || e.reason)));

/* ------------------------------------------------------------------ list */
function renderList() {
  const list = $("#list");
  if (S.tab === "laptop") { list.innerHTML = laptopRail(); return; }
  if (["files", "history", "settings"].includes(S.tab)) { list.innerHTML = sideNote(); return; }
  const items = pool();
  if (!items.length) {
    list.innerHTML = S.tab === "drives"
      ? `<div class="list-empty"><strong>No drives found</strong>${esc(S.drivesError || "Plug in a drive, pen drive or card reader, then press Refresh.")}</div>`
      : `<div class="list-empty"><strong>No phone connected</strong>Connect one with a USB cable, then press Refresh.</div>`;
    return;
  }
  list.innerHTML = (S.tab === "drives" && items.length > 1 && !S.info.boot || S.multi ? multiBar() : "") + items.map(x => {
    const kind = S.tab === "drives" ? x.kind : x.platform;
    const letters = (x.volumes || []).map(v => v.letter && v.letter + ":").filter(Boolean).join(" ");
    const meta = S.tab === "drives" ? `${label(x)}, ${size(x.display_size || x.size)}${letters ? ", " + letters : ""}` : (x.os || "Phone");
    const jid = S.jobs[x.id], snap = jid && S.snaps[jid];
    const pct = snap && snap.state === "running" ? Math.floor(snap.total ? 100 * snap.done / snap.total : 0) : null;
    if (S.multi && S.tab === "drives") {
      const can = !x.protected && x.kind;
      return `<label class="item pick ${can ? "" : "off"}"><input type="checkbox" data-pick="${esc(x.id)}" ${S.picked.has(x.id) ? "checked" : ""} ${can ? "" : "disabled"}>
        <span><span class="name">${esc(x.name)}</span><br><span class="meta">${esc(meta)}</span>
        ${x.protected ? `<br><span class="lock">Protected</span>` : !x.kind ? `<br><span class="lock">Choose its type first</span>` : ""}</span>
        ${pct != null ? `<span class="pct-chip">${pct}%</span>` : "<span></span>"}</label>`;
    }
    return `<button class="item" data-id="${esc(x.id)}" aria-current="${x.id === S.sel}">
      ${ICON[kind] || ICON.ssd}
      <span><span class="name">${esc(x.name)}</span><br><span class="meta">${esc(meta)}</span>
      ${x.protected ? `<br><span class="lock">Protected. ${esc(x.protected)}</span>` : ""}</span>
      ${pct != null ? `<span class="pct-chip">${pct}%</span>` : "<span></span>"}
    </button>`;
  }).join("");
}

$("#list").addEventListener("click", e => {
  if (e.target.closest("[data-multi]")) { S.multi = !S.multi; S.picked = new Set(); renderList(); renderStage(); return; }
  const pick = e.target.closest("[data-pick]");
  if (pick) {
    pick.checked ? S.picked.add(pick.dataset.pick) : S.picked.delete(pick.dataset.pick);
    const c = document.querySelector(".multibar .small"); if (c) c.textContent = `${S.picked.size} chosen`;
    renderStage(); return;
  }
  const b = e.target.closest("button.item"); if (!b) return;
  S.sel = b.dataset.id; renderList(); renderStage();
});

/* ------------------------------------------------------------------ stage: drives */
function renderStage() {
  const st = $("#stage");
  if (S.tab === "files") return renderFiles(st);
  if (S.tab === "history") return renderHistory(st);
  if (S.tab === "settings") return renderSettings(st);
  if (S.tab === "drives" && S.multi) return renderBatch(st);
  if (S.tab === "phones") return renderPhone(st, S.phones.find(p => p.id === S.sel));
  if (S.tab === "laptop") return renderLaptop(st);
  const d = S.drives.find(x => x.id === S.sel);
  if (!d) {
    st.innerHTML = `<div class="view"><div class="empty"><h1>Plug in what you want to erase</h1>
      <p>Nil works with hard drives, SSDs, pen drives and memory cards. It detects each one and uses the method that actually works for that kind of storage.</p></div></div>`;
    return;
  }
  const jid = S.jobs[d.id], j = jid && S.snaps[jid];
  if (j && j.method === "check") return renderCheckJob(st, d, j);
  if (j && j.method !== "make_boot") return renderJob(st, d, j);
  renderDrive(st, d);
  if (!d.health && !S.healthAsked[d.id] && !d.protected && d.kind) askHealth(d);
}

async function askHealth(d) {
  S.healthAsked[d.id] = true;
  const h = await call("health", d.id);
  if (h.error) return;
  const r = await call("drives");
  if (r.drives) { S.drives = r.drives; if (S.sel === d.id && !S.jobs[d.id]) renderStage(); }
}

function volumesLine(d) {
  const v = (d.volumes || []).filter(x => x.size);
  if (!v.length) return '<p class="vols empty-vols">No files Nil can see (no readable partitions).</p>';
  return `<ul class="vols">${v.map(x => `<li><b>${x.letter ? esc(x.letter) + ":" : esc(x.fs || "Partition")}</b> ${esc(x.label || "No name")}
    <span>${x.used != null ? (x.used ? `${size(x.used)} used of ${size(x.size)}` : `empty, ${size(x.size)}`) : size(x.size)}${x.fs && x.letter ? ", " + esc(x.fs) : ""}</span></li>`).join("")}</ul>`;
}

function healthLine(d) {
  const h = d.health;
  if (!h) return d.protected ? "" : '<p class="health muted">Checking the drive\'s health…</p>';
  if (!h.available) return `<p class="health muted">${esc(h.reason || "Health data not available.")}</p>`;
  const bits = [h.passed === false ? "Drive reports it is failing" : "Healthy",
    h.power_on_hours != null ? `${Number(h.power_on_hours).toLocaleString()} hour${h.power_on_hours === 1 ? "" : "s"} powered on` : "",
    h.percent_used != null ? `${h.percent_used}% of rated life used` : "",
    h.reallocated != null ? `${h.reallocated} moved sectors` : ""].filter(Boolean);
  return `<p class="health ${h.warnings.length ? "warnh" : "okh"}"><i></i>${esc(bits.join(", "))}</p>
    ${h.warnings.map(w => `<p class="hw">${esc(w)}</p>`).join("")}`;
}

function head(d) {
  const facts = [d.model && d.model !== d.name ? "Model " + d.model : "", size(d.display_size || d.size),
    d.serial ? "serial " + d.serial : "", d.firmware ? "firmware " + d.firmware : "", d.bus ? "connected by " + d.bus : ""].filter(Boolean);
  let chip;
  if (d.chosen_by_user) chip = `<span class="detected user"><i></i>You chose: ${esc(d.kind_label)}</span>`;
  else if (!d.kind) chip = `<span class="detected unknown"><i></i>Type not confirmed</span>`;
  else chip = `<span class="detected ${d.confidence}"><i></i>Detected as ${esc(d.kind_label)}${d.confidence === "likely" ? " (likely)" : ""}</span>`;
  return `<div class="head"><h1>${esc(d.name)}</h1><div class="sub">${esc(facts.join(", "))}</div>
    <div class="why-row">${chip}<button class="link" id="howbtn" aria-expanded="false">How Nil knows</button></div>
    <div class="how" id="how" hidden><ul>${(d.evidence || []).map(e => `<li>${esc(e)}</li>`).join("")}</ul>
      ${d.kind && !d.protected ? `<label class="change">Wrong type? <select id="kindsel"><option value="">Choose…</option>
        ${KINDS.map(([k, l]) => `<option value="${k}" ${k === d.kind ? "disabled" : ""}>${l}</option>`).join("")}
        ${d.chosen_by_user ? '<option value="__reset">Go back to what Nil detected</option>' : ""}</select></label>
        ${d.confidence === "sure" && !d.chosen_by_user ? '<p class="small">Nil is sure about this one. Only change it if you know the drive well.</p>' : ""}` : ""}
    </div>
    <div class="onit"><h2>On this drive</h2>${volumesLine(d)}${healthLine(d)}</div></div>`;
}

function bindHead(d) {
  const b = $("#howbtn"); if (!b) return;
  b.addEventListener("click", () => { const h = $("#how"); h.hidden = !h.hidden; b.setAttribute("aria-expanded", !h.hidden); });
  $("#kindsel")?.addEventListener("change", async e => {
    const v = e.target.value; if (!v) return;
    await call("set_kind", d.id, v === "__reset" ? null : v); await refresh();
    toast(v === "__reset" ? "Back to the detected type" : "Type changed. Nil will use the method for this type.");
  });
}

function realMap(d) {
  S.map = new DriveMap($("#map"), { seed: d.id, spare: hasSpare(d), cells: S.peeks[d.id] || null });
  const note = $("#mapnote");
  if (!S.peeks[d.id]) {
    if (note) note.textContent = "Looking inside the drive…";
    const m = S.map;
    call("peek", d.id).then(r => {
      if (r.cells) { S.peeks[d.id] = r.cells; if (m.cv.isConnected) m.setCells(r.cells); }
      if (note && note.isConnected) note.textContent = r.cells ? peekNote(r.cells) : "Nil couldn't look inside this drive.";
    });
  } else if (note) note.textContent = peekNote(S.peeks[d.id]);
}
function peekNote(cells) {
  const pct = Math.round(100 * cells.reduce((a, b) => a + b, 0) / cells.length);
  return pct === 0 ? "Nil checked 400 spots across the drive: all blank."
    : `Nil checked 400 spots across the drive: data at about ${pct}% of them.`;
}

function mapBlock() {
  return `<div class="map"><canvas id="map"></canvas><p class="small" id="mapnote"></p></div>
    <div class="legend"><span><i style="background:${DATA[0]}"></i>Has data</span><span><i style="background:${C.free}"></i>Blank</span>
    <span><i style="background:${C.noise}"></i>Random data</span><span><i style="background:#fff;border:1px solid ${C.line}"></i>Erased</span>
    <span><i style="background:${C.ok};border:1px solid ${C.okLine}"></i>Erased and checked</span></div>`;
}

function chooser() {
  return `<div class="chooser"><h2>Nil couldn't tell what kind of drive this is</h2>
    <p>Choose the type yourself. If you're not sure, pick <b>SATA SSD</b>: Nil will treat it as flash storage and won't promise more than it can check.</p>
    <div class="kinds">${KINDS.map(([k, l]) => `<button class="ghost" data-kind="${k}">${l}</button>`).join("")}</div></div>`;
}

function viewTabs(d) {
  const v = S.view[d.id] || "erase";
  return `<div class="subtabs" role="tablist">
    <button role="tab" data-view="erase" aria-selected="${v === "erase"}">Erase</button>
    <button role="tab" data-view="parts" aria-selected="${v === "parts"}">Partitions</button>
    <button role="tab" data-view="check" aria-selected="${v === "check"}">Check</button></div>`;
}
function bindViewTabs(st, d) {
  st.querySelectorAll("[data-view]").forEach(b => b.addEventListener("click", () => { S.view[d.id] = b.dataset.view; renderStage(); }));
}

function renderDrive(st, d) {
  if ((S.view[d.id] || "erase") === "parts") return renderParts(st, d);
  if (S.view[d.id] === "check") return renderCheck(st, d);
  if (!d.kind && !d.protected) {
    st.innerHTML = `<div class="view">${head(d)}${viewTabs(d)}${mapBlock()}${chooser()}</div>`;
    realMap(d); bindViewTabs(st, d);
    bindHead(d); $("#how").hidden = false; $("#howbtn").setAttribute("aria-expanded", true);
    st.querySelectorAll("[data-kind]").forEach(b => b.addEventListener("click", async () => { await call("set_kind", d.id, b.dataset.kind); await refresh(); }));
    return;
  }
  if (d.protected) {
    const laptop = !S.info.boot && /windows/i.test(d.protected);
    st.innerHTML = `<div class="view">${head(d)}${viewTabs(d)}${mapBlock()}
      <div class="locked"><b>Nil will never wipe this drive here. ${esc(d.protected)}.</b>
      ${laptop ? `<p>To erase this laptop's own drive, start the laptop from a Nil boot pen drive instead. Windows isn't running then, so Nil can erase the whole drive, and use its firmware erase for a Verified wipe.</p>
        <button class="primary" id="tolaptop">Make a boot pen drive</button>` : ""}</div></div>`;
    realMap(d); bindViewTabs(st, d);
    bindHead(d);
    $("#tolaptop")?.addEventListener("click", () => document.querySelector('.tabs [data-tab="laptop"]').click());
    return;
  }
  const plan = d.plan, warn = plan.grade !== "VERIFIED";
  st.innerHTML = `<div class="view">${head(d)}${viewTabs(d)}${mapBlock()}
    <div class="grid2">
      <div><h2>What you'll get</h2>
        <div class="outlook ${warn ? "warn" : ""}"><div class="label">${warn ? "Best-effort wipe" : "Verified wipe"}</div><p>${esc(plan.why)}</p>
        ${plan.frozen ? '<p class="small">This computer has frozen the drive\'s security. Nil will put the computer to sleep for a few seconds to unfreeze it.</p>' : ""}</div></div>
      <div><h2>Method</h2><div class="methods">${plan.methods.map(m => `
        <label class="method"><input type="radio" name="method" value="${m.id}" ${m.recommended ? "checked" : ""}>
        <span><span class="t">${esc(m.title)}${m.recommended ? "<em>Recommended</em>" : ""}</span><br><span class="d">${esc(m.detail)}</span>
        <br><span class="std">${esc(m.standard)}</span></span></label>`).join("")}
      </div>
      <label class="fullcheck"><input type="checkbox" id="smart" ${plan.smart_default ? "checked" : ""}>
        <span><b>Smart erase: skip parts that are already blank</b><br><span class="d">${plan.smart_default
          ? "Nil first reads the whole drive (the fast part), then writes zeros only where data is, in one steady front-to-back pass, then reads those parts back. A drive that isn't full finishes much sooner, and every sector still gets checked."
          : "Hard drives read about as fast as they write, so looking first usually doesn't save time here."}</span></span></label>
      <label class="fullcheck"><input type="checkbox" id="autofmt" checked>
        <span><b>Afterwards, make it ready to use</b><br><span class="d">Creates a fresh partition and formats it as
          <select id="autofs"><option value="exFAT" ${d.removable || d.kind === "usb" || d.kind === "sd" ? "selected" : ""}>exFAT (works everywhere)</option>
          <option value="NTFS" ${d.removable || d.kind === "usb" || d.kind === "sd" ? "" : "selected"}>NTFS (Windows)</option>
          <option value="FAT32">FAT32 (oldest devices)</option></select>, so it isn't left as unusable "unallocated" space.</span></span></label>
      <label class="fullcheck"><input type="checkbox" id="fullverify" ${plan.verify_default === "full" ? "checked" : ""}>
        <span><b>Read back every sector afterwards</b><br><span class="d">${plan.verify_default === "full"
          ? "Needed for a Verified hard drive. Takes about half as long again as the erase."
          : "Off: Nil checks 1,500 spots across the drive, which takes under a minute. On: reads the whole drive back, which takes about half as long again as the erase. The grade is the same either way for this drive."}</span></span></label>
      </div>
    </div>
    ${confirmBlock(d, "Erase drive", `Everything on ${d.name} will be destroyed. This can't be undone.`)}
  </div>`;
  realMap(d); bindViewTabs(st, d);
  bindHead(d);
  bindConfirm(d, async typed => {
    const method = document.querySelector('input[name="method"]:checked').value;
    return call("start_wipe", d.id, method, typed, $("#fullverify").checked ? "full" : "quick", $("#smart").checked,
      $("#autofmt").checked ? $("#autofs").value : "");
  });
}

function confirmBlock(d, action, warning) {
  return `<div class="confirm"><div><label for="typed">To continue, type <b>${esc(d.confirm)}</b> (the end of this drive's serial number)</label>
      <input id="typed" autocomplete="off" spellcheck="false" maxlength="8" placeholder="${esc(d.confirm)}"></div>
      <button class="primary" id="go" disabled>${esc(action)}</button>
      <p class="warnline">${esc(warning)}</p></div>`;
}

function bindConfirm(d, start) {
  const typed = $("#typed"), go = $("#go");
  typed.addEventListener("input", () => (go.disabled = typed.value.trim().toUpperCase() !== d.confirm));
  typed.addEventListener("keydown", e => { if (e.key === "Enter" && !go.disabled) go.click(); });
  go.addEventListener("click", async () => {
    go.disabled = true;
    const r = await start(typed.value);
    if (r.error) { toast(r.error, true); go.disabled = false; if (/changed|unplugged/.test(r.error)) refresh(); return; }
    S.jobs[d.id] = r.job; S.snaps[r.job] = await call("job", r.job);
    renderList(); renderStage(); poll();
  });
}

/* ------------------------------------------------------------------ partitions */
const GB = n => (n / 1e9).toFixed(n < 10e9 ? 2 : 1);
async function renderParts(st, d) {
  st.innerHTML = `<div class="view">${head(d)}${viewTabs(d)}<div id="parts"><p class="small">Reading the partition table…</p></div></div>`;
  bindHead(d); bindViewTabs(st, d);
  const L = await call("disk_layout", d.id);
  if (!$("#parts")) return;
  if (L.error) { $("#parts").innerHTML = `<div class="locked">${esc(L.error)}</div>`; return; }
  S.layout = L; S.segSel = S.segSel != null && L.segments[S.segSel] ? S.segSel : L.segments.findIndex(x => x.kind === "free") >= 0 ? L.segments.findIndex(x => x.kind === "free") : 0;
  drawParts(d);
}

function segName(x) {
  if (x.kind === "free") return "Unallocated";
  return (x.letter ? x.letter + ": " : "") + (x.label || (x.type && x.type !== "Basic" ? x.type : "") || "Partition");
}

function drawParts(d) {
  const L = S.layout, box = $("#parts");
  const total = L.segments.reduce((a, x) => a + x.size, 0) || 1;
  const bar = L.segments.map((x, i) => `<button class="seg ${x.kind}" data-seg="${i}" aria-pressed="${i === S.segSel}"
      style="flex:${Math.max(x.size / total, 0.04)}"><b>${esc(segName(x))}</b><span>${x.kind === "free" ? "" : esc(x.fs || "No file system") + ", "}${size(x.size)}</span>
      ${x.kind === "part" && x.used != null && x.size ? `<i style="width:${Math.min(100, 100 * x.used / x.size)}%"></i>` : ""}</button>`).join("");
  box.innerHTML = `<p class="small">${L.style === "RAW" ? "This disk has no partition table yet (unallocated)." : `Partition table: ${esc(L.style)}, ${size(L.size)}. Click a part to change it.`}</p>
    <div class="segbar">${bar}</div><div id="segpanel"></div>`;
  box.querySelectorAll("[data-seg]").forEach(b => b.addEventListener("click", () => { S.segSel = +b.dataset.seg; drawParts(d); }));
  drawPanel(d, L.segments[S.segSel]);
}

const FS_OPTS = sel => ["exFAT", "NTFS", "FAT32"].map(f => `<option ${f === sel ? "selected" : ""}>${f}</option>`).join("");

/* ------------------------------------------------------------------ size picker
   Beginners shouldn't have to think in numbers. The picker is a little picture of the space being
   divided: drag the edge (or press a chip) and it says in words what you get, including roughly how
   many photos or films fit. An exact number box is there for people who want it. */
const nice = b => b >= 100e9 ? Math.round(b / 1e9) + " GB" : b >= 1e9 ? (Math.round(b / 1e8) / 10) + " GB" : Math.max(1, Math.round(b / 1e6)) + " MB";
function holds(b) {
  const photos = Math.floor(b / 4e6), films = Math.floor(b / 4e9);
  if (photos < 1) return "";
  const p = photos >= 1000 ? Math.round(photos / 100) * 100 : photos;
  return `room for about ${p.toLocaleString()} photos` + (films >= 1 ? ` or ${films.toLocaleString()} HD film${films > 1 ? "s" : ""}` : "");
}

function sizePicker(el, o) {
  // o: { span, min, max, value, mode: "create" | "shrink" | "extend", name, lockLabel, onChange }
  let v = Math.min(Math.max(o.value, o.min), o.max);
  const pct = b => (100 * b / o.span).toFixed(3) + "%";
  const range = o.max - o.min;
  const step = range < 2e9 ? 50e6 : range < 20e9 ? 500e6 : 1e9;
  const chips = [["A quarter", .25], ["Half", .5], ["Three quarters", .75], ["All of it", 1]];
  el.innerHTML = `<div class="dial ${o.mode}">
    <div class="dial-track">
      ${o.min > 0 && o.lockLabel ? `<div class="dial-lock" style="width:${pct(o.min)}"><span>${esc(o.lockLabel)}</span></div>` : ""}
      <div class="dial-fill"><span></span></div>
      <div class="dial-rest"><span></span></div>
      ${o.max < o.span ? `<div class="dial-cap" style="left:${pct(o.max)}"></div>` : ""}
      <div class="dial-handle" role="slider" tabindex="0" aria-label="${esc(o.name)} size"
           aria-valuemin="${o.min}" aria-valuemax="${o.max}"><span class="dial-tag"></span></div>
    </div>
    <p class="dial-say"></p>
    <div class="dial-snaps">${chips.map(([t, f]) => `<button type="button" class="chip" data-f="${f}">${t}</button>`).join("")}</div>
    <details class="dial-exact"><summary>Type an exact size</summary>
      <label><input type="number" step="0.1" min="${(o.min / 1e9).toFixed(2)}" max="${(o.max / 1e9).toFixed(2)}"> GB</label></details></div>`;
  const tr = el.querySelector(".dial-track"), h = el.querySelector(".dial-handle"), num = el.querySelector("input");
  const fill = el.querySelector(".dial-fill"), rest = el.querySelector(".dial-rest");
  const put = (nv, fromBox) => {
    v = Math.min(Math.max(nv, o.min), o.max);
    h.style.left = fill.style.width = pct(v); rest.style.left = pct(v);
    h.setAttribute("aria-valuenow", Math.round(v)); h.setAttribute("aria-valuetext", nice(v));
    h.querySelector(".dial-tag").textContent = nice(v);
    const other = o.span - v;
    let say;
    if (o.mode === "create") {
      fill.querySelector("span").textContent = o.name;
      rest.querySelector("span").textContent = other > 16e6 ? "stays free" : "";
      say = `<b>${esc(o.name)}</b> gets <b>${nice(v)}</b>` + (other > 16e6 ? `, and <b>${nice(other)}</b> stays unallocated for later.` : ", all of the free space.");
    } else if (o.mode === "shrink") {
      fill.querySelector("span").textContent = o.name;
      rest.querySelector("span").textContent = other > 16e6 ? "becomes free" : "";
      say = other < 16e6 ? "Drag the edge left to make it smaller." :
        `<b>${esc(o.name)}</b> goes down to <b>${nice(v)}</b> and <b>${nice(other)}</b> becomes free space you can use for a new partition.`;
    } else {
      fill.querySelector("span").textContent = o.name;
      rest.querySelector("span").textContent = "";
      const grow = v - o.min;
      say = grow < 16e6 ? "Drag the edge right to make it bigger." : `<b>${esc(o.name)}</b> grows by <b>${nice(grow)}</b> to <b>${nice(v)}</b>.`;
    }
    const room = holds(o.mode === "shrink" ? other : o.mode === "extend" ? v - o.min : v);
    el.querySelector(".dial-say").innerHTML = say + (room && (o.mode === "create" || v - o.min > 16e6 || o.span - v > 16e6) ? `<span class="dial-room">${o.mode === "shrink" ? "The freed space has " : "That's "}${room}.</span>` : "");
    el.querySelectorAll(".chip").forEach(c => c.setAttribute("aria-pressed", Math.abs(o.min + range * +c.dataset.f - v) < step / 2));
    if (!fromBox) num.value = (v / 1e9).toFixed(v < 10e9 ? 2 : 1);
    o.onChange && o.onChange(v);
  };
  const snap = raw => {
    for (const f of [0, .25, .5, .75, 1]) { const t = o.min + range * f; if (Math.abs(raw - t) < o.span * 0.015) return t; }
    return Math.round(raw / step) * step;
  };
  const at = e => { const r = tr.getBoundingClientRect(); return snap(o.span * Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1)); };
  tr.addEventListener("pointerdown", e => {
    e.preventDefault(); tr.setPointerCapture(e.pointerId); el.classList.add("dragging"); h.focus(); put(at(e));
    const mv = ev => put(at(ev));
    const up = () => { el.classList.remove("dragging"); tr.removeEventListener("pointermove", mv); tr.removeEventListener("pointerup", up); tr.removeEventListener("pointercancel", up); };
    tr.addEventListener("pointermove", mv); tr.addEventListener("pointerup", up); tr.addEventListener("pointercancel", up);
  });
  h.addEventListener("keydown", e => {
    const k = { ArrowRight: step, ArrowUp: step, ArrowLeft: -step, ArrowDown: -step, PageUp: range / 10, PageDown: -range / 10 }[e.key];
    if (k) { e.preventDefault(); put(v + (e.shiftKey ? k * 10 : k)); }
    if (e.key === "Home") { e.preventDefault(); put(o.min); }
    if (e.key === "End") { e.preventDefault(); put(o.max); }
  });
  el.querySelectorAll(".chip").forEach(c => c.onclick = () => put(o.min + range * +c.dataset.f));
  num.addEventListener("input", () => { const n = parseFloat(num.value); if (!isNaN(n)) put(n * 1e9, true); });
  put(v);
  return { get value() { return v; } };
}

function drawPanel(d, x) {
  const p = $("#segpanel"); if (!p || !x) return;
  const defFs = d.removable || d.kind === "usb" || d.kind === "sd" ? "exFAT" : "NTFS";
  if (x.kind === "free") {
    p.innerHTML = `<h2>Unallocated space, ${size(x.size)}</h2>
      <p class="small">Make a new partition here so Windows can use this space. Drag to choose how big.</p>
      <div class="fmtrow"><label>Name <input id="pc-label" maxlength="32" value="${d.removable ? "USB" : "DATA"}"></label>
      <label>File system <select id="pc-fs">${FS_OPTS(defFs)}</select></label></div>
      <div id="pc-dial"></div><p class="small" id="pc-fat"></p>
      <button class="primary" id="pc-go">Create partition</button>`;
    let pick;
    const mk = () => {
      const fat = $("#pc-fs").value === "FAT32" && S.info.os === "Windows" && x.size > 32e9;
      $("#pc-fat").textContent = fat ? "FAT32 partitions can't be bigger than 32 GB on Windows. Pick exFAT to use more." : "";
      const keep = pick ? pick.value : x.size;
      pick = sizePicker($("#pc-dial"), { span: x.size, min: Math.min(16e6, x.size), max: fat ? 32e9 : x.size, value: keep,
        mode: "create", name: $("#pc-label").value || "New partition", lockLabel: "" });
    };
    mk();
    $("#pc-fs").onchange = mk;
    $("#pc-label").oninput = mk;
    $("#pc-go").onclick = () => {
      const bytes = Math.round(pick.value), full = bytes >= x.size - 1e6;
      return doAction(d, "create", { offset: x.offset, size: full ? null : bytes, fs: $("#pc-fs").value, label: $("#pc-label").value });
    };
    return;
  }
  const can = x.can || {}, why = k => can[k] === true ? "" : ` disabled title="${esc(can[k] || "")}"`;
  p.innerHTML = `<h2>${esc(segName(x))}</h2>
    <p class="small">${esc(x.fs || "No file system")}, ${size(x.size)}${x.used != null ? `, ${size(x.used) || "0 B"} used` : ""}${x.type && x.type !== "Basic" ? `, ${esc(x.type)} partition` : ""}</p>
    <div class="actrow">
      <button class="ghost" data-act="format"${why("format")}>Format</button>
      <button class="ghost" data-act="shrink"${why("shrink")}>Shrink</button>
      <button class="ghost" data-act="extend"${why("extend")}>Extend</button>
      <button class="ghost" data-act="label"${why("label")}>Rename</button>
      <button class="ghost" data-act="letter"${why("letter")}>Drive letter</button>
      <button class="ghost danger-text" data-act="delete"${why("delete")}>Delete</button></div>
    ${can.delete !== true && can.delete === "Windows needs this partition" ? `<p class="small">Windows needs this partition, so it can't be deleted or formatted here. You can still shrink, extend or rename it where possible.</p>` : ""}
    <div id="actform"></div>`;
  p.querySelectorAll("[data-act]").forEach(b => b.addEventListener("click", () => actionForm(d, x, b.dataset.act)));
}

function actionForm(d, x, act) {
  const f = $("#actform"), defFs = x.fs && ["exFAT", "NTFS", "FAT32"].includes(x.fs) ? x.fs : "exFAT";
  const confirmRow = verb => `<label>Type <b>${esc(x.confirm)}</b> to ${verb} <input id="pa-typed" maxlength="8" autocomplete="off"></label>`;
  if (act === "format") f.innerHTML = `<p class="small">Formatting erases the files on this partition (it doesn't overwrite them; use Erase for that).</p>
    <div class="fmtrow"><label>File system <select id="pa-fs">${FS_OPTS(defFs)}</select></label>
    <label>Name <input id="pa-label" maxlength="32" value="${esc(x.label || "")}"></label>${confirmRow("format")}<button class="primary" id="pa-go">Format</button></div>`;
  if (act === "delete") f.innerHTML = `<p class="small">Deleting removes the partition and everything on it. Its space becomes unallocated.</p>
    <div class="fmtrow">${confirmRow("delete")}<button class="primary danger" id="pa-go">Delete partition</button></div>`;
  let pick = null;
  const nm = x.label || (x.letter ? x.letter + ":" : "This partition");
  if (act === "shrink") {
    f.innerHTML = `<p class="small">Drag the edge left. The dark part is where your files are, so it can't go smaller than that.</p>
      <div id="pa-dial"></div><button class="primary" id="pa-go">Shrink</button>`;
    pick = sizePicker($("#pa-dial"), { span: x.size, min: x.min_size, max: x.size, value: Math.max(x.min_size, (x.min_size + x.size) / 2),
      mode: "shrink", name: nm, lockLabel: "your files" });
  }
  if (act === "extend") {
    f.innerHTML = `<p class="small">Drag the edge right to take in the unallocated space after it.</p>
      <div id="pa-dial"></div><button class="primary" id="pa-go">Extend</button>`;
    pick = sizePicker($("#pa-dial"), { span: x.max_size, min: x.size, max: x.max_size, value: x.max_size,
      mode: "extend", name: nm, lockLabel: "now " + nice(x.size) });
  }
  if (act === "label") f.innerHTML = `<div class="fmtrow"><label>Name <input id="pa-label" maxlength="32" value="${esc(x.label || "")}"></label><button class="primary" id="pa-go">Rename</button></div>`;
  if (act === "letter") f.innerHTML = `<div class="fmtrow"><label>Drive letter <select id="pa-letter"><option value="">No letter (hidden in File Explorer)</option>
    ${"DEFGHIJKLMNOPQRSTUVWXYZ".split("").map(l => `<option ${l === x.letter ? "selected" : ""}>${l}</option>`).join("")}</select></label><button class="primary" id="pa-go">Change letter</button></div>`;
  $("#pa-go").onclick = () => {
    const a = { number: x.number };
    if ($("#pa-fs")) a.fs = $("#pa-fs").value;
    if ($("#pa-label")) a.label = $("#pa-label").value;
    if (pick) {
      const want = Math.round(pick.value);
      a.size = act === "extend" ? Math.min(want, x.max_size) : Math.max(want, x.min_size);
    }
    if ($("#pa-letter")) a.letter = $("#pa-letter").value;
    return doAction(d, act, a, $("#pa-typed") ? $("#pa-typed").value : "");
  };
}

async function doAction(d, act, args, typed = "") {
  const btns = [...document.querySelectorAll("#parts button")];
  btns.forEach(b => (b.disabled = true));
  const go = $("#pa-go") || $("#pc-go"); if (go) go.textContent = "Working…";
  const r = await call("disk_action", d.id, act, args, typed);
  if (r.error) { toast(r.error, true); btns.forEach(b => (b.disabled = false)); if (go) go.textContent = "Try again"; return; }
  toast(r.message); delete S.peeks[d.id];
  S.layout = r.layout; if (!S.layout.segments[S.segSel]) S.segSel = 0;
  const fresh = await call("drives"); if (fresh.drives) { S.drives = fresh.drives; renderList(); }
  const nd = S.drives.find(x => x.id === d.id) || d;
  const st = $("#stage"); st.querySelector(".head").outerHTML = head(nd); bindHead(nd);
  drawParts(nd);
}

const GRADE = {
  VERIFIED: ["Verified wipe", "Nothing on this drive can be recovered. It's safe to sell or give away.", ""],
  BEST_EFFORT: ["Best-effort wipe", "Everything software can reach is gone, and Nil checked it.", "warn"],
  CONFIRMED: ["Reset confirmed by you", "You completed every step. Nil couldn't check the phone itself after the reset.", "info"],
  READY: ["Boot pen drive ready", "", ""],
  FAILED: ["Not clean", "", "bad"],
};

function renderJob(st, d, j) {
  const running = j.state === "running";
  if (j.state === "done" && j.grade !== "FAILED") d = { ...d, volumes: [] };   // the old files are gone
  const pct = Math.floor(j.total ? (100 * j.done) / j.total : 0);
  const [glabel, line, cls] = GRADE[j.grade || "FAILED"];
  const canFormat = j.state === "done" && j.grade !== "FAILED" && !j.formatted;
  st.innerHTML = `<div class="view">${head(d)}${mapBlock()}
    ${running ? `<div class="status" aria-live="polite"><div class="pct" id="pct">${pct}%</div>
        <div><div class="phase" id="phase">${esc(j.phase_label)}</div><div class="numbers" id="nums"></div></div></div>
        <p class="small" id="speedtip"></p>
        <div class="actions" id="stopwrap">${stopOrNote(j)}</div>`
    : `<div class="result ${cls}"><div class="big">${glabel}</div>
        <p>${esc(j.error || line)}</p>${j.verify_summary ? `<p><b>Check:</b> ${esc(j.verify_summary)}</p>` : ""}
        ${j.standard && j.grade !== "FAILED" ? `<p><b>Standard:</b> ${esc(j.standard)}</p>` : ""}
        ${(j.notes || []).length ? `<ul>${j.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
        ${j.formatted ? `<p><b>Afterwards:</b> ${esc(j.formatted)}</p>` : ""}</div>
        ${canFormat ? formatBlock(d) : ""}
        ${j.grade !== "FAILED" ? certMetaFields() : ""}
        <div class="actions">${j.grade !== "FAILED" ? '<button class="primary" id="cert">Save certificate</button>' : ""}
        <button class="ghost" id="again">${j.grade === "FAILED" ? "Try again" : "Back to this drive"}</button></div>`}
  </div>`;
  S.map = new DriveMap($("#map"), { seed: d.id, spare: hasSpare(d), cells: S.peeks[d.id] || null });
  S.map.fromJob(j); updateNumbers(j);
  if (!running) { delete S.peeks[d.id]; Object.assign(S.map.shown, S.map.target); }   // final state, no replay; look again next time
  $("#kindsel")?.closest(".change")?.remove();
  bindHead(d);
  if (running) bindStop(j);
  else {
    $("#cert")?.addEventListener("click", () => call("certificate", j.id, readCertMeta()).then(r => toast(r.error || "Certificate saved to " + r.path, !!r.error)));
    $("#again").addEventListener("click", () => { delete S.jobs[d.id]; refresh(); });
    $("#fmt")?.addEventListener("click", async e => {
      e.target.disabled = true; e.target.textContent = "Formatting…";
      const r = await call("format_drive", j.id, $("#fs").value, $("#fslabel").value);
      if (r.error) { toast(r.error, true); e.target.disabled = false; e.target.textContent = "Format"; return; }
      S.snaps[j.id] = await call("job", j.id); toast(r.message); renderStage();
    });
  }
}

function formatBlock(d) {
  const removable = d.removable || d.kind === "usb" || d.kind === "sd";
  return `<div class="fmt"><h2>Make it ready for the next owner</h2>
    <p>The drive is blank now, so a computer would ask to format it. Format it here so it just works.</p>
    <div class="fmtrow"><label>File system <select id="fs">
      <option value="exFAT" ${removable ? "selected" : ""}>exFAT: works on Windows, Mac, phones, TVs, cameras</option>
      <option value="FAT32">FAT32: oldest devices, files up to 4 GB</option>
      <option value="NTFS" ${removable ? "" : "selected"}>NTFS: Windows only</option></select></label>
      <label>Name <input id="fslabel" maxlength="11" value="${removable ? "USB" : "DATA"}"></label>
      <button class="ghost" id="fmt">Format</button></div></div>`;
}

function stopOrNote(j) {
  return j.cancellable ? '<button class="quiet" id="stop">Stop</button>'
    : '<p class="small nounplug">The drive is working on its own now and can\'t be interrupted. Don\'t unplug it or turn the computer off.</p>';
}
function bindStop(j) {
  $("#stop")?.addEventListener("click", async () => {
    if (!confirm("Stop now? The drive will be left partly wiped.")) return;
    const r = await call("cancel", j.id); if (r.error) toast(r.error, true);
  });
}

function updateNumbers(j) {
  const n = $("#nums"); if (!n) return;
  const parts = [];
  if (j.phase !== "sanitize" && j.total > 100) parts.push(`${size(j.done)} of ${size(j.total)}`);
  if (j.speed && j.phase !== "sanitize") parts.push(`${size(j.speed)}/s`);
  const left = j.eta_total ?? j.eta;
  if (left && j.phase !== "sanitize") parts.push(eta(left).replace("left", "left in total"));
  n.textContent = parts.join(", ");
  const tip = $("#speedtip");
  const slow = j.phase && j.phase.startsWith("write") && j.speed && j.speed < 25e6 && j.device && j.device.removable && j.done > 64e6;
  const crawling = j.phase && j.phase.startsWith("write") && j.speed && j.speed < 3e6 && j.done > 256e6;
  if (tip) tip.textContent = crawling
    ? `This drive is only accepting ${size(j.speed)}/s. That usually means it's worn out, overheating, or a fake that reports more space than it really has. Nil keeps going, but if it stays this slow, the drive isn't worth reusing.`
    : slow ? `This drive accepts data at ${size(j.speed)}/s, which is its own speed limit. If it's a USB 3 drive, a USB 3 port (often blue, or marked SS) can be several times faster.` : "";
}

/* ------------------------------------------------------------------ stage: laptop (boot pen drive) */
const BOOT_KEYS = [["Dell", "F12"], ["HP", "F9 (or Esc, then F9)"], ["Lenovo", "F12, or the small Novo button"], ["ASUS", "Esc or F8"],
  ["Acer", "F12 (turn it on in BIOS with F2)"], ["MSI", "F11"], ["Samsung", "F10 or Esc"], ["Toshiba / Dynabook", "F12"], ["Microsoft Surface", "Hold Volume Down while pressing Power"]];

function laptopRail() {
  const sticks = S.drives.filter(d => d.boot_ok);
  return `<div class="list-empty"><strong>Pen drives you can use</strong>${sticks.length ? "" : "Plug in a pen drive of 2 GB or more, then press Refresh."}</div>
    ${sticks.map(x => `<button class="item" data-id="${esc(x.id)}" aria-current="${x.id === S.sel}">${ICON[x.kind] || ICON.usb}
      <span><span class="name">${esc(x.name)}</span><br><span class="meta">${esc(size(x.display_size || x.size))}</span></span><span></span></button>`).join("")}`;
}

function imageBlock(img) {
  const jid = S.jobs["boot-image"], j = jid && S.snaps[jid];
  if (j && j.state === "running") {
    const pct = Math.floor(j.total ? 100 * j.done / j.total : 0);
    return `<div class="imgcard"><b id="imgphase">${esc(j.phase_label)}</b> <span id="imgpct">${pct}%</span>
      <div class="bar"><i id="imgbar" style="width:${pct}%"></i></div>
      <p class="small">Nil gets its boot image (about 1.1 GB) by itself, once, and checks it. You can keep using Nil meanwhile.</p></div>`;
  }
  const err = j && j.state !== "done" && j.error ? `<p class="errline">${esc(j.error)}</p>` : "";
  if (img.available) return `<div class="imgcard ok"><b>Nil Boot is ready on this PC</b>
      <span>${size(img.size)}${img.checked ? ", checked" : ""}. Nil keeps it up to date by itself.</span>${err}</div>`;
  const why = img.unpublished ? "Nil Boot hasn't been published yet. As soon as it is, Nil downloads it here by itself."
    : "Nil couldn't reach its release page to download Nil Boot. Check the internet connection; Nil tries again by itself.";
  return `<div class="imgcard"><b>Getting Nil Boot</b><p class="small">${why}</p>${err}
      <div class="actions"><button class="ghost" id="img-dl">Try again now</button>
      <button class="quiet" id="img-choose">I already have nil-boot.iso</button></div></div>`;
}

async function startImageJob(name) {
  const r = await call(name);
  if (r.error) return toast(r.error, true);
  if (!r.job && r.available !== undefined) { S.info.image = r; renderStage(); return; }
  if (r.job) { S.jobs["boot-image"] = r.job; S.snaps[r.job] = await call("job", r.job); renderStage(); poll(); }
}

async function refreshImage() {
  const img = await call("boot_image");
  if (!img.error) {
    S.info.image = img;
    if (img.job) { S.jobs["boot-image"] = img.job; S.snaps[img.job] = await call("job", img.job); poll(); }
  }
}

function renderLaptop(st) {
  if (!S._imgAsked) { S._imgAsked = true; refreshImage().then(() => S.tab === "laptop" && renderStage()); }
  const img = S.info.image || {};
  const d = S.drives.find(x => x.id === S.sel && x.boot_ok);
  const jid = d && S.jobs[d.id], j = jid && S.snaps[jid];
  let action;
  if (!img.available) action = "";
  else if (!d) action = `<div class="locked">Plug in a pen drive of 2 GB or more and pick it on the left. Everything on it will be replaced.</div>`;
  else if (j && j.state === "running") action = `<div class="map"><canvas id="map"></canvas></div><div class="status"><div class="pct" id="pct">0%</div>
      <div><div class="phase" id="phase">${esc(j.phase_label)}</div><div class="numbers" id="nums"></div></div></div><div class="actions">${stopOrNote(j)}</div>`;
  else if (j && j.state === "done") action = `<div class="result"><div class="big">Your Nil boot pen drive is ready</div><p>${esc(j.verify_summary)}</p></div>${bootSteps()}
      <div class="actions"><button class="ghost" id="again">Make another</button></div>`;
  else action = `${j ? `<div class="result bad"><div class="big">Didn't work</div><p>${esc(j.error || "")}</p></div>` : ""}
      <div class="head"><h1>${esc(d.name)}</h1><div class="sub">${esc(size(d.display_size || d.size))}${d.serial ? ", serial " + esc(d.serial) : ""}</div>
      <div class="onit"><h2>On this pen drive now</h2>${volumesLine(d)}</div></div>
      ${confirmBlock(d, "Make boot pen drive", `Everything on ${d.name} will be replaced by Nil Boot (${size(img.size)}).`)}`;
  st.innerHTML = `<div class="view"><div class="intro"><h1>Erase a whole laptop with a pen drive</h1>
    <p>A laptop can't erase the drive it's running from. So Nil puts itself on a pen drive: start the laptop from it, and Nil runs on its own without Windows, erases the laptop's drive with the drive's own firmware erase, and gives you a certificate.</p>
    <ul class="ticks"><li>Works on almost any PC laptop or desktop, new or old, with Secure Boot on or off</li>
    <li>Doesn't need the Windows password or the BitLocker key</li><li>Keeps certificates on the pen drive, so you can import them here afterwards</li></ul></div>
    ${imageBlock(img)}
    ${action}
    <div class="importrow"><button class="ghost" id="import">Import certificates from a Nil pen drive</button></div></div>`;
  if (j && j.state === "running") { S.map = new DriveMap($("#map"), { seed: d.id, rows: 6, cells: S.peeks[d.id] }); S.map.fromJob(j); updateNumbers(j); bindStop(j); }
  if (d && (!j || j.state === "failed" || j.state === "cancelled") && img.available) bindConfirm(d, typed => call("make_boot_drive", d.id, typed));
  $("#again")?.addEventListener("click", () => { delete S.jobs[d.id]; refresh(); });
  $("#img-dl")?.addEventListener("click", () => startImageJob("boot_image_download"));
  $("#img-choose")?.addEventListener("click", () => startImageJob("boot_image_choose"));
  $("#import").addEventListener("click", async () => {
    const r = await call("import_certificates");
    toast(r.error || (r.imported ? `Imported ${r.imported} certificate${r.imported === 1 ? "" : "s"} into ${r.folder}` : "No new certificates found on a NILCERTS pen drive"), !!r.error);
  });
}

function bootSteps() {
  return `<h2 class="stepsh">Now erase the laptop</h2><ol class="steps plain">
    <li class="step"><span class="n"></span><div><div class="t">Turn the laptop off and plug in the pen drive</div><div class="d">Plug it straight into the laptop, not into a hub. Connect the charger.</div></div></li>
    <li class="step"><span class="n"></span><div><div class="t">Turn it on and open the boot menu</div><div class="d">Press the key repeatedly as soon as you turn it on:</div>
      <table class="keys">${BOOT_KEYS.map(([b, k]) => `<tr><td>${b}</td><td>${k}</td></tr>`).join("")}</table>
      <div class="d">From Windows you can also hold Shift while clicking Restart, then choose “Use a device”.</div></div></li>
    <li class="step"><span class="n"></span><div><div class="t">Pick the pen drive</div><div class="d">It may be called “USB”, “UEFI: …” or the pen drive's brand. Nil starts in about a minute.</div></div></li>
    <li class="step"><span class="n"></span><div><div class="t">Erase, then bring the pen drive back</div><div class="d">Nil shows the laptop's drives. Erase them, save the certificates, and shut down. Plug the pen drive into this PC and press Import.</div></div></li></ol>`;
}

/* ------------------------------------------------------------------ phones */
// Nil sets up its own helper tools. The user only ever sees what's happening, never a to-do.
function toolNote(t) {
  if (!t || t.ready) return "";
  if (t.error) return `<p class="toolnote">${esc(t.what)}: ${esc(t.error)}</p>`;
  return `<p class="toolnote busy"><span class="spin"></span>Nil is getting ${esc(t.what.toLowerCase())} ready. This happens once and takes a minute.</p>`;
}
function appleNote(a) {
  if (!a || a.ready) return "";
  if (a.error) return `<p class="toolnote">${esc(a.error)}</p>`;
  return `<p class="toolnote busy"><span class="spin"></span>Nil is installing Apple's iPhone connection service (Apple Devices). Keep the iPhone plugged in.</p>`;
}

function renderPhone(st, p) {
  if (!p) {
    st.innerHTML = `<div class="view"><div class="empty"><h1>Connect the phone you're selling</h1>
      <p>Nil checks whether the phone is really safe to reset, fixes it if it isn't, and walks you through the rest.</p>
      <h2>Android</h2>${brandGuide()}
      ${toolNote(S.tools.android)}
      <h2>iPhone</h2><ol><li>Plug in the cable, unlock the phone and tap <b>Trust</b>.</li></ol>
      ${toolNote(S.tools.iphone)}${appleNote(S.tools.apple)}</div></div>`;
    bindBrandGuide(st);
    return;
  }
  if (p.needs) { st.innerHTML = `<div class="view"><div class="head"><h1>${esc(p.name)}</h1></div><div class="locked">${esc(p.needs)}</div></div>`; return; }

  const plan = p.plan, prog = (S.phoneDone[p.id] ||= { done: [], fill: null, record: null, checked: false });
  if (prog.record && S.snaps[prog.record]) return renderPhoneResult(st, p, S.snaps[prog.record]);
  const g = { VERIFIED: ["Verified wipe", ""], BEST_EFFORT: ["Best-effort wipe", "warn"], CONFIRMED: ["Safe reset, confirmed by you", "info"] }[plan.grade];
  const enc = p.platform === "ios" ? "Hardware" : (p.encrypted ? p.encryption_type : "Not encrypted");
  const locks = p.locks || [];
  const fillSnap = prog.fill && S.snaps[prog.fill];

  st.innerHTML = `<div class="view"><div class="head"><h1>${esc(p.name)}</h1>
    <div class="sub">${esc([p.model && p.model !== p.name ? "Model " + p.model : "", p.os, "connected by USB"].filter(Boolean).join(", "))}</div></div>
    <div class="facts">
      <div class="fact"><div class="k">Encryption</div><div class="v ${p.encrypted ? "yes" : "no"}">${esc(enc)}</div></div>
      ${p.platform === "android" ? `<div class="fact"><div class="k">Accounts that lock the phone</div><div class="v ${locks.length ? "no" : "yes"}">${locks.length || "None"}</div></div>` : ""}
      ${p.storage ? `<div class="fact"><div class="k">Storage chip</div><div class="v">${esc(p.storage)}</div></div>` : ""}
      ${p.free_bytes ? `<div class="fact"><div class="k">Free space</div><div class="v">${size(p.free_bytes)}</div></div>` : ""}
    </div>
    <div class="outlook ${g[1]}" style="margin-top:24px"><div class="label">${g[0]}</div><p>${esc(plan.why)}</p></div>
    <ol class="steps">${plan.steps.map((s, i) => {
      const done = prog.done.includes(s.id), ready = i === 0 || prog.done.includes(plan.steps[i - 1].id);
      let row;
      if (s.id === "fill") {
        const running = fillSnap && fillSnap.state === "running";
        row = done ? "" : `<div class="minimap"><canvas id="mini"></canvas></div><div class="row">
          ${running ? `<b id="fillpct">${Math.floor(100 * fillSnap.done / (fillSnap.total || 1))}%</b><span class="d" id="fillphase">${esc(fillSnap.phase_label)}</span><button class="quiet" id="fillstop">Stop</button>`
          : `${fillSnap && fillSnap.error ? `<span class="d errline">${esc(fillSnap.error)}</span>` : ""}<button class="primary" id="fill" ${ready ? "" : "disabled"}>Overwrite free space</button>`}</div>`;
      } else if (s.id === "check") {
        row = done ? "" : `<div class="row"><button class="primary" id="checkios" ${ready ? "" : "disabled"}>Check the iPhone</button>
          <button class="quiet" data-done="check" ${ready ? "" : "disabled"}>Skip the check</button></div>`;
      } else {
        row = done ? "" : `<div class="row"><button class="ghost" data-done="${s.id}" ${ready ? "" : "disabled"}>I've done this</button>
          ${s.id === "reset" && p.platform === "android" && !p.demo ? '<button class="quiet" id="recovery">Restart into recovery mode instead</button>' : ""}</div>`;
      }
      return `<li class="step ${done ? "done" : ""} ${ready || done ? "" : "locked-step"}"><span class="n"></span>
        <div><div class="t">${esc(s.title)}</div><div class="d">${esc(s.detail)}</div>${row}</div></li>`;
    }).join("")}</ol>
    ${prog.done.length === plan.steps.length ? '<div class="actions"><button class="primary" id="finish">Finish and get certificate</button></div>' : ""}
  </div>`;

  const mini = $("#mini");
  if (mini) { S.map = new DriveMap(mini, { seed: p.id, rows: 5, used: 0.55, fake: true }); if (fillSnap) S.map.fromJob(fillSnap); }
  st.querySelectorAll("[data-done]").forEach(b => b.addEventListener("click", () => { prog.done.push(b.dataset.done); renderPhone(st, p); }));
  $("#fill")?.addEventListener("click", async () => {
    const r = await call("start_fill", p.id); if (r.error) return toast(r.error, true);
    prog.fill = r.job; S.jobs[p.id] = r.job; S.snaps[r.job] = await call("job", r.job); renderPhone(st, p); poll();
  });
  $("#fillstop")?.addEventListener("click", () => call("cancel", prog.fill));
  $("#checkios")?.addEventListener("click", async () => {
    const r = await call("check_iphone", p.id);
    if (r.error) return toast(r.error, true);
    if (!r.erased) return toast("The iPhone doesn't look erased yet. Finish the erase, connect it, tap Trust if asked, and press Refresh.", true);
    prog.checked = true; prog.done.push("check"); toast("Checked: the iPhone is back at the Hello screen"); renderPhone(st, p);
  });
  $("#recovery")?.addEventListener("click", () => call("reboot_recovery", p.id).then(r =>
    toast(r.error || "Phone is restarting. Use the volume keys to pick “Wipe data/factory reset”.", !!r.error)));
  $("#finish")?.addEventListener("click", async () => {
    const r = await call("finish_phone", p.id, prog.fill, prog.checked); if (r.error) return toast(r.error, true);
    prog.record = r.job; S.snaps[r.job] = await call("job", r.job); renderPhone(st, p);
  });
}

function renderPhoneResult(st, p, j) {
  const [glabel, , cls] = GRADE[j.grade] || GRADE.FAILED;
  const line = j.grade === "VERIFIED" ? "Nothing on this phone can be recovered. It's ready for its new owner."
    : j.grade === "CONFIRMED" ? "The phone was encrypted and you confirmed the reset, so its old data is unreadable."
    : j.grade === "FAILED" ? "Free space wasn't overwritten, so this old phone isn't clean yet."
    : "Everything software can reach is gone. If the phone held very sensitive data, consider keeping it.";
  st.innerHTML = `<div class="view"><div class="head"><h1>${esc(p.name)}</h1><div class="sub">${esc(p.os || "")}</div></div>
    <div class="result ${cls}"><div class="big">${glabel}</div><p>${line}</p><p><b>Check:</b> ${esc(j.verify_summary)}</p></div>
    ${j.grade !== "FAILED" ? certMetaFields() : ""}
    <div class="actions">${j.grade !== "FAILED" ? '<button class="primary" id="cert">Save certificate</button>' : ""}</div></div>`;
  $("#cert")?.addEventListener("click", () => call("certificate", j.id, readCertMeta()).then(r => toast(r.error || "Certificate saved to " + r.path, !!r.error)));
}

/* ------------------------------------------------------------------ polling */
let polling = false;
async function poll() {
  if (polling) return; polling = true;
  try {
  while (true) {
    const live = Object.values(S.jobs).filter(id => S.snaps[id]?.state === "running");
    if (!live.length) break;
    let listDirty = false;
    for (const id of live) {
     try {
      const before = S.snaps[id], j = await call("job", id);
      if (j.error) continue;
      S.snaps[id] = j; listDirty = true;
      const devId = Object.keys(S.jobs).find(k => S.jobs[k] === id);
      if (devId === "boot-image") {
        if (j.state !== before.state) {
          await refreshImage();
          if (S.tab === "laptop") renderStage();
          toast(j.state === "done" ? "Nil Boot is ready" : (j.error || "Didn't finish"), j.state !== "done");
        } else if ($("#imgpct")) {
          const pct = Math.floor(j.total ? 100 * j.done / j.total : 0);
          $("#imgpct").textContent = pct + "%"; $("#imgbar").style.width = pct + "%"; $("#imgphase").textContent = j.phase_label;
        }
        continue;
      }
      if (j.state !== before.state) {
        if (devId === S.sel || (S.tab === "laptop" && j.method === "make_boot")) { if (devId !== S.sel && devId) S.sel = devId; renderStage(); }
        toast(j.grade === "FAILED" ? "Didn't finish: " + (j.error || "") : "Done. " + (GRADE[j.grade] || GRADE.FAILED)[0], j.grade === "FAILED");
        continue;
      }
      if (devId !== S.sel) continue;
      if (before.cancellable !== j.cancellable && $("#stopwrap")) { $("#stopwrap").innerHTML = stopOrNote(j); bindStop(j); }
      if (S.map) S.map.fromJob(j);
      const pct = Math.floor(j.total ? (100 * j.done) / j.total : 0);
      if ($("#pct")) $("#pct").textContent = pct + "%";
      if ($("#phase")) $("#phase").textContent = j.phase_label;
      if ($("#fillpct")) $("#fillpct").textContent = pct + "%";
      if ($("#fillphase")) $("#fillphase").textContent = j.phase_label;
      updateNumbers(j);
     } catch (e) { reportError("poll: " + (e && e.stack || e)); }   // one bad update must not freeze the progress
    }
    if (listDirty && S.tab !== "laptop") renderList();
    await new Promise(r => setTimeout(r, 300));
  }
  } finally { polling = false; }
  renderList();
  for (const prog of Object.values(S.phoneDone)) {
    const f = prog.fill && S.snaps[prog.fill];
    if (f && f.state === "done" && !prog.done.includes("fill")) prog.done.push("fill");
  }
  if (S.tab === "phones") renderStage();
}

/* ------------------------------------------------------------------ start */
let started = false;
function start() { if (!started) { started = true; load(); } }
window.addEventListener("pywebviewready", start);
window.addEventListener("DOMContentLoaded", () => {
  if (APP) bridgeReady().then(start);                       // desktop app: only once the engine bridge is ready
  else if (location.protocol.startsWith("http")) start();   // browser demo / boot drive
  else setTimeout(() => window.pywebview && start(), 400);
});
