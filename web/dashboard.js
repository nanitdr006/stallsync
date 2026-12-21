/* StallSync operator dashboard */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const S = {
  photos: new Map(), cards: new Map(), jobs: new Map(), copies: {},
  filter: "all", state: null, settings: null, queue: null, queueAt: 0, ws: null,
};

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) { o.method = o.method || "POST"; o.headers = { "Content-Type": "application/json" }; o.body = JSON.stringify(o.json); delete o.json; }
  const r = await fetch(path, o);
  if (r.status === 401) { location.href = "/login"; throw new Error("PIN needed"); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.detail) || r.statusText);
  return data;
}

function ago(t) {
  if (!t) return "";
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 60) return `${Math.round(s)}s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
const clock = (t) => (t ? new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");

/* ---------- sound ---------- */
let audio;
document.addEventListener("pointerdown", () => { if (!audio) try { audio = new AudioContext(); } catch (e) {} }, { once: true });
function beep(freq = 880, ms = 120, times = 1) {
  if (!audio) return;
  for (let i = 0; i < times; i++) {
    const o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = freq; o.connect(g); g.connect(audio.destination);
    const t = audio.currentTime + i * (ms / 1000 + 0.08);
    g.gain.setValueAtTime(0.15, t); g.gain.exponentialRampToValueAtTime(0.001, t + ms / 1000);
    o.start(t); o.stop(t + ms / 1000);
  }
}

function toast(message, level = "error") {
  const el = document.createElement("div");
  el.className = "alert " + (level === "error" ? "" : "info");
  el.textContent = message;
  $("#alerts").prepend(el);
  setTimeout(() => el.remove(), level === "error" ? 12000 : 4000);
  if (level === "error") beep(330, 250, 3);
}

/* ---------- products / aspect ---------- */
function activeProduct() {
  const c = S.settings?.config;
  return c ? { id: c.active_product, ...c.products[c.active_product] } : null;
}
function productAspect(p) { return p ? p.size_in[0] / p.size_in[1] : 2 / 3; }
function productOf(photo) { const c = S.settings?.config; return c ? c.products[photo.product] || activeProduct() : null; }
const shortSize = (prod) => (prod?.size_in ? prod.size_in.map((v) => +v).join("×") : "");
function productSelect(p) {
  const prods = S.settings?.config?.products || {};
  if (Object.keys(prods).length < 2) return "";
  const locked = p.status === "queued" || p.status === "processing" || p.status === "received";
  return `<select data-act="product" title="Print this photo as…" ${locked ? "disabled" : ""}>` +
    Object.entries(prods).map(([k, v]) => `<option value="${esc(k)}" ${k === p.product ? "selected" : ""}>${esc(shortSize(v))} ${/magnet/i.test(k + (v.label || "")) ? "magnet" : "print"}</option>`).join("") +
    "</select>";
}

/* ---------- photo grid ---------- */
const STATUS_LABEL = { received: "Received", processing: "Processing", ready: "Waiting", queued: "In queue", printed: "Printed", rejected: "Rejected", error: "Problem" };

function cardHTML(p) {
  const busy = p.status === "received" || p.status === "processing" || !p.thumb_path;
  const copies = S.copies[p.id] || 1;
  const img = busy ? '<div class="spinner"></div>' : `<img loading="lazy" src="/media/thumb/${p.id}?v=${p._v || 0}" alt="">`;
  const canPrint = !!p.processed_path && p.status !== "rejected";
  const rejectBtn = p.status === "rejected"
    ? `<button data-act="restore" title="Bring back">Undo</button>`
    : `<button class="danger" data-act="reject" title="Do not print">✕</button>`;
  return `
    <div class="img" data-act="view">${img}<span class="badge ${p.status}">${STATUS_LABEL[p.status] || p.status}</span>
      ${p.prints ? `<span class="prints">×${p.prints} printed</span>` : ""}</div>
    <div class="meta"><span><b>#${p.id}</b> ${esc(p.source || "")}</span><span title="${clock(p.created)}">${clock(p.created)}</span></div>
    ${p.error ? `<div class="err">${esc(p.error)}</div>` : ""}
    <div class="actions">
      <span class="stepper" title="How many magnets"><button data-act="minus">−</button><span>${copies}</span><button data-act="plus">+</button></span>
      <button class="primary print" data-act="print" ${canPrint ? "" : "disabled"}>Print</button>
    </div>
    <div class="actions">
      ${productSelect(p)}
      <button class="crop" data-act="crop" title="Adjust crop" ${p.orig_path ? "" : "disabled"}>Crop</button>
      ${rejectBtn}
    </div>`;
}

function matchesFilter(p) {
  if (S.filter === "all") return true;
  return p.status === S.filter;
}

function upsertPhoto(p, isLive = false) {
  const old = S.photos.get(p.id);
  p._v = (old?._v || 0) + (isLive ? 1 : 0);
  S.photos.set(p.id, p);
  let el = S.cards.get(p.id);
  if (!el) {
    el = document.createElement("div");
    el.className = "card";
    el.dataset.id = p.id;
    S.cards.set(p.id, el);
    const grid = $("#grid");
    // newest first
    const after = [...S.cards.keys()].filter((id) => id > p.id).sort((a, b) => a - b)[0];
    const next = after ? S.cards.get(after)?.nextSibling : grid.firstChild;
    if (after) grid.insertBefore(el, next); else grid.prepend(el);
  }
  el.innerHTML = cardHTML(p);
  el.classList.toggle("attention", p.status === "ready" && S.state?.mode === "approve");
  el.hidden = !matchesFilter(p);
  const a = productAspect(productOf(p));
  $(".img", el).style.aspectRatio = a > 1 ? `${a}` : `${a}`;
  if (isLive && !old && S.state?.mode === "approve") beep(988, 90, 1);
  if (isLive && old && old.status !== "ready" && p.status === "ready" && S.state?.mode === "approve") beep(988, 90, 2);
  updateCounts();
}

function updateCounts() {
  const counts = { all: 0, ready: 0, queued: 0, printed: 0, rejected: 0, error: 0 };
  for (const p of S.photos.values()) { counts.all++; if (counts[p.status] !== undefined) counts[p.status]++; }
  for (const b of $$("#tabs button")) $(".count", b).textContent = counts[b.dataset.f] ? ` ${counts[b.dataset.f]}` : "";
  $("#empty").hidden = counts.all > 0;
}

$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  S.filter = b.dataset.f;
  $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b));
  for (const [id, el] of S.cards) el.hidden = !matchesFilter(S.photos.get(id));
});

$("#grid").addEventListener("change", async (e) => {
  const t = e.target.closest('select[data-act="product"]'); if (!t) return;
  const id = +t.closest(".card").dataset.id;
  try { await api(`/api/photos/${id}/product`, { json: { product: t.value } }); toast(`Photo #${id} will print as ${t.selectedOptions[0].textContent}`, "info"); }
  catch (err) { toast(err.message); }
});
$("#grid").addEventListener("click", async (e) => {
  if (e.target.closest("select")) return;
  const t = e.target.closest("[data-act]"); if (!t) return;
  const card = t.closest(".card"); const id = +card.dataset.id; const p = S.photos.get(id);
  const act = t.dataset.act;
  try {
    if (act === "plus" || act === "minus") {
      S.copies[id] = Math.max(1, Math.min(20, (S.copies[id] || 1) + (act === "plus" ? 1 : -1)));
      $(".stepper span", card).textContent = S.copies[id];
    } else if (act === "print") {
      await api(`/api/photos/${id}/print`, { json: { copies: S.copies[id] || 1 } });
      toast(`Photo #${id} sent to the print queue (${S.copies[id] || 1}×)`, "info");
    } else if (act === "reject") await api(`/api/photos/${id}/reject`, { json: {} });
    else if (act === "restore") await api(`/api/photos/${id}/restore`, { json: {} });
    else if (act === "crop") openCrop(p);
    else if (act === "view" && p.processed_path) view(`/media/processed/${id}?v=${p._v || 0}`);
  } catch (err) { toast(err.message); }
});

/* ---------- viewer ---------- */
function view(src) { const m = $("#viewer"); $("img", m).src = src; m.classList.add("open"); }
$("#viewer").addEventListener("click", () => $("#viewer").classList.remove("open"));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $$(".modal.open").forEach((m) => m.classList.remove("open")); });
$$("[data-close]").forEach((b) => b.addEventListener("click", () => b.closest(".modal").classList.remove("open")));

/* ---------- header / queue ---------- */
function renderHeader() {
  const st = S.state; if (!st) return;
  $("#eventName").textContent = st.event?.name || "";
  $$("#modeSeg button").forEach((b) => b.classList.toggle("on", b.dataset.mode === st.mode));
  const sel = $("#productSel");
  sel.innerHTML = Object.entries(st.products).map(([k, v]) => `<option value="${esc(k)}" ${k === st.active_product ? "selected" : ""}>${esc(v.label)}</option>`).join("");
  $("#lockBtn").hidden = !st.pin;
}

function renderQueue(q) {
  if (q) { S.queue = q; S.queueAt = Date.now(); }
  q = S.queue; if (!q) return;
  const gone = (Date.now() - S.queueAt) / 1000;
  const parts = (q.buckets || []).map((b) => {
    const left = b.seconds_left == null ? null : Math.max(0, b.seconds_left - gone);
    const label = b.size_in ? b.size_in.map((v) => +v).join("×") : b.label;
    return `${esc(label)} <b>${b.pending}/${b.slots}</b>${q.paused || left == null ? "" : ` <span class="muted">· ${Math.ceil(left)}s</span>`}`;
  });
  if (q.jobs_waiting) parts.push(`<span class="muted">${q.jobs_waiting} sheet(s) waiting</span>`);
  $("#qFill").innerHTML = parts.length ? parts.join(" &nbsp;|&nbsp; ") : '<span class="muted">No sheet filling</span>';
  $("#flushBtn").disabled = !(q.buckets || []).length;
  $("#pauseBtn").textContent = q.paused ? "Resume" : "Pause";
  $("#pauseBanner").hidden = !q.paused;
  $("#pauseReason").textContent = q.pause_reason || "Printing paused";
  if (q) renderPrinters(q);
}
function renderPrinters(q) {
  const key = JSON.stringify([q.printers, q.backend]);
  if (key === S.printersKey) return;
  S.printersKey = key;
  $("#printerChips").innerHTML = (q.printers || []).map((p, i) => {
    const cls = q.backend === "folder" ? "warn" : p.paused || !p.ok ? "bad" : "ok";
    const what = p.paused ? `Paused: ${p.reason}` : p.text || p.label;
    return `<span class="chip ${p.paused ? "paused" : ""}" data-i="${i}" title="${esc(what)}\nClick to ${p.paused ? "resume" : "pause"} this printer">` +
      `<span class="dot ${cls}"></span>${esc(p.label)}${p.busy_job ? ` <span class="busy">printing sheet ${p.busy_job}</span>` : ""}` +
      `${p.paused ? ' <b style="color:#ffb3b8">PAUSED</b>' : ""}</span>`;
  }).join("");
  if (q.backend === "folder") $("#printerChips").insertAdjacentHTML("beforeend", '<span class="chip" title="print.backend is folder, or pywin32 is missing"><span class="dot warn"></span>Save-only (no printing)</span>');
}
$("#printerChips").addEventListener("click", async (e) => {
  const chip = e.target.closest("[data-i]"); if (!chip) return;
  const p = S.queue.printers[+chip.dataset.i];
  try { renderQueue(await api(`/api/printer/${p.paused ? "resume" : "pause"}`, { json: { name: p.name } })); }
  catch (err) { toast(err.message); }
});
$("#lockBtn").onclick = async () => { await fetch("/logout", { method: "POST" }); location.href = "/login"; };
setInterval(() => renderQueue(), 500);

$("#flushBtn").onclick = () => api("/api/queue/flush", { json: {} }).then(renderQueue).catch((e) => toast(e.message));
$("#pauseBtn").onclick = () => api(`/api/queue/${S.queue?.paused ? "resume" : "pause"}`, { json: {} }).then(renderQueue).catch((e) => toast(e.message));
$("#resumeBtn").onclick = () => api("/api/queue/resume", { json: {} }).then(renderQueue).catch((e) => toast(e.message));
$("#modeSeg").onclick = (e) => {
  const b = e.target.closest("button"); if (!b) return;
  saveSettings({ print: { mode: b.dataset.mode } }, `Mode: ${b.textContent}`);
};
$("#productSel").onchange = (e) => saveSettings({ active_product: e.target.value }, "Product changed. New photos use it.");

/* ---------- sidebar ---------- */
function renderSidebar() {
  const st = S.state; if (!st) return;
  $("#qrUpload").src = "/qr/upload.png?" + Date.now();
  $("#uploadUrl").textContent = st.urls.upload; $("#uploadUrl").href = st.urls.upload;
  const port = location.port || 80;
  $("#otherIps").textContent = st.urls.ips.length > 1 ? "Other addresses: " + st.urls.ips.slice(1).map((i) => `${i}:${port}`).join(", ") : "";
  $("#wifiQrBox").hidden = !st.wifi;
  if (st.wifi) { $("#qrWifi").src = "/qr/wifi.png?" + Date.now(); $("#wifiName").textContent = S.settings?.config.network.wifi_ssid || ""; }
  const ip = st.urls.ips[0];
  let html = "";
  for (const f of st.hot_folders) html += `<div>USB tether folder</div><div><code>${esc(f)}</code></div>`;
  if (st.ftp.enabled) html += `<div>Camera FTP</div><div>server <b>${esc(ip)}</b> port <b>${st.ftp.port}</b><br>users: ${st.ftp.users.map(esc).join(", ")}</div>`;
  $("#sources").innerHTML = html || '<span class="muted">No sources enabled</span>';
  renderDevices(st.devices); renderStats(st.stats); renderSales(st.report);
}

function renderDevices(devs) {
  if (!devs?.length) return;
  $("#devices").innerHTML = devs.map((d) => {
    const fresh = Date.now() / 1000 - d.last_seen < 300;
    return `<div class="row"><span class="dot ${fresh ? "ok" : ""}"></span><span class="grow">${esc(d.source)}</span><span class="muted small">${d.count} · ${ago(d.last_seen)}</span></div>`;
  }).join("");
}

function renderSales(r) {
  if (!r) return;
  const money = (v) => `${esc(r.currency || "")}${Number(v || 0).toLocaleString()}`;
  $("#sales").innerHTML = `
    <div class="stat"><b>${r.pieces}</b><span>pieces printed</span></div>
    <div class="stat"><b>${money(r.amount)}</b><span>amount</span></div>`;
  $("#salesProducts").innerHTML = r.products.map((p) =>
    `<div class="row"><span class="grow">${esc(p.label)}</span><span class="muted">${p.pieces} × ${money(p.price)}</span><b>${money(p.amount)}</b></div>`).join("")
    + (r.products.length && !r.products.some((p) => p.price) ? '<div class="hint">Set prices in Settings → Product to see amounts.</div>' : "");
}
function renderStats(s) {
  if (!s) return;
  const sec = (v) => (v ? `${v.toFixed(1)}s` : "–");
  $("#stats").innerHTML = `
    <div class="stat"><b>${s.received}</b><span>photos received</span></div>
    <div class="stat"><b>${s.sheets}</b><span>sheets printed</span></div>
    <div class="stat"><b>${sec(s.avg_process_sec)}</b><span>avg arrive → ready</span></div>
    <div class="stat"><b>${sec(s.avg_to_print_sec)}</b><span>avg arrive → printed</span></div>`;
}

function renderJobs() {
  const jobs = [...S.jobs.values()].sort((a, b) => b.id - a.id).slice(0, 12);
  if (!jobs.length) return;
  const label = { pending: "Waiting", printing: "Printing…", done: "Printed", error: "FAILED", cancelled: "Cancelled" };
  $("#jobs").innerHTML = jobs.map((j) => `
    <div class="row job" data-id="${j.id}">
      ${j.sheet_path ? `<img src="/media/sheet/${j.id}" data-act="view" alt="">` : '<span style="width:44px"></span>'}
      <span class="grow"><b>Sheet ${j.id}</b> · ${j.photo_ids.length} pcs<br><span class="small ${j.status === "error" ? "problem" : "muted"}">${label[j.status] || j.status} ${j.status === "error" ? esc(j.error || "") : clock(j.finished || j.created)}</span></span>
      ${j.status === "error" ? `<button data-act="retry" class="primary">Retry</button><button data-act="cancel">Cancel</button>` : ""}
    </div>`).join("");
}
$("#jobs").addEventListener("click", async (e) => {
  const t = e.target.closest("[data-act]"); if (!t) return;
  const id = t.closest(".job").dataset.id;
  if (t.dataset.act === "view") return view(`/media/sheet/${id}?${Date.now()}`);
  try { await api(`/api/jobs/${id}/${t.dataset.act}`, { json: {} }); } catch (err) { toast(err.message); }
});

/* ---------- crop editor ---------- */
const C = { p: null, cx: 0.5, cy: 0.5, z: 1, aspect: 1 };
function cropAspectFor(imgW, imgH) {
  const pr = activeProduct(); if (!pr) return 1;
  const prod = S.settings.config.products[C.p.product] || pr;
  let [pw, ph] = prod.size_in;
  if (prod.match_orientation && pw !== ph && (imgW > imgH) !== (pw > ph) && (!prod.template || prod.template_landscape)) [pw, ph] = [ph, pw];
  const [, , aw, ah] = prod.photo_area || [0, 0, 1, 1];
  return (pw * aw) / (ph * ah);
}
function openCrop(p) {
  C.p = p;
  $("#cropTitle").textContent = `#${p.id}`;
  const img = $("#cropImg");
  img.onload = () => {
    C.aspect = cropAspectFor(img.naturalWidth, img.naturalHeight);
    const [mw, mh] = maxBox();
    if (p.crop) {
      const [x, y, w, h] = p.crop;
      C.z = Math.min(1, (w * img.clientWidth) / mw || 1);
      C.cx = x + w / 2; C.cy = y + h / 2;
    } else { C.z = 1; C.cx = 0.5; C.cy = 0.5; }
    $("#cropZoom").value = C.z;
    drawBox();
  };
  img.src = `/media/preview/${p.id}`;
  $("#cropModal").classList.add("open");
}
function maxBox() {
  const img = $("#cropImg"); const W = img.clientWidth, H = img.clientHeight;
  return W / H > C.aspect ? [H * C.aspect, H] : [W, W / C.aspect];
}
function boxRect() {
  const img = $("#cropImg"); const W = img.clientWidth, H = img.clientHeight;
  const [mw, mh] = maxBox(); const bw = mw * C.z, bh = mh * C.z;
  let x = C.cx * W - bw / 2, y = C.cy * H - bh / 2;
  x = Math.max(0, Math.min(x, W - bw)); y = Math.max(0, Math.min(y, H - bh));
  C.cx = (x + bw / 2) / W; C.cy = (y + bh / 2) / H;
  return { x, y, bw, bh, W, H };
}
function drawBox() {
  const r = boxRect(); const b = $("#cropBox");
  Object.assign(b.style, { left: r.x + "px", top: r.y + "px", width: r.bw + "px", height: r.bh + "px" });
}
$("#cropZoom").oninput = (e) => { C.z = +e.target.value; drawBox(); };
(() => {
  let drag = null;
  const box = $("#cropBox");
  box.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY, cx: C.cx, cy: C.cy }; box.setPointerCapture(e.pointerId); });
  box.addEventListener("pointermove", (e) => {
    if (!drag) return; const img = $("#cropImg");
    C.cx = drag.cx + (e.clientX - drag.x) / img.clientWidth; C.cy = drag.cy + (e.clientY - drag.y) / img.clientHeight; drawBox();
  });
  box.addEventListener("pointerup", () => (drag = null));
  $("#cropWrap").addEventListener("wheel", (e) => {
    e.preventDefault(); C.z = Math.max(0.15, Math.min(1, C.z * (e.deltaY > 0 ? 1.05 : 0.95))); $("#cropZoom").value = C.z; drawBox();
  }, { passive: false });
})();
async function saveCrop(crop, print) {
  try {
    await api(`/api/photos/${C.p.id}/crop`, { json: { crop, print_copies: print ? S.copies[C.p.id] || 1 : 0 } });
    $("#cropModal").classList.remove("open");
    toast(print ? `Photo #${C.p.id} re-cropped and sent to print` : `Photo #${C.p.id} re-cropped`, "info");
  } catch (err) { toast(err.message); }
}
function currentCrop() { const r = boxRect(); return [r.x / r.W, r.y / r.H, r.bw / r.W, r.bh / r.H]; }
$("#cropSave").onclick = () => saveCrop(currentCrop(), false);
$("#cropPrint").onclick = () => saveCrop(currentCrop(), true);
$("#cropAuto").onclick = () => saveCrop(null, false);

/* ---------- settings ---------- */
async function saveSettings(changes, okMsg) {
  try {
    S.settings = await api("/api/settings", { json: changes });
    await refreshState();
    if (okMsg) toast(okMsg, "info");
    return true;
  } catch (err) { toast(err.message); return false; }
}

async function openSettings() {
  S.settings = await api("/api/settings");
  const c = S.settings.config; const pid = c.active_product; const p = c.products[pid];
  const set = (id, v) => { const el = $("#" + id); if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? ""; };
  set("s_event_name", c.event.name); set("s_event_date", c.event.date_text);
  set("s_wifi_ssid", c.network.wifi_ssid); set("s_wifi_pw", c.network.wifi_password);
  set("s_mode", c.print.mode); set("s_copies", c.print.copies); set("s_batch", c.print.batch_wait_sec); set("s_scale", c.print.scale);
  $("#s_prod_label").textContent = p.label || pid;
  set("s_crop", p.crop);
  (p.photo_area || [0, 0, 1, 1]).forEach((v, i) => set("s_area" + i, v));
  set("s_cols", p.sheet.layout[0]); set("s_rows", p.sheet.layout[1]); set("s_gap", p.sheet.gap_in); set("s_cut", p.sheet.cut_marks);
  set("s_text_on", p.text.enabled); set("s_text", p.text.content); set("s_text_size", p.text.size_pt); set("s_text_color", p.text.color);
  $("#s_preset").innerHTML = S.settings.presets.map((x) => `<option>${x}</option>`).join(""); set("s_preset", c.adjust.preset);
  set("s_b", c.adjust.brightness); set("s_c", c.adjust.contrast); set("s_s", c.adjust.saturation); sliderLabels();
  set("s_upload_on", c.sources.upload.enabled); set("s_maxside", c.sources.upload.max_side);
  set("s_pin", c.server.dashboard_pin); set("s_currency", c.report.currency); set("s_price", p.price);
  $("#s_cur_label").textContent = c.report.currency || "";
  set("s_check_status", c.print.check_status);
  await fillTemplates(p.template);
  try {
    const pr = await api("/api/printers");
    const chosen = c.print.printers || [""];
    const names = [""].concat(pr.printers.filter((n) => n !== ""), chosen.filter((n) => n && !pr.printers.includes(n)));
    $("#s_printers").innerHTML = names.map((n) => `<label><input type="checkbox" value="${esc(n)}" ${chosen.includes(n) ? "checked" : ""}>
      ${n ? esc(n) : `Default printer${pr.default ? " (" + esc(pr.default) + ")" : ""}`}${n && !pr.printers.includes(n) ? ' <span class="problem">not found</span>' : ""}</label>`).join("");
    $("#s_backend").textContent = pr.backend === "folder" ? "Save-only mode: sheets are saved but not printed." : `Using ${pr.backend} printing`;
  } catch (e) { $("#s_printers").innerHTML = '<label><input type="checkbox" value="" checked> Default printer</label>'; }
  $("#s_error").textContent = ""; $("#s_layout_problem").textContent = "";
  $("#settingsModal").classList.add("open");
}
async function fillTemplates(selected) {
  const list = await api("/api/templates");
  $("#s_template").innerHTML = ['<option value="">No frame</option>'].concat(list.map((t) => `<option ${t === selected ? "selected" : ""}>${esc(t)}</option>`)).join("");
}
function sliderLabels() { for (const k of ["b", "c", "s"]) $("#v_" + k).textContent = (+$("#s_" + k).value).toFixed(2); }
["s_b", "s_c", "s_s"].forEach((id) => ($("#" + id).oninput = sliderLabels));

function productChanges() {
  const n = (id) => parseFloat($("#" + id).value);
  return {
    crop: $("#s_crop").value, template: $("#s_template").value, price: parseFloat($("#s_price").value) || 0,
    photo_area: [0, 1, 2, 3].map((i) => n("s_area" + i)),
    sheet: { layout: [parseInt($("#s_cols").value), parseInt($("#s_rows").value)], gap_in: n("s_gap"), cut_marks: $("#s_cut").checked },
    text: { enabled: $("#s_text_on").checked, content: $("#s_text").value, size_pt: n("s_text_size"), color: $("#s_text_color").value },
  };
}
async function checkLayout() {
  const c = S.settings.config; const p = c.products[c.active_product];
  const ch = productChanges();
  const merged = { ...p, ...ch, sheet: { ...p.sheet, ...ch.sheet } };
  const r = await api("/api/products/check", { json: merged });
  $("#s_layout_problem").textContent = r.problems.join("; ");
}
["s_cols", "s_rows", "s_gap"].forEach((id) => $("#" + id).addEventListener("change", checkLayout));

$("#s_template_file").onchange = async (e) => {
  const f = e.target.files[0]; if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  try { const r = await api("/api/templates", { method: "POST", body: fd }); await fillTemplates(r.path); toast("Frame uploaded", "info"); }
  catch (err) { toast(err.message); }
  e.target.value = "";
};

$("#s_save").onclick = async () => {
  const c = S.settings.config;
  if (!$$("#s_printers input:checked").length) { $("#s_error").textContent = "Tick at least one printer."; return; }
  const changes = {
    event: { name: $("#s_event_name").value, date_text: $("#s_event_date").value },
    network: { wifi_ssid: $("#s_wifi_ssid").value, wifi_password: $("#s_wifi_pw").value },
    print: { mode: $("#s_mode").value, copies: parseInt($("#s_copies").value) || 1, batch_wait_sec: parseFloat($("#s_batch").value) || 0,
             printers: $$("#s_printers input:checked").map((x) => x.value), scale: $("#s_scale").value,
             check_status: $("#s_check_status").checked },
    server: { dashboard_pin: $("#s_pin").value.trim() },
    report: { currency: $("#s_currency").value.trim() },
    products: { [c.active_product]: productChanges() },
    adjust: { preset: $("#s_preset").value, brightness: +$("#s_b").value, contrast: +$("#s_c").value, saturation: +$("#s_s").value },
    sources: { upload: { enabled: $("#s_upload_on").checked, max_side: parseInt($("#s_maxside").value) || 2400 } },
  };
  try {
    S.settings = await api("/api/settings", { json: changes });
    $("#settingsModal").classList.remove("open");
    await refreshState();
    toast("Settings saved. Use “Apply to waiting photos” to re-make photos not printed yet.", "info");
  } catch (err) { $("#s_error").textContent = err.message; }
};
$("#s_apply_waiting").onclick = async () => {
  try { const r = await api("/api/photos/reprocess_waiting", { json: {} }); toast(`Re-making ${r.count} waiting photo(s)`, "info"); }
  catch (err) { toast(err.message); }
};
$("#settingsBtn").onclick = () => openSettings().catch((e) => toast(e.message));

/* ---------- events ---------- */
async function openEvents() {
  const r = await api("/api/events");
  const date = (t) => (t ? new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "");
  $("#eventsList").innerHTML = r.events.map((e) => `
    <div class="row event-row ${e.current ? "current" : ""}">
      <span class="grow"><b>${esc(e.name)}</b> ${e.current ? '<span class="tag">open now</span>' : ""}<br>
        <span class="muted small">${date(e.started)} · ${e.photos} photos · ${e.sheets} sheets · ${esc(e.folder)}</span></span>
      ${e.current ? "" : `<button data-folder="${esc(e.folder)}">Open</button>`}
    </div>`).join("") || '<span class="muted">No events yet.</span>';
  $("#eventsModal").classList.add("open");
}
function busyWarning() {
  const q = S.queue || {};
  const waiting = (q.buckets || []).reduce((n, b) => n + b.pending, 0) + (q.jobs_waiting || 0);
  return waiting ? `\n\n${waiting} piece(s)/sheet(s) are still waiting to print in this event. They will print when you come back to it.` : "";
}
$("#eventName").onclick = () => openEvents().catch((e) => toast(e.message));
$("#newEventBtn").onclick = async () => {
  const name = $("#newEventName").value.trim();
  if (!name) return $("#newEventName").focus();
  if (!confirm(`Start the new event "${name}"?${busyWarning()}`)) return;
  try { $("#newEventBtn").disabled = true; await api("/api/events", { json: { name } }); location.reload(); }
  catch (err) { toast(err.message); $("#newEventBtn").disabled = false; }
};
$("#eventsList").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-folder]"); if (!b) return;
  if (!confirm(`Open this event?${busyWarning()}`)) return;
  try { b.disabled = true; await api("/api/events/switch", { json: { folder: b.dataset.folder } }); location.reload(); }
  catch (err) { toast(err.message); b.disabled = false; }
});

/* ---------- live connection ---------- */
async function refreshState(full = false) {
  const st = await api("/api/state");
  S.state = st;
  renderHeader(); renderQueue(st.queue); renderSidebar();
  for (const j of st.jobs) S.jobs.set(j.id, j);
  renderJobs();
  if (full) {
    for (const p of [...st.photos].reverse()) upsertPhoto(p);
  }
}

function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  S.ws = ws;
  ws.onopen = async () => {
    $("#connDot").className = "dot ok"; $("#connText").textContent = "Live";
    try { S.settings = await api("/api/settings"); await refreshState(true); } catch (e) {}
  };
  ws.onclose = (ev) => {
    if (ev.code === 4401) { location.href = "/login"; return; }
    $("#connDot").className = "dot bad"; $("#connText").textContent = "Reconnecting…";
    setTimeout(connect, 1500);
  };
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.type === "photo" && m.photo) upsertPhoto(m.photo, true);
    else if (m.type === "job") { S.jobs.set(m.job.id, m.job); renderJobs(); }
    else if (m.type === "queue") renderQueue(m.queue);
    else if (m.type === "devices") renderDevices(m.devices);
    else if (m.type === "alert") toast(m.message, m.level);
    else if (m.type === "settings") { S.settings = m.settings; refreshState(); }
    else if (m.type === "event_switched") location.reload();
  };
}
setInterval(() => { if (S.ws?.readyState === 1) api("/api/state").then((st) => { S.state = st; renderDevices(st.devices); renderStats(st.stats); renderSales(st.report); }).catch(() => {}); }, 15000);
connect();
