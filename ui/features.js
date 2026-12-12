/* Nil: the screens added in 0.5. Files (free space + shredding), drive Check, erasing several drives
   at once, History, Settings (shop profile, look, install, support), phone brand guides, certificate
   details. Uses the helpers from app.js (S, call, esc, $, size, toast, renderStage, renderList, poll). */

/* ------------------------------------------------------------------ rail notes */
function sideNote() {
  const t = {
    files: ["Erase files, keep the drive", "Clear what deleted files left behind, or shred particular files and folders. Everything else stays."],
    history: ["Every certificate Nil made", "Search them, open them, or export the list for your records."],
    settings: ["Settings", "Your shop's details for certificates, how Nil looks, installing Nil, and getting help."],
  }[S.tab] || ["", ""];
  return `<div class="list-empty"><strong>${esc(t[0])}</strong>${esc(t[1])}</div>`;
}

/* ------------------------------------------------------------------ certificate details */
function certMetaFields() {
  const m = S.certMeta || {};
  return `<details class="certmeta"><summary>Add customer or asset details to the certificate (optional)</summary>
    <div class="fmtrow"><label>Customer <input id="cm-customer" maxlength="120" value="${esc(m.customer || "")}"></label>
    <label>Asset tag or invoice <input id="cm-asset" maxlength="80" value="${esc(m.asset_tag || "")}"></label>
    <label>Erased by <input id="cm-tech" maxlength="100" value="${esc(m.technician || (S.profile || {}).technician || "")}"></label></div></details>`;
}
function readCertMeta() {
  const v = id => ($(id) || {}).value || "";
  S.certMeta = { customer: v("#cm-customer"), asset_tag: v("#cm-asset"), technician: v("#cm-tech") };
  return S.certMeta;
}

/* ------------------------------------------------------------------ check a drive (read only) */
function renderCheck(st, d) {
  st.innerHTML = `<div class="view">${head(d)}${viewTabs(d)}
    <h2>Is this drive really empty?</h2>
    <p class="lede">Nil reads the drive without changing anything and looks for what files leave behind: photos, videos,
      documents, archives and app databases. Useful for a used drive you bought, or to see what an erase left.</p>
    <div class="cards2">
      <button class="card" data-mode="quick"><b>Quick look</b><span>2,000 spots across the drive. About a minute.</span></button>
      <button class="card" data-mode="full"><b>Full check</b><span>Reads every byte. About as long as copying the whole drive.</span></button>
    </div>
    <p class="small">${d.kind === "hdd" ? "On a hard disk, blank really means blank." :
      "On SSDs, pen drives and cards, Nil sees what the drive gives back. Its hidden spare flash can't be read by any software."}</p></div>`;
  bindHead(d); bindViewTabs(st, d);
  st.querySelectorAll("[data-mode]").forEach(b => b.onclick = async () => {
    const r = await call("start_check", d.id, b.dataset.mode);
    if (r.error) return toast(r.error, true);
    S.jobs[d.id] = r.job; S.snaps[r.job] = await call("job", r.job); renderStage(); poll();
  });
}

const FOUND_LABEL = { photos: "photos", videos: "videos", documents: "documents", "documents and archives": "Office files or zip archives",
  archives: "archives", databases: "app databases (chats, browsers)", music: "music files" };

function renderCheckJob(st, d, j) {
  const running = j.state === "running", r = j.result || {};
  const pct = Math.floor(j.total ? 100 * j.done / j.total : 0);
  const found = Object.entries(r.found || {}).sort((a, b) => b[1] - a[1]);
  const cls = { VERIFIED: "", BEST_EFFORT: "warn", FAILED: "bad" }[j.grade] ?? "bad";
  st.innerHTML = `<div class="view">${head(d)}
    ${running ? `<div class="status" aria-live="polite"><div class="pct" id="pct">${pct}%</div>
      <div><div class="phase" id="phase">${esc(j.phase_label)}</div><div class="numbers" id="nums"></div></div></div>
      <div class="actions" id="stopwrap">${stopOrNote(j)}</div>`
    : `<div class="result ${cls}"><div class="big">${j.error ? "Check didn't finish" : { VERIFIED: "Looks empty", BEST_EFFORT: "Mostly blank", FAILED: "Not empty" }[j.grade]}</div>
        <p>${esc(j.error || r.verdict || "")}</p>
        ${r.read ? `<p class="small">Nil read ${size(r.read)}${r.mode === "quick" ? " in 2,000 places spread over the drive" : ", the whole drive"}; ${(100 * (r.used_share || 0)).toFixed(1)}% of it held data.</p>` : ""}
        ${found.length ? `<ul class="found">${found.map(([k, n]) => `<li><b>${n.toLocaleString()}</b> ${esc(FOUND_LABEL[k] || k)}</li>`).join("")}</ul>
          <p class="small">Counts are where a file starts${r.mode === "quick" ? " in the parts Nil looked at; the real number is likely much higher" : ""}.</p>` : ""}</div>
      <div class="actions">${j.grade === "FAILED" && !j.error ? '<button class="primary" id="toerase">Erase this drive</button>' : ""}
        ${r.mode === "quick" && !j.error ? '<button class="ghost" id="full">Do a full check</button>' : ""}
        <button class="ghost" id="back">Back</button></div>`}</div>`;
  bindHead(d); updateNumbers(j);
  if (running) return bindStop(j);
  const done = () => { delete S.jobs[d.id]; };
  $("#toerase")?.addEventListener("click", () => { done(); S.view[d.id] = "erase"; renderStage(); });
  $("#back").onclick = () => { done(); renderStage(); };
  $("#full")?.addEventListener("click", async () => {
    const x = await call("start_check", d.id, "full"); if (x.error) return toast(x.error, true);
    S.jobs[d.id] = x.job; S.snaps[x.job] = await call("job", x.job); renderStage(); poll();
  });
}

/* ------------------------------------------------------------------ several drives at once */
function multiBar() {
  return `<div class="multibar"><button class="quiet" data-multi>${S.multi ? "Done choosing" : "Erase several drives"}</button>
    ${S.multi ? `<span class="small">${S.picked.size} chosen</span>` : ""}</div>`;
}

function renderBatch(st) {
  const chosen = S.drives.filter(d => S.picked.has(d.id));
  const running = chosen.filter(d => { const j = S.snaps[S.jobs[d.id]]; return j && j.state === "running"; });
  const rows = chosen.map(d => {
    const j = S.snaps[S.jobs[d.id]];
    const status = !j ? `${esc(d.plan.methods.find(m => m.recommended)?.title || "")}, ${d.plan.grade === "VERIFIED" ? "Verified" : "Best-effort"}`
      : j.state === "running" ? `${Math.floor(j.total ? 100 * j.done / j.total : 0)}%, ${esc(j.phase_label)}`
      : ({ VERIFIED: "Verified wipe", BEST_EFFORT: "Best-effort wipe", FAILED: "Not clean" }[j.grade] || j.state) + (j.error ? `: ${esc(j.error)}` : "");
    return `<tr><td><b>${esc(d.name)}</b><br><span class="small">${esc(d.serial || "")}, ${size(d.display_size || d.size)}</span></td><td data-row="${esc(d.id)}">${status}</td>
      <td>${j && j.state === "done" && j.grade !== "FAILED" ? `<button class="quiet" data-cert="${esc(j.id)}">Certificate</button>` : ""}</td></tr>`;
  }).join("");
  const n = chosen.length, started = chosen.some(d => S.jobs[d.id]);
  st.innerHTML = `<div class="view"><h1>Erase several drives</h1>
    <p class="lede">Tick drives in the list. Each gets the recommended method for its kind, is checked afterwards and gets its own certificate.</p>
    ${n ? `<table class="batch">${rows}</table>` : '<p class="small">No drives chosen yet.</p>'}
    ${n && !started ? `${certMetaFields()}<div class="confirm"><div><label for="typed">To erase all ${n}, type <b>ERASE ${n}</b></label>
      <input id="typed" autocomplete="off" spellcheck="false" placeholder="ERASE ${n}"></div>
      <button class="primary" id="go" disabled>Erase ${n} drive${n > 1 ? "s" : ""}</button>
      <p class="warnline">Everything on ${n > 1 ? "these drives" : "this drive"} will be destroyed. This can't be undone.</p></div>` : ""}
    ${started && !running.length ? '<div class="actions"><button class="ghost" id="allcerts">Save all certificates</button><button class="ghost" id="clear">Start a new batch</button></div>' : ""}</div>`;
  const typed = $("#typed"), go = $("#go");
  typed?.addEventListener("input", () => go.disabled = typed.value.trim().toUpperCase() !== `ERASE ${n}`);
  go?.addEventListener("click", async () => {
    go.disabled = true;
    for (const d of chosen) {
      const m = d.plan.methods.find(x => x.recommended) || d.plan.methods[0];
      const r = await call("start_wipe", d.id, m.id, d.confirm, null, null, null);
      if (r.error) toast(`${d.name}: ${r.error}`, true);
      else { S.jobs[d.id] = r.job; S.snaps[r.job] = await call("job", r.job); }
    }
    readCertMeta(); poll(); renderStage(); batchTicker();
  });
  st.querySelectorAll("[data-cert]").forEach(b => b.onclick = () => call("certificate", b.dataset.cert, S.certMeta || {}).then(r => toast(r.error || "Saved " + r.path, !!r.error)));
  $("#allcerts")?.addEventListener("click", async () => {
    let k = 0;
    for (const d of chosen) { const j = S.snaps[S.jobs[d.id]]; if (j && j.grade !== "FAILED") { await call("certificate", j.id, S.certMeta || {}); k++; } }
    toast(`Saved ${k} certificate${k === 1 ? "" : "s"} in your certificates folder`);
  });
  $("#clear")?.addEventListener("click", () => { chosen.forEach(d => delete S.jobs[d.id]); S.picked = new Set(); refresh(); });
}
function batchTicker() {
  if (!(S.tab === "drives" && S.multi)) return;
  renderBatch($("#stage"));
  if (S.drives.some(d => S.picked.has(d.id) && S.snaps[S.jobs[d.id]]?.state === "running")) setTimeout(batchTicker, 1000);
}

/* ------------------------------------------------------------------ Files tab */
async function renderFiles(st) {
  const v = await call("volumes");
  const vols = (v.volumes || []).filter(x => x.size);
  const jid = S.jobs.files, j = jid && S.snaps[jid];
  const sh = S.shred || null;
  st.innerHTML = `<div class="view"><h1>Erase files, keep the drive</h1>
    ${j ? fileJob(j) : ""}
    <section class="block"><h2>Clear deleted files</h2>
      <p>Files you deleted (and emptied from the Recycle Bin) stay on the drive until something writes over them. Nil writes over all the
        free space of a partition, then removes its filler. Your current files aren't touched.</p>
      ${vols.length ? `<div class="vpick">${vols.map(x => `<label class="vopt"><input type="radio" name="vol" value="${esc(x.id)}">
        <span><b>${x.letter ? esc(x.letter) + ": " : ""}${esc(x.label || "No name")}</b><br><span class="small">${esc(x.drive)}, ${x.used != null ? size(x.size - x.used) + " free" : size(x.size)}</span></span></label>`).join("")}</div>
        <button class="primary" id="fs-go" disabled>Clear deleted files</button>`
      : '<p class="small">No partitions with a drive letter were found.</p>'}
      <p class="small">Takes about as long as copying that much data. On SSDs, pen drives and cards the drive may keep old copies in hidden spare flash.</p></section>
    <section class="block"><h2>Shred files or folders</h2>
      <p>Overwrites the files with zeros and removes them, names included. They don't go to the Recycle Bin.</p>
      <div class="actions"><button class="ghost" id="pick-files">Choose files</button><button class="ghost" id="pick-folder">Choose a folder</button></div>
      ${sh ? `<div class="shredsum"><p><b>${sh.count.toLocaleString()} file${sh.count === 1 ? "" : "s"}</b>, ${size(sh.bytes)}${sh.paths.length === 1 ? ` in ${esc(sh.paths[0])}` : ` from ${sh.paths.length} places`}</p>
        ${sh.refused.length ? `<p class="warnline">${sh.refused.map(r => esc(r.why)).join(" ")}</p>` : ""}
        ${sh.count ? `<div class="confirm"><div><label for="sh-typed">To shred them, type <b>SHRED</b></label>
          <input id="sh-typed" autocomplete="off" placeholder="SHRED"></div><button class="primary" id="sh-go" disabled>Shred</button>
          <p class="warnline">They can't be brought back, from a backup on this computer or anywhere else Nil can reach.</p></div>` : ""}</div>` : ""}
      <p class="small">Copies of these files elsewhere (cloud sync folders, backups, email) are separate files and stay.</p></section></div>`;
  const go = $("#fs-go");
  st.querySelectorAll('input[name="vol"]').forEach(r => r.onchange = () => go.disabled = false);
  go?.addEventListener("click", async () => {
    const id = st.querySelector('input[name="vol"]:checked').value;
    const r = await call("start_free_space", id); if (r.error) return toast(r.error, true);
    S.jobs.files = r.job; S.snaps[r.job] = await call("job", r.job); renderStage(); poll();
  });
  const pick = async folder => {
    const r = await call("choose_paths", folder); if (r.error) return toast(r.error, true);
    if (!r.paths || !r.paths.length) return;
    S.shred = r; renderStage();
  };
  $("#pick-files").onclick = () => pick(false);
  $("#pick-folder").onclick = () => pick(true);
  const t = $("#sh-typed"), sg = $("#sh-go");
  t?.addEventListener("input", () => sg.disabled = t.value.trim().toUpperCase() !== "SHRED");
  sg?.addEventListener("click", async () => {
    const r = await call("start_shred", S.shred.paths, t.value); if (r.error) return toast(r.error, true);
    S.shred = null; S.jobs.files = r.job; S.snaps[r.job] = await call("job", r.job); renderStage(); poll();
  });
  if (j && j.state === "running") bindStop(j);
  $("#fj-close")?.addEventListener("click", () => { delete S.jobs.files; renderStage(); });
  $("#fj-cert")?.addEventListener("click", () => call("certificate", j.id, {}).then(r => toast(r.error || "Certificate saved to " + r.path, !!r.error)));
}

function fileJob(j) {
  if (j.state === "running") {
    const pct = Math.floor(j.total ? 100 * j.done / j.total : 0);
    return `<div class="status" aria-live="polite"><div class="pct" id="pct">${pct}%</div>
      <div><div class="phase" id="phase">${esc(j.phase_label)}</div><div class="numbers" id="nums"></div></div></div>
      <div class="actions" id="stopwrap">${stopOrNote(j)}</div>`;
  }
  const ok = j.state === "done" && j.grade !== "FAILED";
  return `<div class="result ${ok ? (j.grade === "VERIFIED" ? "" : "warn") : "bad"}"><div class="big">${ok ? "Done" : "Didn't finish"}</div>
    <p>${esc(j.error || j.verify_summary || "")}</p>${(j.notes || []).length ? `<ul>${j.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}</div>
    <div class="actions">${ok ? '<button class="primary" id="fj-cert">Save certificate</button>' : ""}<button class="ghost" id="fj-close">Close</button></div>`;
}

/* ------------------------------------------------------------------ History */
async function renderHistory(st) {
  const h = await call("history");
  const items = h.items || [];
  const q = (S.histQ || "").toLowerCase();
  const shown = items.filter(x => !q || [x.device, x.model, x.serial, x.customer, x.asset_tag, x.technician, x.id].join(" ").toLowerCase().includes(q));
  const res = { VERIFIED: "Verified", BEST_EFFORT: "Best-effort", CONFIRMED: "Confirmed", FAILED: "Not clean" };
  st.innerHTML = `<div class="view"><h1>History</h1>
    <p class="lede">${items.length ? `${items.length.toLocaleString()} certificate${items.length === 1 ? "" : "s"} in ${esc(h.folder)}.` : "Certificates you save appear here."}</p>
    <div class="histbar"><input id="hq" type="search" placeholder="Search device, serial, customer, asset tag" value="${esc(S.histQ || "")}">
      <button class="ghost" id="csv" ${items.length ? "" : "disabled"}>Export as spreadsheet (CSV)</button>
      <button class="ghost" id="folder">Open folder</button></div>
    ${shown.length ? `<table class="hist"><thead><tr><th>Date</th><th>Device</th><th>Result</th><th>Customer / asset</th><th>Signed</th></tr></thead><tbody>
      ${shown.map(x => `<tr data-open="${esc(x.path)}" tabindex="0"><td>${x.finished ? new Date(x.finished * 1000).toLocaleString() : "—"}</td>
        <td><b>${esc(x.device || "")}</b><br><span class="small">${esc(x.serial || "")}</span></td>
        <td><span class="pill ${esc((x.result || "").toLowerCase())}">${esc(res[x.result] || x.result || "")}</span>${x.demo ? ' <span class="small">demo</span>' : ""}</td>
        <td>${esc([x.customer, x.asset_tag].filter(Boolean).join(", ") || "—")}</td>
        <td>${!x.valid ? '<span class="bad-text">Signature broken</span>' : x.mine ? "By this PC" : `<span class="small">${esc(x.signer || "")}</span>`}</td></tr>`).join("")}</tbody></table>`
      : items.length ? '<p class="small">Nothing matches.</p>' : ""}</div>`;
  const hq = $("#hq");
  hq.oninput = () => { S.histQ = hq.value; clearTimeout(S._hq); S._hq = setTimeout(() => { renderHistory(st).then(() => { const n = $("#hq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }); }, 250); };
  $("#csv").onclick = () => call("export_history").then(r => toast(r.error || `Saved ${r.count} rows to ${r.path}`, !!r.error));
  $("#folder").onclick = () => call("open_certificates");
  st.querySelectorAll("[data-open]").forEach(tr => {
    const open = () => call("open_file", tr.dataset.open).then(r => r.error && toast(r.error, true));
    tr.onclick = open; tr.onkeydown = e => { if (e.key === "Enter") open(); };
  });
}

/* ------------------------------------------------------------------ Settings */
async function renderSettings(st) {
  const [p, prefs, inst, upd] = await Promise.all([call("profile"), call("prefs"), call("install_status"), call("update_status")]);
  S.profile = p;
  st.innerHTML = `<div class="view"><h1>Settings</h1>
    <section class="block"><h2>Your shop or company on certificates</h2>
      <p>Shown at the top of every certificate. Leave it empty if you're erasing your own things.</p>
      <div class="formgrid">
        <label>Name <input id="pf-name" maxlength="200" value="${esc(p.name || "")}" placeholder="e.g. Sri Murugan Mobiles"></label>
        <label>Address <input id="pf-address" maxlength="200" value="${esc(p.address || "")}"></label>
        <label>Phone, email or website <input id="pf-contact" maxlength="200" value="${esc(p.contact || "")}"></label>
        <label>Usually erased by <input id="pf-tech" maxlength="100" value="${esc(p.technician || "")}"></label></div>
      <div class="logo-row">${p.logo ? `<img src="${esc(p.logo)}" alt="Your logo">` : '<span class="small">No logo</span>'}
        <button class="ghost" id="pf-logo">Choose logo</button>${p.logo ? '<button class="quiet" id="pf-nologo">Remove</button>' : ""}</div>
      <div class="actions"><button class="primary" id="pf-save">Save</button></div>
      ${p.code ? `<div class="codebox"><span>Your signer code</span><b>${esc(p.code)}</b>
        <p>Every certificate from this computer carries this code. Put it on your counter, card or website: when a customer checks a certificate,
          the checker shows its code, and a match proves it came from you. Nobody else can produce it.</p></div>` : ""}</section>
    <section class="block"><h2>Look</h2>
      <div class="seg3" role="radiogroup">${[["system", "Match my computer"], ["light", "Light"], ["dark", "Dark"]].map(([k, l]) =>
        `<label><input type="radio" name="theme" value="${k}" ${prefs.theme === k ? "checked" : ""}><span>${l}</span></label>`).join("")}</div>
      <h3>Language</h3>
      <div class="seg3" role="radiogroup">${[["en", "English"], ["ta", "தமிழ்"], ["hi", "हिन्दी"]].map(([k, l]) =>
        `<label><input type="radio" name="lang" value="${k}" ${(prefs.lang || "en") === k ? "checked" : ""}><span>${l}</span></label>`).join("")}</div>
      <p class="small">Tamil and Hindi cover the main screens. Warnings, results and certificates stay in English for now, so nothing important is lost in translation.</p></section>
    ${inst.can_install ? `<section class="block"><h2>Install Nil on this computer</h2>
      ${inst.running_installed ? `<p>Nil is installed in ${esc(inst.where)} and updates itself there.</p>`
        : `<p>Puts Nil in ${esc(inst.where)} with a Start menu and desktop shortcut, so you don't need to keep the downloaded file. It can be removed like any app.</p>
           <button class="ghost" id="install">${inst.installed ? "Update the installed copy" : "Install"}</button>`}</section>` : ""}
    <section class="block"><h2>Updates</h2>
      <p>${upd.auto ? (upd.installed ? `Nil ${esc(upd.installed)} is installed and starts next time.` : upd.unpublished ? "Nil checks for updates every few hours. No release has been published yet."
        : upd.error ? "Nil couldn't reach the update site last time and will try again." : `This is Nil ${esc(upd.version)}, the newest version.`) : `This is Nil ${esc(upd.version)}.`}
        Updates are signed, so Nil only ever installs a genuine one.</p></section>
    <section class="block"><h2>Help</h2>
      <p>If something goes wrong, make a support report and send it to whoever helps you with Nil. It holds Nil's log and basic facts about this computer's drives.
        It never contains your files, certificates or keys.</p>
      <button class="ghost" id="report">Make a support report</button></section>
    <section class="block"><h2>Privacy</h2>
      <p>Nil works entirely on this computer. It sends nothing about you, your drives or your files anywhere. It only goes online to check for
        its own updates and helper tools, and that request contains nothing about you. Certificates stay on this computer until you share them.</p></section>
  </div>`;
  let logo = p.logo || "";
  $("#pf-logo").onclick = async () => { const r = await call("choose_logo"); if (r.error) return toast(r.error, true); if (r.logo) { logo = r.logo; save(); } };
  $("#pf-nologo")?.addEventListener("click", () => { logo = ""; save(); });
  const save = async () => {
    const r = await call("save_profile", { name: $("#pf-name").value, address: $("#pf-address").value, contact: $("#pf-contact").value,
      technician: $("#pf-tech").value, logo });
    if (r.error) return toast(r.error, true);
    toast("Saved. New certificates will show these details."); renderSettings(st);
  };
  $("#pf-save").onclick = save;
  st.querySelectorAll('input[name="theme"]').forEach(r => r.onchange = async () => { applyTheme(r.value); await call("set_prefs", { theme: r.value }); });
  st.querySelectorAll('input[name="lang"]').forEach(r => r.onchange = async () => { await call("set_prefs", { lang: r.value }); setLang(r.value); });
  $("#install")?.addEventListener("click", async e => {
    e.target.disabled = true; const r = await call("install_app");
    toast(r.error || `Installed in ${r.where}. Use the Start menu or desktop shortcut from now on.`, !!r.error); renderSettings(st);
  });
  $("#report").onclick = () => call("support_report").then(r => toast(r.error || "Saved " + r.path, !!r.error));
}

/* ------------------------------------------------------------------ look */
function applyTheme(t) {
  document.documentElement.dataset.theme = t === "dark" || t === "light" ? t : "";
}

/* ------------------------------------------------------------------ phone brand guides */
const BRANDS = {
  samsung: ["Samsung", ["Settings › About phone › Software information, then tap <b>Build number</b> seven times.",
    "Back in Settings, open <b>Developer options</b> and turn on <b>USB debugging</b>."]],
  xiaomi: ["Xiaomi, Redmi, POCO", ["Settings › About phone, then tap <b>OS version</b> (older phones: <b>MIUI version</b>) seven times.",
    "Settings › Additional settings › <b>Developer options</b>, turn on <b>USB debugging</b>."]],
  vivo: ["vivo, iQOO", ["Settings › About phone › Version (or Software version), then tap <b>Software version</b> seven times.",
    "Settings › System management › <b>Developer options</b>, turn on <b>USB debugging</b>."]],
  oppo: ["OPPO, realme, OnePlus", ["Settings › About device › Version, then tap <b>Build number</b> seven times.",
    "Settings › Additional settings › <b>Developer options</b>, turn on <b>USB debugging</b>."]],
  stock: ["Google Pixel, Motorola, Nokia, others", ["Settings › About phone, then tap <b>Build number</b> seven times.",
    "Settings › System › <b>Developer options</b>, turn on <b>USB debugging</b>."]],
};
function brandGuide() {
  const b = S.brand || "samsung";
  return `<div class="brands" role="tablist">${Object.entries(BRANDS).map(([k, [n]]) => `<button role="tab" data-brand="${k}" aria-selected="${k === b}">${esc(n)}</button>`).join("")}</div>
    <ol>${BRANDS[b][1].map(x => `<li>${x}</li>`).join("")}<li>Plug in the cable and tap <b>Allow</b> on the phone.</li></ol>
    <p class="small">Can't find it? Search for "Build number" in the phone's Settings. Menu names change a little between versions.</p>`;
}
function bindBrandGuide(st) {
  st.querySelectorAll("[data-brand]").forEach(x => x.onclick = () => { S.brand = x.dataset.brand; renderStage(); });
}

/* ------------------------------------------------------------------ start-up */
(async () => {
  try {
    await bridgeReady();
    const p = await call("prefs");
    applyTheme(p.theme || "system");
    if (p.lang && p.lang !== "en") setLang(p.lang);
    S.profile = await call("profile");
  } catch (e) { /* the old screens still work */ }
})();
