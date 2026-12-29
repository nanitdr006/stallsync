/* Dear Moments operator dashboard */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clone = (o) => JSON.parse(JSON.stringify(o));

const S = {
  photos: new Map(), cards: new Map(), jobs: new Map(), copies: {},
  filter: "all", state: null, settings: null, queue: null, queueAt: 0, ws: null, page: "live",
  presets: [], update: null, sel: new Set(), focus: null, bulkCopies: 1, sheetProd: null, sheetKey: "",
};

async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) { o.method = o.method || "POST"; o.headers = { "Content-Type": "application/json" }; o.body = JSON.stringify(o.json); delete o.json; }
  const r = await fetch(path, o);
  if (r.status === 401) { location.href = "/login"; throw new Error("PIN needed"); }
  // a far-away window whose access ended (new code, or switched off at the stall)
  if (r.status === 404 && path === "/api/state" && document.querySelector('meta[name="remote-stall"]')) { location.href = "/remote"; throw new Error("Access code needed"); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.detail) || r.statusText);
  return data;
}

function ago(t) {
  if (!t) return "";
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
const clock = (t) => (t ? new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");
const num = (v) => Number(v || 0).toLocaleString();
const money = (v) => `${S.state?.report?.currency || ""}${Number(v || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
const compact = (v) => (v >= 1e7 ? (v / 1e7).toFixed(1) + " Cr" : v >= 1e5 ? (v / 1e5).toFixed(1) + " L" : v >= 1e4 ? (v / 1e3).toFixed(1) + "K" : num(v));
const fmtIn = (v) => +(+v).toFixed(2);
const SRC_KIND = { phone: "Phone", folder: "USB / folder", ftp: "Camera", upload: "Phone", customer: "Customer" };
const copiesOf = (id) => S.copies[id] || S.photos.get(id)?.wanted || 1;
function srcName(src) {
  const [kind, ...rest] = String(src || "unknown").split(":");
  const name = rest.join(":").replace(/_/g, " ").trim();
  return name ? { name, kind: SRC_KIND[kind] || kind } : { name: kind, kind: "" };
}
const srcText = (src) => { const s = srcName(src); return s.kind ? `${s.name} · ${s.kind}` : s.name; };
const sizeText = (s) => (s ? `${fmtIn(s[0])} × ${fmtIn(s[1])} in` : "");

const ICON = {
  cam: '<svg viewBox="0 0 24 24"><path d="M4 7h3l2-2h6l2 2h3v12H4z"/><circle cx="12" cy="13" r="3.5"/></svg>',
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  print: '<svg viewBox="0 0 24 24"><path d="M7 8V3h10v5M6 17H4v-7h16v7h-2M7 14h10v7H7z"/></svg>',
  coin: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9 8h6M9 11h6M13 8c2 0 2 6-3 6l4 4"/></svg>',
  sheet: '<svg viewBox="0 0 24 24"><rect x="5" y="3" width="14" height="18" rx="1.5"/><path d="M9 7h2v2H9zM13 7h2v2h-2zM9 12h2v2H9zM13 12h2v2h-2z"/></svg>',
  bolt: '<svg viewBox="0 0 24 24"><path d="M13 2L4 14h7l-1 8 9-12h-7z"/></svg>',
  phone: '<svg viewBox="0 0 24 24"><rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/></svg>',
};
const kpi = (g, icon, label, value, sub = "") =>
  `<div class="kpi"><div class="ico ${g}">${ICON[icon]}</div><div><label>${esc(label)}</label><b>${value}</b>${sub ? `<small>${sub}</small>` : ""}</div></div>`;

/* ---------- sound ---------- */
let audio;
document.addEventListener("pointerdown", () => { if (!audio) try { audio = new AudioContext(); } catch (e) {} }, { once: true });
function beep(freq = 880, ms = 120, times = 1) {
  if (!audio || S.settings?.config?.ui?.sound === false) return;
  for (let i = 0; i < times; i++) {
    const o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = freq; o.connect(g); g.connect(audio.destination);
    const t = audio.currentTime + i * (ms / 1000 + 0.08);
    g.gain.setValueAtTime(0.15, t); g.gain.exponentialRampToValueAtTime(0.001, t + ms / 1000);
    o.start(t); o.stop(t + ms / 1000);
  }
}
function toast(message, level = "error") {
  message = String(message || "Something went wrong");
  // the same message again: refresh the one on screen instead of stacking copies
  const same = [...$("#alerts").children].find((x) => x.dataset.msg === message);
  const life = level === "error" ? 12000 : 4000;
  if (same && !same._leaving) { same.classList.remove("bump"); void same.offsetWidth; same.classList.add("bump"); clearTimeout(same._t); same._t = setTimeout(() => M.out(same), life); return; }
  const live = [...$("#alerts").children].filter((x) => !x._leaving);
  for (const old of live.slice(2)) M.out(old);  // at most 3 on screen, so they never hide the sheet buttons
  const el = document.createElement("div");
  el.dataset.msg = message;
  el.className = "toast " + (level === "error" ? "" : "info");
  el.innerHTML = `<b>${level === "error" ? "!" : "✓"}</b><span>${esc(message)}</span>`;
  el.style.setProperty("--life", life + "ms");
  el.onclick = () => M.out(el);
  $("#alerts").prepend(el);
  el._t = setTimeout(() => M.out(el), life);
  if (level === "error") beep(330, 250, 3);
}
// a bug in one part of the screen must not freeze the rest: report it once, keep going
window.addEventListener("error", (e) => { console.error(e.error || e.message); toast("Display problem: " + (e.message || "error") + ". Press Ctrl+R if something looks wrong."); });
window.addEventListener("unhandledrejection", (e) => { console.error(e.reason); toast(e.reason?.message || String(e.reason)); });
// after an update the app may still have this window open: load the new version
const PAGE_BUILD = document.querySelector('meta[name="build"]')?.content || "";
function checkBuild(st) {
  if (!PAGE_BUILD || !st?.build || st.build === PAGE_BUILD) return;
  if (sessionStorage.getItem("dm-reloaded") === st.build) return;  // never loop
  sessionStorage.setItem("dm-reloaded", st.build);
  location.reload();
}

/* ---------- theme & navigation ---------- */
const darkQuery = matchMedia("(prefers-color-scheme: dark)");
function setTheme(t) {
  localStorage.setItem("ss-theme", t);
  document.documentElement.dataset.theme = t === "auto" ? (darkQuery.matches ? "dark" : "light") : t;
  if (S.page === "sales") renderSalesPage();
}
darkQuery.addEventListener("change", () => { if (localStorage.getItem("ss-theme") === "auto") setTheme("auto"); });
function setAccent(a) {
  a = a || "coral";
  localStorage.setItem("ss-accent", a);
  if (a === "coral") delete document.documentElement.dataset.accent; else document.documentElement.dataset.accent = a;
  $$("#s_accent button").forEach((b) => b.classList.toggle("on", b.dataset.accent === a));
  if (S.page === "sales") renderSalesPage();
}
$("#themeBtn").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
$("#s_accent").onclick = (e) => { const b = e.target.closest("[data-accent]"); if (b) setAccent(b.dataset.accent); };

function go(page, anchor) {
  if (S.page === "products" && page !== "products" && E.dirty && !confirm("You have unsaved product changes. Leave without saving?")) return;
  if (!document.getElementById("page-" + page)) page = "live";
  const order = $$("#nav a").map((a) => a.dataset.page);
  document.querySelector("main").dataset.dir = order.indexOf(page) >= order.indexOf(S.page) ? "down" : "up";
  S.page = page;
  $$("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.page === page));
  $$(".page").forEach((p) => p.classList.toggle("on", p.id === "page-" + page));
  if (location.hash !== "#" + page) history.replaceState(null, "", "#" + page);
  const r = { products: openProducts, designs: openDesigns, sales: renderSalesPage, events: openEvents, locations: openLocations, devices: renderDevicesPage, customers: openCustomers, settings: openSettings, queue: renderQueuePage, print: openPrint, live: () => { $("#sheetList").dataset.key = ""; $("#sheetList")._want = ""; renderSheet(); } }[page];
  if (r) Promise.resolve(r()).then(() => {
    if (anchor) { const el = $("#" + anchor); el?.scrollIntoView({ behavior: "smooth", block: "center" }); el?.classList.add("flash"); setTimeout(() => el?.classList.remove("flash"), 1500); }
  }).catch((e) => toast(e.message));
  window.scrollTo({ top: 0 });
}
$("#nav").onclick = (e) => { const a = e.target.closest("a[data-page]"); if (a) go(a.dataset.page); };
document.addEventListener("click", (e) => { const a = e.target.closest("[data-goto]"); if (a) { e.preventDefault(); go(a.dataset.goto, a.dataset.anchor); } });
$("#eventPill").onclick = () => go("events");
$("#lockBtn").onclick = async () => { await fetch("/logout", { method: "POST" }); location.href = "/login"; };

/* ---------- products helpers ---------- */
function products() { return S.settings?.config?.products || {}; }
function activeProduct() { const c = S.settings?.config; return c ? { id: c.active_product, ...c.products[c.active_product] } : null; }
function productOf(photo) { return products()[photo.product] || activeProduct(); }
function productAspect(p) {
  if (!p) return 2 / 3;
  const b = +p.border_in || 0;
  return Math.max(0.1, p.size_in[0] - 2 * b) / Math.max(0.1, p.size_in[1] - 2 * b);
}
const shortSize = (prod) => (prod?.size_in ? prod.size_in.map((v) => fmtIn(v)).join("×") : "");
// a size as the operator works in it (Sizes & sheets: in, cm or mm), for the sheet tabs
function tabSize(prod) {
  if (!prod?.size_in) return "";
  const u = localStorage.getItem("ss-unit") || "in";
  if (u === "cm") return prod.size_in.map((v) => +(v * 2.54).toFixed(1)).join("×") + " cm";
  if (u === "mm") return prod.size_in.map((v) => Math.round(v * 25.4)).join("×") + " mm";
  return shortSize(prod);
}
function productSelect(p) {
  const prods = products();
  if (Object.keys(prods).length < 2) return "";
  const locked = p.status === "queued" || p.status === "processing" || p.status === "received";
  return `<select data-act="product" title="Print this photo as…" ${locked ? "disabled" : ""}>` +
    Object.entries(prods).map(([k, v]) => `<option value="${esc(k)}" ${k === p.product ? "selected" : ""}>${esc(v.label || k)}</option>`).join("") + "</select>";
}

/* ---------- photo grid ---------- */
const STATUS_LABEL = { received: "Received", processing: "Making…", ready: "Waiting", queued: "On sheet", printed: "Printed", rejected: "Rejected", error: "Problem" };
const LOOK_NAME = { none: "Natural", vivid: "Vivid", warm: "Warm", cool: "Cool", indoor: "Indoor", outdoor: "Outdoor", soft: "Soft", bw: "B&W", sepia: "Sepia", tint: "Tint" };
function cardHTML(p) {
  const busy = p.status === "received" || p.status === "processing" || !p.thumb_path;
  const copies = copiesOf(p.id);
  const img = busy ? '<div class="spinner"></div>' : `<img loading="lazy" src="/media/thumb/${p.id}?v=${p._v || 0}" alt="">`;
  const canPrint = !!p.processed_path && p.status !== "rejected";
  const rejectBtn = p.status === "rejected"
    ? `<button class="soft" data-act="restore" title="Bring back">Undo</button>`
    : `<button class="danger" data-act="reject" title="Do not print">✕</button>`;
  const look = (p.adjust ? `<span title="This photo has its own colour">🎨 ${esc(LOOK_NAME[p.adjust.preset] || "Custom")}</span>` : "")
    + (p.design ? `<span title="This photo has its own design">🖼 ${esc(p.design === "none" ? "No design" : (DZ.cat ? designName(p.design) : "Design"))}</span>` : "");
  const who = String(p.source || "").startsWith("customer:") ? `<span class="cust-tag" title="Sent by a customer${p.wanted ? `, wants ${p.wanted}` : ""}">👤 ${esc(p.name || srcName(p.source).name)}${p.wanted > 1 ? ` ×${p.wanted}` : ""}</span>` : "";
  const tags = look || who ? `<span class="look-dot">${who}${look}</span>` : "";
  return `
    <div class="img" data-act="view">${img}<span class="badge ${p.status}">${STATUS_LABEL[p.status] || p.status}</span>
      ${p.prints ? `<span class="prints">×${p.prints} printed</span>` : ""}${tags}
      <button class="sel" data-act="sel" title="Select (Space)">✓</button>${p.orig_path ? '<button class="eye" data-act="eyes" title="Eye check: zoom in on faces (Z)">👁</button>' : ""}</div>
    <div class="meta"><span class="src"><b>#${p.id}</b> ${esc(srcName(p.source).name)}</span><span title="${clock(p.created)}">${ago(p.created)}</span></div>
    ${p.error ? `<div class="err">${esc(p.error)}</div>` : ""}
    <div class="actions">
      <span class="stepper" title="How many pieces"><button data-act="minus">−</button><span>${copies}</span><button data-act="plus">+</button></span>
      <button class="primary print" data-act="print" ${canPrint ? "" : "disabled"} title="Add to the sheet (P)">Print</button>
    </div>
    <div class="actions">${productSelect(p)}
      <button class="soft crop" data-act="edit" title="Colour and crop (E)" ${p.orig_path ? "" : "disabled"}>Edit</button>
      <button class="soft studio-btn" data-act="studio" title="Design studio: crop, turn, colour, words, stickers (S)" ${p.orig_path ? "" : "disabled"}>✦</button>${rejectBtn}
    </div>`;
}
const matchesFilter = (p) => S.filter === "all" || p.status === S.filter;
function upsertPhoto(p, isLive = false) {
  const old = S.photos.get(p.id);
  p._v = (old?._v || 0) + (isLive ? 1 : 0);
  S.photos.set(p.id, p);
  let el = S.cards.get(p.id);
  if (!el) {
    el = document.createElement("div");
    el.className = "card"; el.dataset.id = p.id;
    S.cards.set(p.id, el);
    const grid = $("#grid");
    // newest first: a new photo (the usual case) goes straight to the top without searching
    let after;
    if (p.id < (S.maxId || 0)) for (const id of S.cards.keys()) if (id > p.id && (after === undefined || id < after)) after = id;
    S.maxId = Math.max(S.maxId || 0, p.id);
    if (after) grid.insertBefore(el, S.cards.get(after)?.nextSibling || null); else grid.prepend(el);
    if (isLive) M.arrive(el);
  }
  el.innerHTML = cardHTML(p);
  el.classList.toggle("attention", p.status === "ready" && S.state?.mode === "approve");
  el.classList.toggle("selected", S.sel.has(p.id));
  el.classList.toggle("focus", S.focus === p.id);
  el.hidden = !matchesFilter(p);
  $(".img", el).style.aspectRatio = `${productAspect(productOf(p))}`;
  if (isLive && S.state?.mode === "approve" && ((!old) || (old.status !== "ready" && p.status === "ready"))) beep(988, 90, old ? 2 : 1);
  if (!S.loading) updateCounts();
}
function updateCounts() {
  const counts = { all: 0, ready: 0, queued: 0, printed: 0, rejected: 0, error: 0 };
  for (const p of S.photos.values()) { counts.all++; if (counts[p.status] !== undefined) counts[p.status]++; }
  for (const b of $$("#tabs button")) $(".count", b).textContent = counts[b.dataset.f] ? counts[b.dataset.f] : "";
  $("#empty").hidden = counts.all > 0;
  $("#navReady").textContent = S.state?.mode === "approve" && counts.ready ? counts.ready : "";
}
$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  S.filter = b.dataset.f;
  $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b));
  for (const [id, el] of S.cards) el.hidden = !matchesFilter(S.photos.get(id));
  M.stagger([...$("#grid").children].filter((c) => !c.hidden).slice(0, 24), 22);
  for (const id of [...S.sel]) if (!matchesFilter(S.photos.get(id))) S.sel.delete(id);
  renderSel();
});
$("#cardSize").oninput = (e) => { $("#grid").style.setProperty("--card", e.target.value + "px"); localStorage.setItem("ss-card", e.target.value); };
if (localStorage.getItem("ss-card")) { $("#cardSize").value = localStorage.getItem("ss-card"); $("#grid").style.setProperty("--card", $("#cardSize").value + "px"); }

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
      S.copies[id] = Math.max(1, Math.min(50, copiesOf(id) + (act === "plus" ? 1 : -1)));
      $(".stepper span", card).textContent = S.copies[id];
    } else if (act === "sel") { e.stopPropagation(); toggleSel(id, e.shiftKey); }
    else if (act === "print") await printPhoto(id);
    else if (act === "reject") await api(`/api/photos/${id}/reject`, { json: {} });
    else if (act === "restore") await api(`/api/photos/${id}/restore`, { json: {} });
    else if (act === "edit") openEditor({ p });
    else if (act === "studio") openPhotoStudio(id);
    else if (act === "eyes") { e.stopPropagation(); openEyeCheck(id); }
    else if (act === "view") {
      if (S.sel.size || e.ctrlKey || e.metaKey || e.shiftKey) toggleSel(id, e.shiftKey);  // while selecting, a click selects
      else if (p.processed_path) view(`/media/processed/${id}?v=${p._v || 0}`);
    }
    setFocus(id);
  } catch (err) { toast(err.message); }
});

async function printPhoto(id, copies) {
  copies = copies || copiesOf(id);
  await api(`/api/photos/${id}/print`, { json: { copies } });
  M.photoToSheet(S.cards.get(id));
  followProduct(S.photos.get(id)?.product);
  toast(`Photo #${id} added to the sheet (${copies}×)`, "info");
}

/* ---------- selection & bulk actions ---------- */
function visibleIds() { return [...$$("#grid .card")].filter((c) => !c.hidden).map((c) => +c.dataset.id); }
function toggleSel(id, range = false) {
  if (range && S.lastSel != null) {
    const ids = visibleIds(), a = ids.indexOf(S.lastSel), b = ids.indexOf(id);
    if (a >= 0 && b >= 0) { for (const x of ids.slice(Math.min(a, b), Math.max(a, b) + 1)) S.sel.add(x); renderSel(); return; }
  }
  if (S.sel.has(id)) S.sel.delete(id); else S.sel.add(id);
  S.lastSel = id;
  renderSel();
}
function renderSel() {
  for (const [id, el] of S.cards) el.classList.toggle("selected", S.sel.has(id));
  $("#grid").classList.toggle("selecting", S.sel.size > 0);
  $("#bulkbar").hidden = !S.sel.size;
  $("#selCount").textContent = `${S.sel.size} selected`;
  $("#bulkCopies").textContent = S.bulkCopies;
  const prods = products();
  const html = '<option value="">Print as…</option>' + Object.entries(prods).map(([k, v]) => `<option value="${esc(k)}">${esc(v.label || k)}</option>`).join("");
  if ($("#bulkProduct").dataset.html !== html) { $("#bulkProduct").innerHTML = html; $("#bulkProduct").dataset.html = html; }
  $("#bulkProduct").hidden = Object.keys(prods).length < 2;
}
function selectWaiting() {
  S.sel = new Set([...S.photos.values()].filter((p) => p.status === "ready" && p.processed_path).map((p) => p.id));
  if (!S.sel.size) toast("No photos are waiting", "info");
  renderSel();
}
function setFocus(id) {
  const old = S.cards.get(S.focus); old?.classList.remove("focus");
  S.focus = id;
  const el = S.cards.get(id); if (el) { el.classList.add("focus"); el.scrollIntoView({ block: "nearest" }); }
}
async function bulk(action, extra = {}) {
  const ids = [...S.sel];
  if (!ids.length) return;
  try {
    const r = await api("/api/photos/bulk", { json: { ids, action, ...extra } });
    if (action === "print") {
      ids.slice(0, 8).forEach((id, i) => setTimeout(() => M.photoToSheet(S.cards.get(id)), i * 70));
      followProduct(S.photos.get(ids[0])?.product);
    }
    const what = { print: "added to the sheet", reject: "rejected", restore: "brought back", product: "changed" }[action];
    toast(`${r.count} photo(s) ${what}`, "info");
    S.sel.clear(); renderSel();
  } catch (err) { toast(err.message); }
}
$("#bulkbar").addEventListener("click", (e) => {
  const b = e.target.closest("[data-bulk]"); if (!b) return;
  const a = b.dataset.bulk;
  if (a === "plus" || a === "minus") { S.bulkCopies = Math.max(1, Math.min(50, S.bulkCopies + (a === "plus" ? 1 : -1))); renderSel(); }
  else if (a === "print") bulk("print", { copies: S.bulkCopies });
  else if (a === "reject") bulk("reject");
  else if (a === "look") openEditor({ ids: [...S.sel] });
  else if (a === "design") openEditor({ ids: [...S.sel], tab: "design" });
  else if (a === "clear") { S.sel.clear(); renderSel(); }
});
$("#bulkProduct").onchange = (e) => { if (e.target.value) bulk("product", { product: e.target.value }); e.target.value = ""; };
$("#selWaitingBtn").onclick = selectWaiting;
$("#lookAllBtn").onclick = () => openEditor({ scope: "unprinted" });
$("#keysBtn").onclick = () => $("#keysModal").classList.add("open");

/* ---------- waiting sheets: live previews (Live page panel and Print queue page) ---------- */
const hashStr = (t) => { let h = 5381; for (let i = 0; i < t.length; i++) h = ((h << 5) + h + t.charCodeAt(i)) | 0; return (h >>> 0).toString(36); };
function sheetProducts() { return S.state?.products || {}; }
function bucketOf(pid) { return (S.queue?.buckets || []).find((b) => b.product === pid); }
const MIX = "_mix";
// the queue a size's pieces wait in: its own sheets, or the shared mixed sheet
const queueKey = (pid) => (sheetProducts()[pid]?.mix && sheetProducts()[MIX] ? MIX : pid);
function currentSheetProduct() {
  const prods = sheetProducts();
  if (S.sheetProd && prods[S.sheetProd]) return queueKey(S.sheetProd);
  const fullest = [...(S.queue?.buckets || [])].sort((a, b) => b.pending - a.pending)[0];
  return queueKey(fullest?.product || S.state?.active_product || Object.keys(prods)[0]);
}
// show the sheets of the size the operator just added to
function followProduct(pid) { const k = pid && queueKey(pid); if (k && sheetProducts()[k]) { S.sheetProd = sheetProducts()[pid] ? pid : k; renderSheet(); } }
const sheetName = (prod) => {
  if (!prod.mixed) return `${shortSize(prod)} in · ${prod.sheet || "sheet"}`;
  const on = Object.values(sheetProducts()).filter((v) => v.mix && !v.mixed).map((v) => tabSize(v));
  return `Mixed sheet · ${prod.sheet || "sheet"}${on.length ? " · " + on.join(", ") : ""}`;
};
function sheetState(pid) {
  const prod = sheetProducts()[pid];
  const b = bucketOf(pid);
  const ids = b?.photo_ids || [];
  return pid + "|" + ids.map((id) => `${id}.${S.photos.get(id)?._v || 0}`).join(",") + "|" + (S.settings?.config?.print?.mirror ? 1 : 0)
    + "|" + (prod ? `${prod.slots}${prod.sheet_in}${prod.align}` : "") + "|" + hashStr(JSON.stringify((b?.plan || []).map((p) => p.boxes)));
}
const ALIGN_TXT = { top: "Top", middle: "Middle", bottom: "Bottom" };
function sheetCardsHTML(pid, { emptyCard = true } = {}) {
  const prod = sheetProducts()[pid]; if (!prod) return "";
  const b = bucketOf(pid), plan = b?.plan || [];
  if (!plan.length && !emptyCard) return "";
  const [sw, sh] = prod.sheet_in;
  const sheets = plan.length ? plan : [{ idx: [], ids: [], boxes: [], full: false }];
  const n = sheets.length, slots = prod.slots;
  const align = prod.align || "top";
  let html = "";
  sheets.forEach((part, s) => {
    const key = hashStr(sheetState(pid) + "#" + s);
    const count = part.ids.length, full = !!part.full;
    const sel = S.scSel && S.scSel.pid === pid && S.scSel.sheet === s ? S.scSel.slot : -1;
    const hits = part.boxes.map((bx, i) => `<button data-i="${part.idx[i]}" data-slot="${i}" data-photo="${part.ids[i]}" class="${i === sel ? "sel" : ""}" title="Photo #${part.ids[i]}: drag to move it anywhere on the sheet, click to pick it for the arrows" style="left:${(bx[0] / sw) * 100}%;top:${(bx[1] / sh) * 100}%;width:${(bx[2] / sw) * 100}%;height:${(bx[3] / sh) * 100}%"><i class="x" data-remove title="Take it off this sheet">✕</i></button>`).join("");
    html += `<div class="sheet-card ${full ? "full" : ""}" data-pid="${esc(pid)}" data-sheet="${s}">
      <div class="sc-head"><b>${n > 1 ? `Sheet ${s + 1} of ${n}` : "Sheet"}</b><span class="muted small">${esc(sheetName(prod))}</span>
        <span class="sc-count">${prod.mixed ? `${count} piece${count === 1 ? "" : "s"}` : `${count} / ${slots}`}</span>${full ? '<span class="sc-full">Full</span>' : ""}${part.overlap ? '<span class="sc-warn" title="Two pieces overlap or one is off the paper: drag it to a free place">⚠ Overlap</span>' : ""}</div>
      <div class="sc-stage"><div class="sc-img" style="aspect-ratio:${sw} / ${sh};width:min(100%, calc(var(--sc-h) * ${sw / sh}))"><img src="/api/sheet/preview.jpg?product=${encodeURIComponent(pid)}&sheet=${s}&k=${key}" alt="Sheet preview"><div class="sc-hits">${hits}</div></div></div>
      ${count ? "" : `<div class="muted small">${prod.mixed ? "Empty: photos of every size marked <b>Mixed sheet</b> share this sheet." : `Empty: ${slots} pieces of ${sizeText(prod.size_in)} fit.`} Press <b>Print</b> on a photo to add it.</div>`}
      ${count ? `<div class="sc-move"><span class="muted small sc-move-what">${sel >= 0 ? `Move photo #${part.ids[sel]}` : "Move all"}</span>
        <span class="nudge" title="Move ${sel >= 0 ? "the picked photo" : "every photo on this sheet"} (hold Shift for big steps)"><button data-move="left" title="Left">←</button><button data-move="up" title="Up">↑</button><button data-move="down" title="Down">↓</button><button data-move="right" title="Right">→</button></span>
        ${part.custom ? '<button class="ghost small-btn" data-move="reset" title="Back to the normal arrangement">Reset</button>' : ""}</div>` : ""}
      <div class="sc-btns"><button class="primary" data-sheet-act="print" ${count ? "" : "disabled"}>${full ? "Print" : "Print now"}${n > 1 ? " sheet " + (s + 1) : ""}</button>
        <a class="btn soft${count ? "" : " disabled"}" ${count ? `href="/api/sheet/pdf?product=${encodeURIComponent(pid)}&sheet=${s}" download` : ""} title="Download this sheet as a PDF without printing it">⬇ PDF</a>
        <button class="soft" data-sheet-act="clear" ${count ? "" : "disabled"} title="Take every photo off this sheet">Clear</button></div>
    </div>`;
  });
  return html;
}
function renderSheet() {
  const q = S.queue, prods = sheetProducts();
  if (!q || !Object.keys(prods).length) return;
  const pid = currentSheetProduct(); if (!prods[pid]) return;
  // one tab per size, always. A size printed on the mixed sheet opens that shared sheet
  // (its tab says "mixed"); two sizes with the same measurements also show their names.
  const mixB = bucketOf(MIX);
  const onMix = (k) => { let n = 0; for (const sh of mixB?.plan || []) for (const id of sh.ids) if (S.photos.get(id)?.product === k) n++; return n; };
  const sizes = Object.entries(prods).filter(([, v]) => !v.mixed);
  const label = (k, v) => tabSize(v) + "|" + (v.mix && prods[MIX] ? "mixed" : v.sheet || "");
  const twice = new Set(sizes.map(([k, v]) => label(k, v)).filter((x, i, a) => a.indexOf(x) !== i));
  const want = S.sheetProd && prods[S.sheetProd] && !prods[S.sheetProd].mixed ? S.sheetProd : null;
  let onDone = false;
  const tabs = sizes.map(([k, v]) => {
    const mixed = v.mix && prods[MIX];
    const n = mixed ? onMix(k) : bucketOf(k)?.pending || 0;
    const on = !onDone && (want ? k === want : queueKey(k) === pid);
    if (on) onDone = true;
    const name = (v.label || k).replace(/\s*\(.*\)\s*$/, "");
    return `<button data-prod="${esc(k)}" class="${on ? "on" : ""} ${n ? "has" : ""}${mixed ? " mixtab" : ""}" title="${esc(v.label)}${mixed ? " · prints on the mixed sheet with other sizes" : ""}">${esc(tabSize(v))}${twice.has(label(k, v)) || (v.frame_in || []).some((x) => x > 0) ? ` <em>${esc(name.length > 16 ? name.slice(0, 15) + "…" : name)}</em>` : ""} <small>${mixed ? "mixed" : esc(v.sheet || "")}</small>${n ? `<span class="n">${n}</span>` : ""}</button>`;
  }).join("");
  if ($("#sheetTabs").dataset.html !== tabs) { $("#sheetTabs").innerHTML = tabs; $("#sheetTabs").dataset.html = tabs; }
  const key = sheetState(pid);
  const list = $("#sheetList");
  if (list.dataset.key !== key && list._want !== key) { list._want = key; M.swap(list, sheetCardsHTML(pid), key); }
  const timerOn = q.timer === true;
  if (document.activeElement !== $("#timerToggle")) $("#timerToggle").checked = timerOn;
  if (document.activeElement !== $("#fullToggle")) $("#fullToggle").checked = !!q.auto_print_full;
  if (document.activeElement !== $("#timerSec")) $("#timerSec").value = q.batch_wait_sec ?? 15;
  const b = bucketOf(pid);
  const gone = (Date.now() - S.queueAt) / 1000;
  const secs = b?.seconds_left == null ? null : Math.max(0, b.seconds_left - gone);
  $("#countdown").textContent = q.paused ? "paused" : timerOn && secs != null ? `${Math.ceil(secs)}s` : "";
  $("#sheetJobs").textContent = q.jobs_waiting ? `${q.jobs_waiting} printing / waiting for printer` : "";
}
function renderQueueSheets() {
  const prods = sheetProducts(), q = S.queue; if (!q) return;
  const withPieces = Object.keys(prods).filter((k) => bucketOf(k)?.pending);
  const key = withPieces.map(sheetState).join("~");
  const box = $("#queueSheets");
  if (box.dataset.key === key || box._want === key) return;
  box._want = key;
  M.swap(box, withPieces.length ? withPieces.map((k) => `<div class="sheet-group"><h3>${esc(prods[k].label)} <span class="muted small">· ${bucketOf(k).pending} piece(s)</span>
      <button class="soft small-btn" data-print-all="${esc(k)}">Print all of this size</button></h3><div class="sheet-row">${sheetCardsHTML(k, { emptyCard: false })}</div></div>`).join("")
    : '<p class="muted">No photos are waiting on a sheet. Press <b>Print</b> on a photo in Live photos to add it.</p>', key);
}
// where the photos of a part-full sheet sit (a setting of the size, or of the mixed sheet)
async function setSheetAlign(pid, align) {
  try {
    if (pid === MIX) await api("/api/settings", { json: { mixed_sheet: { align } } });
    else {
      const prod = products()[pid]; if (!prod) return;
      await api(`/api/products/${encodeURIComponent(pid)}`, { method: "PUT", json: { ...prod, sheet: { ...prod.sheet, align } } });
    }
    await refreshState();
    toast(`Photos now sit at the ${align} of part-full sheets`, "info");
  } catch (err) { toast(err.message); }
}
/* after "Print": say what really happens, so a sheet never silently waits */
function sentToast(q) {
  const ps = (q && q.printers) || [];
  const ready = ps.filter((p) => !p.paused);
  if (!ps.length || !ready.length) { toast("The sheet is waiting: every printer is paused. Press Resume on Print queue.", "error"); return; }
  const asleep = ready.filter((p) => !p.ok);
  if (asleep.length === ready.length) toast(`Sent. Windows says: ${asleep[0].text || "printer not ready"}. It prints as soon as the printer is ready.`, "info");
  else toast("Sheet sent to the printer", "info");
}
async function sheetClick(e) {
  const tab = e.target.closest("[data-prod]");
  if (tab) { S.sheetProd = tab.dataset.prod; renderSheet(); return; }
  const all = e.target.closest("[data-print-all]");
  if (all) {
    try {
      const q = await api("/api/queue/flush", { json: { product: all.dataset.printAll } });
      all.closest(".sheet-group")?.querySelectorAll(".sheet-card").forEach((c, i) => setTimeout(() => M.sheetToPrinter(c), i * 90));
      renderQueue(q); sentToast(q);
    } catch (err) { toast(err.message); }
    return;
  }
  const al = e.target.closest("[data-align-for] [data-align]");
  if (al) { if (!al.classList.contains("on")) setSheetAlign(al.parentElement.dataset.alignFor, al.dataset.align); return; }
  const card = e.target.closest(".sheet-card"); if (!card) return;
  const product = card.dataset.pid, sheet = +card.dataset.sheet;
  try {
    const hit = e.target.closest(".sc-hits [data-i]");
    if (hit && e.target.closest("[data-remove]")) {
      S.scSel = null;
      renderQueue(await api("/api/sheet/remove", { json: { product, index: +hit.dataset.i } })); toast("Taken off the sheet; the photo is back in Waiting", "info"); return;
    }
    if (hit) {  // pick this piece for the arrows (click again: all pieces)
      if (hit._dragged) { hit._dragged = false; return; }
      const slot = +hit.dataset.slot;
      const same = S.scSel && S.scSel.pid === product && S.scSel.sheet === sheet && S.scSel.slot === slot;
      S.scSel = same ? null : { pid: product, sheet, slot };
      card.querySelectorAll(".sc-hits [data-slot]").forEach((x) => x.classList.toggle("sel", !same && +x.dataset.slot === slot));
      card.querySelector(".sc-move-what").textContent = same ? "Move all" : `Move photo #${hit.dataset.photo}`;
      return;
    }
    const mv = e.target.closest("[data-move]")?.dataset.move;
    if (mv) {
      if (mv === "reset") { S.scSel = null; renderQueue(await api("/api/sheet/reset_places", { json: { product, sheet } })); return; }
      const step = e.shiftKey ? 0.5 : 0.1;  // inches
      const [dx, dy] = { left: [-step, 0], right: [step, 0], up: [0, -step], down: [0, step] }[mv];
      const slot = S.scSel && S.scSel.pid === product && S.scSel.sheet === sheet ? S.scSel.slot : null;
      renderQueue(await api("/api/sheet/nudge", { json: { product, sheet, slot, dx, dy } }));
      return;
    }
    const act = e.target.closest("[data-sheet-act]")?.dataset.sheetAct;
    if (act === "print") { const q = await api("/api/queue/flush", { json: { product, sheet } }); M.sheetToPrinter(card); renderQueue(q); sentToast(q); }
    else if (act === "clear") {
      if (!confirm("Take every photo off this sheet? They go back to Waiting.")) return;
      renderQueue(await api("/api/sheet/clear", { json: { product, sheet } }));
    }
  } catch (err) { toast(err.message); }
}
/* drag a piece anywhere on a waiting sheet: a grid shows while it moves and it snaps
   to the grid, the paper's centre and the other pieces' edges (hold Alt for no snapping) */
function sheetDragStart(e) {
  const hit = e.target.closest(".sc-hits [data-slot]");
  if (!hit || e.button > 0 || e.target.closest("[data-remove]")) return;
  const card = hit.closest(".sheet-card"), img = hit.closest(".sc-img");
  const product = card.dataset.pid, sheet = +card.dataset.sheet, slot = +hit.dataset.slot;
  const prod = sheetProducts()[product]; const part = bucketOf(product)?.plan?.[sheet];
  if (!prod || !part) return;
  const [sw, sh] = prod.sheet_in, box = part.boxes[slot];
  const r = img.getBoundingClientRect(), k = r.width / sw;  // screen px per inch
  const others = part.boxes.filter((_, i) => i !== slot);
  const d = { x0: e.clientX, y0: e.clientY, bx: box[0], by: box[1], w: box[2], h: box[3], moved: false, x: box[0], y: box[1] };
  hit.setPointerCapture(e.pointerId);
  const grid = 0.25, snapIn = 8 / k;  // snap within 8 screen pixels
  const snap = (v, size, lines) => {
    let best = v, gap = snapIn;
    for (const L of lines) for (const edge of [0, size, size / 2]) { const g = Math.abs(v + edge - L); if (g < gap) { gap = g; best = L - edge; } }
    return [best, gap < snapIn ? best : null];
  };
  const move = (ev) => {
    const dx = (ev.clientX - d.x0) / k, dy = (ev.clientY - d.y0) / k;
    if (!d.moved && Math.hypot(ev.clientX - d.x0, ev.clientY - d.y0) < 4) return;
    if (!d.moved) {
      d.moved = true; img.classList.add("placing"); hit.classList.add("dragging");
      img.style.setProperty("--gx", `${(grid / sw) * 100}%`); img.style.setProperty("--gy", `${(grid / sh) * 100}%`);
      const ph = S.photos.get(+hit.dataset.photo);
      hit.style.backgroundImage = ph ? `url(/media/thumb/${ph.id}?v=${ph._v || 0})` : "";
      d.mask = document.createElement("div"); d.mask.className = "sc-mask";
      Object.assign(d.mask.style, { left: hit.style.left, top: hit.style.top, width: hit.style.width, height: hit.style.height });
      img.appendChild(d.mask);
      d.guides = document.createElement("div"); d.guides.className = "sc-guides"; img.appendChild(d.guides);
    }
    let x = Math.max(0, Math.min(sw - d.w, d.bx + dx)), y = Math.max(0, Math.min(sh - d.h, d.by + dy));
    let gxLine = null, gyLine = null;
    if (!ev.altKey) {
      const xs = [0, sw, sw / 2, ...others.flatMap((o) => [o[0], o[0] + o[2]])];
      const ys = [0, sh, sh / 2, ...others.flatMap((o) => [o[1], o[1] + o[3]])];
      const [sx, lx] = snap(x, d.w, xs), [sy, ly] = snap(y, d.h, ys);
      if (lx !== null) { x = sx; gxLine = xs.find((L) => [0, d.w, d.w / 2].some((e2) => Math.abs(x + e2 - L) < 1e-6)); }
      else x = Math.round(x / grid) * grid;
      if (ly !== null) { y = sy; gyLine = ys.find((L) => [0, d.h, d.h / 2].some((e2) => Math.abs(y + e2 - L) < 1e-6)); }
      else y = Math.round(y / grid) * grid;
      x = Math.max(0, Math.min(sw - d.w, x)); y = Math.max(0, Math.min(sh - d.h, y));
    }
    d.x = x; d.y = y;
    hit.style.left = `${(x / sw) * 100}%`; hit.style.top = `${(y / sh) * 100}%`;
    const hitsOver = others.some((o) => x < o[0] + o[2] - 1e-3 && o[0] < x + d.w - 1e-3 && y < o[1] + o[3] - 1e-3 && o[1] < y + d.h - 1e-3);
    hit.classList.toggle("bad", hitsOver);
    d.guides.innerHTML = (gxLine != null ? `<i class="v" style="left:${(gxLine / sw) * 100}%"></i>` : "") + (gyLine != null ? `<i class="h" style="top:${(gyLine / sh) * 100}%"></i>` : "");
  };
  const up = async () => {
    hit.removeEventListener("pointermove", move); hit.removeEventListener("pointerup", up); hit.removeEventListener("pointercancel", up);
    if (!d.moved) return;
    hit._dragged = true; setTimeout(() => { hit._dragged = false; }, 400);
    S.scSel = { pid: product, sheet, slot };
    try { renderQueue(await api("/api/sheet/move", { json: { product, sheet, slot, x: d.x, y: d.y } })); }
    catch (err) { toast(err.message); }
    finally { img.classList.remove("placing"); d.mask?.remove(); d.guides?.remove(); hit.classList.remove("dragging", "bad"); }
  };
  hit.addEventListener("pointermove", move); hit.addEventListener("pointerup", up); hit.addEventListener("pointercancel", up);
}
$("#sheetPanel").addEventListener("pointerdown", sheetDragStart);
$("#queueSheets").addEventListener("pointerdown", sheetDragStart);
$("#sheetPanel").addEventListener("click", sheetClick);
$("#queueSheets").addEventListener("click", sheetClick);
$("#timerToggle").onchange = (e) => saveSettings({ print: { batch_timer: e.target.checked } },
  e.target.checked ? "Part-full sheets print by themselves after the timer" : "Timer off: sheets wait for you");
$("#fullToggle").onchange = (e) => saveSettings({ print: { auto_print_full: e.target.checked } },
  e.target.checked ? "Full sheets now print by themselves" : "Full sheets now wait until you press Print");
$("#timerSec").onchange = (e) => { const v = Math.max(3, Math.min(600, parseInt(e.target.value) || 15)); saveSettings({ print: { batch_wait_sec: v } }, `Timer: ${v} s`); };

/* ---------- open the hot folder on this laptop ---------- */
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-open-folder]"); if (!b) return;
  try {
    const r = await api("/api/open_folder", { json: { which: b.dataset.openFolder } });
    toast(r.ok ? `Opened ${r.path} on the laptop. Paste photos there and they appear in Live photos.` : `Open this folder on the laptop: ${r.path}`, "info");
  } catch (err) { toast(err.message); }
});
$("#hotCopy").onclick = async () => {
  const path = S.state?.hot_folders?.[0] || "";
  try { await navigator.clipboard.writeText(path); toast("Folder path copied", "info"); }
  catch { prompt("Copy the hot folder path:", path); }
};

/* ---------- viewer & modals ---------- */
function view(src) { const m = $("#viewer"); $("img", m).src = src; m.classList.add("open"); }
$("#viewer").addEventListener("click", () => $("#viewer").classList.remove("open"));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    const open = $$(".modal.open");
    if (open.length) { open.forEach((m) => m.classList.remove("open")); return; }
    if (S.sel.size) { S.sel.clear(); renderSel(); }
    return;
  }
  if (S.page !== "live" || $$(".modal.open").length || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest("input, select, textarea")) return;
  const k = e.key, ids = visibleIds();
  const cur = S.focus != null && ids.includes(S.focus) ? S.focus : null;
  const target = cur ?? ids[0];
  const move = (d) => { const i = cur == null ? 0 : Math.max(0, Math.min(ids.length - 1, ids.indexOf(cur) + d)); if (ids[i] != null) setFocus(ids[i]); };
  const cols = () => { const first = S.cards.get(ids[0]); return Math.max(1, ids.filter((id) => S.cards.get(id).offsetTop === first?.offsetTop).length); };
  let done = true;
  if (k === "ArrowRight") move(1); else if (k === "ArrowLeft") move(-1);
  else if (k === "ArrowDown") move(cols()); else if (k === "ArrowUp") move(-cols());
  else if (k === " ") { if (target != null) { setFocus(target); toggleSel(target, e.shiftKey); } }
  else if (k === "p" || k === "P") {
    if (S.sel.size) bulk("print", { copies: S.bulkCopies });
    else if (target != null) printPhoto(target).catch((err) => toast(err.message));
  }
  else if (k === "e" || k === "E") { if (S.sel.size > 1) openEditor({ ids: [...S.sel] }); else if (target != null) openEditor({ p: S.photos.get(target) }); }
  else if ((k === "s" || k === "S") && !e.ctrlKey && !e.metaKey && target != null) openPhotoStudio(target);
  else if ((k === "z" || k === "Z") && target != null) openEyeCheck(target);
  else if (k === "x" || k === "X" || k === "Delete") {
    if (S.sel.size) bulk("reject"); else if (target != null) api(`/api/photos/${target}/reject`, { json: {} }).then(() => move(1)).catch((err) => toast(err.message));
  }
  else if (k === "a" || k === "A") selectWaiting();
  else if (k === "f" || k === "F") api("/api/queue/flush", { json: { product: currentSheetProduct() } }).then(renderQueue).catch((err) => toast(err.message));
  else if (k === "?") $("#keysModal").classList.add("open");
  else if (/^[1-9]$/.test(k)) {
    if (S.sel.size) { S.bulkCopies = +k; renderSel(); }
    else if (target != null) { S.copies[target] = +k; const c = S.cards.get(target); if (c) $(".stepper span", c).textContent = k; setFocus(target); }
  }
  else if (k === "+" || k === "=" || k === "-") {
    const d = k === "-" ? -1 : 1;
    if (S.sel.size) { S.bulkCopies = Math.max(1, Math.min(50, S.bulkCopies + d)); renderSel(); }
    else if (target != null) { S.copies[target] = Math.max(1, Math.min(50, copiesOf(target) + d)); const c = S.cards.get(target); if (c) $(".stepper span", c).textContent = S.copies[target]; }
  }
  else done = false;
  if (done) e.preventDefault();
});
$$("[data-close]").forEach((b) => b.addEventListener("click", () => b.closest(".modal").classList.remove("open")));

/* ---------- header, KPIs, queue ---------- */
function renderHeader() {
  const st = S.state; if (!st) return;
  $("#eventName").textContent = st.event?.name || "";
  $("#version").textContent = "v" + st.version;
  $$("#modeSeg button").forEach((b) => b.classList.toggle("on", b.dataset.mode === st.mode));
  const sel = $("#productSel");
  const html = Object.entries(st.products).map(([k, v]) => `<option value="${esc(k)}" ${k === st.active_product ? "selected" : ""}>${esc(v.label)}</option>`).join("");
  if (sel.dataset.html !== html) { sel.innerHTML = html; sel.dataset.html = html; }
  sel.value = st.active_product;
  $("#lockBtn").hidden = !st.pin;
  renderUpdate(st.update);
}
function renderLiveKpis() {
  const st = S.state; if (!st) return;
  const s = st.stats, r = st.report;
  const waiting = [...S.photos.values()].filter((p) => p.status === "ready").length;
  const sec = (v) => (v ? `${v.toFixed(1)} s` : "–");
  $("#liveKpis").innerHTML =
    kpi("g1", "cam", "Photos received", num(s.received), `${num(st.devices?.length || 0)} phone(s) / camera(s)`) +
    kpi("g2", "clock", st.mode === "approve" ? "Waiting for you" : "Waiting to print", num(waiting + (st.queue?.buckets || []).reduce((n, b) => n + b.pending, 0)), `arrive → ready ${sec(s.avg_process_sec)}`) +
    kpi("g3", "print", "Pieces printed", num(r.pieces), `${num(r.sheets)} sheet(s) · arrive → printed ${sec(s.avg_to_print_sec)}`) +
    kpi("g4", "coin", "Amount", esc(money(r.amount)), r.products.some((p) => p.price) ? "" : "Set prices in Sizes &amp; sheets");
  M.countAll($("#liveKpis"), "live");
}
function renderQueue(q) {
  if (q) { S.queue = q; S.queueAt = Date.now(); }
  q = S.queue; if (!q) return;
  if (S.page === "queue") renderQueueSheets();
  if (S.page === "live") renderSheet();
  $("#flushBtn").disabled = !(q.buckets || []).length;
  $("#pauseBtn").textContent = q.paused ? "Resume" : "Pause";
  $("#pauseBanner").hidden = !q.paused;
  $("#pauseReason").textContent = q.pause_reason || "Printing paused";
  $("#navQueue").textContent = q.jobs_waiting ? q.jobs_waiting : "";
  renderPrinters(q);
}
function printerClass(q, p) { return q.backend === "folder" ? "warn" : p.paused || !p.ok ? "bad" : "ok"; }
function renderPrinters(q) {
  const key = JSON.stringify([q.printers, q.backend, q.jobs_waiting, S.page]);
  if (key === S.printersKey) return;
  S.printersKey = key;
  $("#printerChips").innerHTML = (q.printers || []).map((p, i) => {
    const what = p.paused ? `Paused: ${p.reason}` : p.text || p.label;
    return `<span class="chip ${p.paused ? "paused" : ""}" data-i="${i}" title="${esc(what)}\nClick to ${p.paused ? "resume" : "pause"} this printer">` +
      `<span class="dot ${printerClass(q, p)}"></span>${esc(p.label)}${p.busy_job ? ` <span class="busy">sheet ${p.busy_job}</span>` : ""}${p.paused ? " · PAUSED" : ""}</span>`;
  }).join("") + (q.backend === "folder" ? '<span class="chip" title="print.backend is folder, or pywin32 is missing"><span class="dot warn"></span>Save-only</span>' : "");
  if (S.page === "queue") renderQueuePage();
}
async function togglePrinter(p) {
  try { renderQueue(await api(`/api/printer/${p.paused ? "resume" : "pause"}`, { json: { name: p.name } })); } catch (err) { toast(err.message); }
}
$("#printerChips").addEventListener("click", (e) => { const c = e.target.closest("[data-i]"); if (c) togglePrinter(S.queue.printers[+c.dataset.i]); });
setInterval(() => { try { renderQueue(); } catch (e) { console.error(e); } }, 500);
$("#flushBtn").onclick = () => api("/api/queue/flush", { json: {} }).then(renderQueue).catch((e) => toast(e.message));
$("#pauseBtn").onclick = () => api(`/api/queue/${S.queue?.paused ? "resume" : "pause"}`, { json: {} }).then(renderQueue).catch((e) => toast(e.message));
$("#resumeBtn").onclick = () => api("/api/queue/resume", { json: {} }).then(renderQueue).catch((e) => toast(e.message));
$("#modeSeg").onclick = (e) => { const b = e.target.closest("button"); if (b) saveSettings({ print: { mode: b.dataset.mode } }, `Mode: ${b.textContent}`); };
$("#productSel").onchange = (e) => saveSettings({ active_product: e.target.value }, "New photos will be made as " + e.target.selectedOptions[0].textContent);

/* ---------- print queue page ---------- */
function renderQueuePage() {
  const q = S.queue; if (!q) return;
  $("#printerCards").innerHTML = (q.printers || []).map((p, i) => {
    const cls = printerClass(q, p);
    const status = q.backend === "folder" ? "Save-only: sheets are saved, not printed" : p.paused ? `Paused: ${p.reason || ""}` : p.busy_job ? `Printing sheet ${p.busy_job}` : p.ok ? "Ready" : p.text || "Problem";
    return `<div class="pcard ${cls}"><div class="top">${ICON.print}<div class="grow"><b>${esc(p.label)}</b><div class="muted small">${esc(p.name || "Windows default printer")}</div></div></div>
      <span class="status-pill ${cls}">${cls === "ok" ? "●" : "▲"} ${esc(status)}</span>
      <div class="muted small">${num((S.state?.report?.printers || []).find((x) => x.printer === (p.name || p.label) || x.printer === p.label)?.sheets || 0)} sheet(s) printed this event</div>
      <button class="${p.paused ? "primary" : "soft"}" data-pi="${i}">${p.paused ? "Resume this printer" : "Pause this printer"}</button></div>`;
  }).join("");
  renderQueueSheets();
  const pc = S.settings?.config?.print;
  $("#batchInfo").textContent = !pc ? "" : (pc.auto_print_full ? "Full sheets print by themselves. " : "Full sheets wait for Print. ")
    + (pc.batch_timer ? `Part-full sheets print after ${pc.batch_wait_sec}s.` : "Part-full sheets wait for Print.");
  renderJobs();
}
$("#printerCards").onclick = (e) => { const b = e.target.closest("[data-pi]"); if (b) togglePrinter(S.queue.printers[+b.dataset.pi]); };
function renderJobs() {
  const jobs = [...S.jobs.values()].sort((a, b) => b.id - a.id).slice(0, 30);
  $("#jobsClear").hidden = !jobs.some((j) => j.status === "done" || j.status === "cancelled");
  if (!jobs.length) { $("#jobs").innerHTML = '<p class="muted">No sheets printed yet.</p>'; return; }
  const label = { pending: "Waiting", printing: "Printing…", done: "Printed", error: "Failed", cancelled: "Cancelled" };
  const cls = { done: "ok", error: "bad", pending: "warn", printing: "warn", cancelled: "" };
  $("#jobs").innerHTML = jobs.map((j) => `
    <div class="job" data-id="${j.id}">
      ${j.sheet_path ? `<img src="/media/sheet/${j.id}" data-act="view" alt="">` : '<span style="width:54px"></span>'}
      <span class="grow"><b>Sheet ${j.id}</b>${j.reprint_of ? ` <span class="again-pill" title="Printed again from sheet ${j.reprint_of}; not counted again in Sales">again · ${j.reprint_of}</span>` : ""} <span class="muted">· ${j.photo_ids.length} piece(s) · ${esc(j.product === MIX ? "Mixed sheet" : products()[j.product]?.label || j.product || "")}</span><br>
        <span class="small ${j.status === "error" ? "problem" : "muted"}">${j.status === "error" ? esc(j.error || "") : clock(j.finished || j.created)}${j.printer ? " · " + esc(j.printer) : ""}</span></span>
      <span class="status-pill ${cls[j.status] || ""}">${label[j.status] || j.status}</span>
      ${j.sheet_path ? `<a class="btn soft pdf-btn" href="/api/jobs/${j.id}/sheet.pdf" download title="Download this sheet as a PDF (real paper size, full quality)">⬇ PDF</a>` : ""}
      ${["done", "cancelled"].includes(j.status) ? '<button data-act="reprint" class="soft" title="Print this sheet again, exactly the same (not counted again in Sales)">⟳ Reprint</button>' : ""}
      ${j.status === "error" ? '<button data-act="retry" class="primary">Retry</button>' : ""}${j.status === "error" || j.status === "pending" ? '<button data-act="cancel" class="soft">Cancel</button>' : ""}
      ${["done", "cancelled", "error"].includes(j.status) ? '<button data-act="delete" class="ghost del-btn" title="Delete this sheet from the list (its picture and PDF are removed; sales stay)">🗑</button>' : ""}
    </div>`).join("");
}
$("#jobsClear").onclick = async () => {
  if (!confirm("Delete every printed and cancelled sheet from this list?\n\nTheir pictures and PDFs are removed from the laptop. Photos stay, and the Sales totals do not change.")) return;
  try {
    const r = await api("/api/jobs/delete_all", { json: {} });
    for (const [id, j] of S.jobs) if (j.status === "done" || j.status === "cancelled") S.jobs.delete(id);
    renderJobs(); toast(`${r.count} sheet(s) deleted`, "info");
  } catch (err) { toast(err.message); }
};
$("#jobs").addEventListener("click", async (e) => {
  const t = e.target.closest("[data-act]"); if (!t) return;
  const id = t.closest(".job").dataset.id;
  if (t.dataset.act === "view") return view(`/media/sheet/${id}?${Date.now()}`);
  if (t.dataset.act === "delete") {
    if (!confirm(`Delete sheet ${id} from the list?\n\nIts picture and PDF are removed. The photos stay, and Sales still count it.`)) return;
    const row = t.closest(".job");
    try {
      await api(`/api/jobs/${id}/delete`, { json: {} });
      S.jobs.delete(+id);
      if (row) { M.out(row); setTimeout(renderJobs, 280); } else renderJobs();
    } catch (err) { toast(err.message); }
    return;
  }
  if (t.dataset.act === "reprint") {
    try {
      t.disabled = true;
      const r = await api(`/api/jobs/${id}/reprint`, { json: {} });
      M.sheetToPrinter?.(t.closest(".job"));
      toast(`Sheet ${id} is printing again (new sheet ${r.id})`, "info");
    } catch (err) { toast(err.message); } finally { t.disabled = false; }
    return;
  }
  try { await api(`/api/jobs/${id}/${t.dataset.act}`, { json: {} }); } catch (err) { toast(err.message); }
});

/* ---------- photo editor: colour + crop ---------- */
const NEUTRAL = { preset: "none", auto: 0, brightness: 1, contrast: 1, saturation: 1, sharpness: 1, warmth: 0, blur: 0, skin: 0, tint: "#c9a45c" };
const SLIDERS = ["auto", "brightness", "contrast", "saturation", "warmth", "sharpness", "skin", "blur"];
const TINTS = ["#c9a45c", "#d4708f", "#6c8ebf", "#7a9e7e", "#9b7bc8", "#c77d4f"];
const sliderText = (k, v) => k === "warmth" || k === "skin" || k === "blur" ? String(Math.round(v)) : `${Math.round(v * 100)}%`;
const ED = { mode: "photo", p: null, ids: [], scope: null, look: { ...NEUTRAL }, tab: "look", copies: 1, cropDirty: false, crop: undefined, timer: 0 };
function defaultLook() { return { ...NEUTRAL, ...(S.settings?.config?.adjust || {}) }; }
function lookText(a) {
  a = { ...NEUTRAL, ...(a || {}) };
  const bits = [LOOK_NAME[a.preset] || a.preset];
  if (a.auto === true || a.auto >= 0.995) bits.push("Auto fix"); else if (a.auto > 0) bits.push(`Auto fix ${Math.round(a.auto * 100)}%`);
  if (a.skin) bits.push(`Skin brighten ${a.skin}`);
  if (a.blur) bits.push(`Background blur ${a.blur}`);
  const pct = (v) => `${v > 1 ? "+" : ""}${Math.round((v - 1) * 100)}%`;
  if (Math.abs(a.brightness - 1) > 0.005) bits.push("Brightness " + pct(a.brightness));
  if (Math.abs(a.contrast - 1) > 0.005) bits.push("Contrast " + pct(a.contrast));
  if (Math.abs(a.saturation - 1) > 0.005) bits.push("Colour " + pct(a.saturation));
  if (a.warmth) bits.push(`Warmth ${a.warmth > 0 ? "+" : ""}${a.warmth}`);
  if (Math.abs(a.sharpness - 1) > 0.005) bits.push("Sharpness " + pct(a.sharpness));
  return bits;
}
function editorPhoto() {
  if (ED.p) return ED.p;
  const pick = ED.ids.length ? ED.ids.map((id) => S.photos.get(id)) : [...S.photos.values()].filter((p) => ED.scope ? ["ready", "error", "queued"].includes(p.status) : true);
  return pick.filter((p) => p && p.orig_path).sort((a, b) => b.id - a.id)[0] || [...S.photos.values()].filter((p) => p.orig_path).sort((a, b) => b.id - a.id)[0] || null;
}
function openEditor({ p = null, ids = [], scope = null, mode = null, tab = "look" } = {}) {
  ED.mode = mode || (p ? "photo" : "bulk"); ED.p = p; ED.ids = ids; ED.scope = scope;
  ED.lookDirty = false; ED.designDirty = false; ED.nameDirty = false;
  ED.design = p ? (p.design || "") : undefined; ED.texts = p ? { ...(p.texts || {}) } : {}; ED.name = p ? (p.name || "") : "";
  ED.look = ED.mode === "photo" && p.adjust ? { ...NEUTRAL, ...p.adjust } : defaultLook();
  ED.copies = (p && copiesOf(p.id)) || S.bulkCopies || 1; ED.cropDirty = false; ED.crop = undefined; C.p = null;
  const n = ids.length;
  $("#edTitleBar").textContent = ED.mode === "photo" ? `Edit photo #${p.id}` : ED.mode === "default" ? "Default look for new photos"
    : scope ? "Colour for all photos not printed yet" : `Colour for ${n} photo${n === 1 ? "" : "s"}`;
  $("#edTabs").hidden = ED.mode === "default";
  $('#edTabs [data-tab="crop"]').hidden = ED.mode !== "photo";
  $("#edDefaultWrap").hidden = ED.mode === "default";
  $("#edDefault").checked = false;
  $("#edCopiesWrap").hidden = ED.mode === "default";
  $("#edPrint").hidden = ED.mode === "default";
  $("#edPrint").textContent = ED.mode === "photo" ? "Save & add to sheet" : "Save & add all to sheet";
  $("#edSave").textContent = ED.mode === "default" ? "Save default look" : "Save";
  $("#lookEvent").hidden = ED.mode === "default";
  $("#edCopies").textContent = ED.copies;
  const ph = editorPhoto();
  ED.preview = ph;
  edTab(ED.mode === "default" ? "look" : tab);
  $("#filters").innerHTML = Object.keys(LOOK_NAME).map((k) => `<button data-preset="${k}">${ph ? `<img loading="lazy" src="/api/photos/${ph.id}/look.jpg?size=170&adj=${encodeURIComponent(JSON.stringify({ ...NEUTRAL, preset: k, tint: ED.look.tint || NEUTRAL.tint }))}" alt="">` : "<img alt=''>"}${LOOK_NAME[k]}</button>`).join("");
  fillLook();
  $("#photoEditor").classList.add("open");
}
function fillLook() {
  if (ED.look.auto === true) ED.look.auto = 1; else if (!ED.look.auto) ED.look.auto = 0;
  for (const k of SLIDERS) { const el = $("#l_" + k); el.value = ED.look[k]; $("b", el.parentElement).textContent = sliderText(k, +ED.look[k]); }
  $("#tintRow").hidden = ED.look.preset !== "tint";
  $("#l_tint").value = ED.look.tint || NEUTRAL.tint;
  $("#tintSwatches").innerHTML = TINTS.map((c) => `<button data-tint="${c}" style="--c:${c}" class="${c === ED.look.tint ? "on" : ""}" title="${c}"></button>`).join("");
  aiNote();
  $$("#filters button").forEach((b) => b.classList.toggle("on", b.dataset.preset === ED.look.preset));
  lookPreview();
}
// the photo editor preview shows colour and design together
function lookURL(ph, look, size) {
  let u = `/api/photos/${ph.id}/look.jpg?size=${size}&adj=${encodeURIComponent(JSON.stringify(look))}`;
  if (ED.mode !== "default" && (ED.mode === "photo" || ED.designDirty)) u += `&design=${encodeURIComponent(ED.design ?? "")}&texts=${encodeURIComponent(JSON.stringify(ED.texts || {}))}`;
  if (ED.mode === "photo" || ED.nameDirty) u += `&name=${encodeURIComponent(ED.name || "")}`;
  return u;
}
function lookPreview(neutral = false) {
  clearTimeout(ED.timer);
  const ph = ED.preview; const img = $("#lookImg");
  if (!ph) { img.removeAttribute("src"); img.alt = "No photo yet to preview: the look is saved for the next photos."; return; }
  ED.timer = setTimeout(() => {
    $("#lookSpin").hidden = false;
    const src = lookURL(ph, neutral ? NEUTRAL : ED.look, 760);
    const pre = new Image();
    pre.onload = pre.onerror = () => { $("#lookSpin").hidden = true; img.src = src; };
    pre.src = src;
  }, neutral ? 0 : 160);
}
$("#photoEditor").addEventListener("input", (e) => {
  const id = e.target.id || "";
  if (id === "l_tint") { ED.look.tint = e.target.value; ED.look.preset = "tint"; ED.lookDirty = true; $$("#filters button").forEach((b) => b.classList.toggle("on", b.dataset.preset === "tint")); lookPreview(); }
  else if (id.startsWith("l_")) {
    const k = id.slice(2); ED.look[k] = +e.target.value; ED.lookDirty = true;
    $("b", e.target.parentElement).textContent = sliderText(k, ED.look[k]);
    lookPreview();
  }
  else if (id === "ed_name") { ED.name = e.target.value; ED.nameDirty = true; desPreview(); }
  else if (e.target.dataset.edText) { ED.texts[e.target.dataset.edText] = e.target.value; ED.designDirty = true; desPreview(); }
});
$("#filters").onclick = (e) => { const b = e.target.closest("[data-preset]"); if (b) { ED.look.preset = b.dataset.preset; ED.lookDirty = true; fillLook(); } };
$("#tintSwatches").onclick = (e) => { const b = e.target.closest("[data-tint]"); if (b) { e.preventDefault(); ED.look.tint = b.dataset.tint; ED.look.preset = "tint"; ED.lookDirty = true; fillLook(); } };
$("#edEyes").onclick = () => { const ph = ED.p || ED.preview; if (ph) openEyeCheck(ph.id); };
$("#lookReset").onclick = () => { ED.look = { ...NEUTRAL }; ED.lookDirty = true; fillLook(); };
$("#lookEvent").onclick = () => saveEditor(false, true);
(() => {
  const b = $("#compareBtn");
  const on = (e) => { e.preventDefault(); lookPreview(true); }, off = () => lookPreview();
  b.addEventListener("pointerdown", on); b.addEventListener("pointerup", off); b.addEventListener("pointerleave", off);
})();
$("#edTabs").onclick = (e) => { const b = e.target.closest("[data-tab]"); if (b) edTab(b.dataset.tab); };
function edTab(t) {
  ED.tab = t;
  $$("#edTabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
  $("#edLook").hidden = t !== "look"; $("#edCrop").hidden = t !== "crop"; $("#edDesign").hidden = t !== "design";
  if (t === "crop" && ED.p && C.p !== ED.p) loadDesigns().then(() => openCrop(ED.p)).catch(() => openCrop(ED.p));
  if (t === "crop" && ED.p && ED.designDirty) toast("Save the new design first: the crop follows the design's photo window.", "info");
  if (t === "design") renderEdDesign();
  if (t === "look") lookPreview();
}
async function renderEdDesign() {
  await loadDesigns();
  const ph = ED.preview, prodId = ph?.product || S.settings?.config?.active_product, prod = products()[prodId] || {};
  const ratio = prod.size_in ? prod.size_in[0] / prod.size_in[1] : 1;
  const opt = (id, label, img) => `<button data-des="${esc(id)}" class="${(ED.design ?? null) === id ? "on" : ""}"><span class="ed-dimg" style="aspect-ratio:${ratio}">${img}</span><span>${esc(label)}</span></button>`;
  const defImg = prod.design ? `<img loading="lazy" src="${thumbURL(prod.design, prodId, 200)}" alt="">` : "<i>Photo only</i>";
  $("#edDesigns").innerHTML = (ED.mode === "bulk" ? `<p class="muted small ed-dhint">${ED.designDirty ? "" : "Each photo keeps its own design until you pick one here."}</p>` : "")
    + opt("", `Size default: ${prod.design ? designName(prod.design) : "none"}`, defImg) + opt("none", "No design", "<i>Photo only</i>")
    + DZ.cat.designs.map((d) => opt(d.id, d.name, `<img loading="lazy" src="${thumbURL(d.id, prodId, 200)}" alt="">`)).join("");
  renderEdFields(); desPreview(0);
}
function renderEdFields() {
  const ph = ED.preview, prod = products()[ph?.product] || {};
  const did = ED.design === undefined ? null : (ED.design || prod.design || "");
  const d = did && did !== "none" ? designById(did) : null;
  const texts = (d?.texts || []).filter((t) => t.editable !== false);
  $("#edFields").innerHTML = (ED.mode === "photo" || d?.texts.some((t) => t.content.includes("{name}"))
    ? `<label class="field"><span>Name <i>printed where a design has {name}</i></span><input id="ed_name" value="${esc(ED.name || "")}" placeholder="${ED.mode === "bulk" ? "Leave empty to keep each photo's name" : "e.g. Kaviya"}"></label>` : "")
    + texts.filter((t) => t.content.trim() !== "{name}").map((t) => `<label class="field"><span>${esc(t.label)}</span><input data-ed-text="${esc(t.id)}" value="${esc(ED.texts[t.id] || "")}" placeholder="${esc(t.content.replace(/[*]/g, "") || t.placeholder)}"></label>`).join("")
    + (d ? `<button class="link" data-goto="designs">Change the design itself on the Designs page →</button>` : "");
}
$("#edDesigns").onclick = (e) => {
  const b = e.target.closest("[data-des]"); if (!b) return;
  ED.design = b.dataset.des; ED.designDirty = true;
  $$("#edDesigns [data-des]").forEach((x) => x.classList.toggle("on", x === b));
  $(".ed-dhint")?.remove();
  renderEdFields(); desPreview(0);
};
function desPreview(delay = 250) {
  if ($("#edDesign").hidden) return;
  clearTimeout(ED.dtimer);
  const ph = ED.preview, img = $("#desImg"); if (!ph) return;
  ED.dtimer = setTimeout(() => {
    $("#desSpin").hidden = false;
    const src = lookURL(ph, ED.mode === "photo" || ED.lookDirty ? ED.look : (ph.adjust ? { ...NEUTRAL, ...ph.adjust } : defaultLook()), 760);
    const pre = new Image();
    pre.onload = pre.onerror = () => { $("#desSpin").hidden = true; img.src = src; };
    pre.src = src;
  }, delay);
}
$("#photoEditor").addEventListener("click", (e) => {
  const b = e.target.closest("[data-ed]"); if (!b) return;
  ED.copies = Math.max(1, Math.min(50, ED.copies + (b.dataset.ed === "plus" ? 1 : -1)));
  $("#edCopies").textContent = ED.copies;
});
async function saveEditor(print, useDefault = false) {
  const look = useDefault ? null : { ...ED.look };
  try {
    if (ED.mode === "default") {
      await saveSettings({ adjust: look }, "Default look saved for new photos");
      $("#photoEditor").classList.remove("open"); if (S.page === "settings") openSettings();
      return;
    }
    const body = { adjust: look, make_default: !useDefault && $("#edDefault").checked, print_copies: print ? ED.copies : 0 };
    if (!useDefault && !ED.lookDirty) { body.keep_look = true; body.make_default = false; }  // only the design changed
    if (ED.mode === "photo" || ED.designDirty) { if (ED.design !== undefined) body.design = ED.design; body.texts = ED.texts; }
    if (ED.mode === "photo" || (ED.nameDirty && ED.name.trim())) body.name = ED.name.trim();
    if (ED.mode === "photo") { body.ids = [ED.p.id]; if (ED.cropDirty) { body.crop = ED.crop; body.rotate = ED.rotate || 0; } S.copies[ED.p.id] = ED.copies; }
    else if (ED.scope) body.scope = ED.scope; else body.ids = ED.ids;
    const r = await api("/api/photos/adjust", { json: body });
    if (print) followProduct(S.photos.get((body.ids || [])[0])?.product);
    $("#photoEditor").classList.remove("open");
    toast(`${useDefault ? "Default look" : ED.designDirty && !ED.lookDirty ? "New design" : "Saved"} for ${r.count} photo(s)${print ? ", adding to the sheet" : ""}`, "info");
    if (ED.mode === "bulk") { S.sel.clear(); renderSel(); }
  } catch (err) { toast(err.message); }
}
$("#edSave").onclick = () => saveEditor(false);
$("#edStudio").onclick = () => {
  const p = ED.p; if (!p) return;
  if ((ED.lookDirty || ED.cropDirty || ED.designDirty) && !confirm("Leave this window without saving? The studio opens the photo as it was saved.")) return;
  $("#photoEditor").classList.remove("open"); openPhotoStudio(p.id);
};
$("#edPrint").onclick = () => saveEditor(true);

/* crop: the frame stays still, the photo moves, zooms and turns under it (like a phone) */
const C = { p: null, iw: 1, ih: 1, rot: 0, z: 1, ux: 0.5, uy: 0.5, aspect: 1, FW: 1, FH: 1, VW: 1, VH: 1 };
function cropAspectFor(imgW, imgH) {
  const prod = products()[C.p.product] || activeProduct(); if (!prod) return 1;
  let [pw, ph] = prod.size_in;
  const did = C.p.design || prod.design, dz = did && did !== "none" ? designById(did) : null;
  if (prod.match_orientation && pw !== ph && (imgW > imgH) !== (pw > ph) && (dz || !prod.template || prod.template_landscape)) [pw, ph] = [ph, pw];
  if (dz) { const [, , bw, bh] = dz.photo.box; return (Math.min(bw, 1) * pw) / (Math.min(bh, 1) * ph); }  // the design's photo window
  const b = +prod.border_in || 0;
  const [, , aw, ah] = prod.photo_area || [0, 0, 1, 1];
  let w = pw * aw, h = ph * ah;
  if (w > 2 * b && h > 2 * b) { w -= 2 * b; h -= 2 * b; }
  const [t, r, bt, l] = prod.frame_in || [0, 0, 0, 0];  // white space per side (polaroid style)
  if (w > l + r && h > t + bt) { w -= l + r; h -= t + bt; }
  return w / h;
}
const rad = (d) => (d * Math.PI) / 180;
const normDeg = (d) => { d = ((((d + 180) % 360) + 360) % 360) - 180; return Math.round(d * 100) / 100; };
function rotDims(deg) {
  const c = Math.abs(Math.cos(rad(deg))), s = Math.abs(Math.sin(rad(deg)));
  return [C.iw * c + C.ih * s, C.iw * s + C.ih * c];
}
function cropLayout() {
  const wrap = $("#cropWrap");
  C.VW = wrap.clientWidth || 1; C.VH = wrap.clientHeight || 1;
  const [RW, RH] = rotDims(C.rot);
  C.aspect = cropAspectFor(Math.round(RW), Math.round(RH));
  const mw = C.VW * 0.84, mh = C.VH * 0.84;
  [C.FW, C.FH] = mw / mh > C.aspect ? [mh * C.aspect, mh] : [mw, mw / C.aspect];
}
// the frame turned back onto the photo: its size in photo pixels at scale 1
function frameOnPhoto() {
  const c = Math.abs(Math.cos(rad(C.rot))), s = Math.abs(Math.sin(rad(C.rot)));
  return [C.FW * c + C.FH * s, C.FW * s + C.FH * c];
}
const coverScale = () => { const [fw, fh] = frameOnPhoto(); return Math.max(fw / C.iw, fh / C.ih); };
const cropScale = () => coverScale() * C.z;
function cropClamp() {
  C.z = Math.max(1, Math.min(8, C.z));
  const sc = cropScale(), [fw, fh] = frameOnPhoto();
  const hx = Math.max(0, (C.iw - fw / sc) / 2) / C.iw, hy = Math.max(0, (C.ih - fh / sc) / 2) / C.ih;
  C.ux = Math.max(0.5 - hx, Math.min(0.5 + hx, C.ux)); C.uy = Math.max(0.5 - hy, Math.min(0.5 + hy, C.uy));
}
// the part that prints: [x, y, w, h] of the turned photo, 0..1
function currentCrop() {
  const [RW, RH] = rotDims(C.rot), sc = cropScale();
  const px = C.ux * C.iw - C.iw / 2, py = C.uy * C.ih - C.ih / 2;
  const co = Math.cos(rad(C.rot)), si = Math.sin(rad(C.rot));
  const qx = px * co - py * si + RW / 2, qy = px * si + py * co + RH / 2;
  const w = Math.min(1, C.FW / sc / RW), h = Math.min(1, C.FH / sc / RH);
  const cl = (v, m) => Math.max(0, Math.min(1 - m, v));
  return [cl(qx / RW - w / 2, w), cl(qy / RH - h / 2, h), w, h].map((v) => Math.round(v * 1e5) / 1e5);
}
function cropFromSaved(crop) {
  const [RW, RH] = rotDims(C.rot);
  const [x, y, w, h] = crop;
  const qx = (x + w / 2) * RW - RW / 2, qy = (y + h / 2) * RH - RH / 2;
  const co = Math.cos(rad(-C.rot)), si = Math.sin(rad(-C.rot));
  C.ux = (qx * co - qy * si + C.iw / 2) / C.iw; C.uy = (qx * si + qy * co + C.ih / 2) / C.ih;
  C.z = C.FW / Math.max(1e-6, w * RW) / coverScale();
}
function openCrop(p) {
  C.p = p;
  const img = $("#cropImg");
  img.onload = () => {
    C.iw = img.naturalWidth || 1; C.ih = img.naturalHeight || 1;
    Object.assign(img.style, { width: C.iw + "px", height: C.ih + "px" });
    C.rot = normDeg(p.rotate || 0); C.z = 1; C.ux = 0.5; C.uy = 0.5;
    const show = () => {
      if (!$("#cropWrap").clientWidth) { requestAnimationFrame(show); return; }
      cropLayout();
      if (p.crop) cropFromSaved(p.crop);
      drawBox(); cropResult(0);
    };
    show();
  };
  img.src = `/media/preview/${p.id}`;
}
function drawBox(changed = false) {
  cropClamp();
  const sc = cropScale();
  $("#cropImg").style.transform = `translate(${C.VW / 2}px, ${C.VH / 2}px) scale(${sc}) rotate(${C.rot}deg) translate(${-C.ux * C.iw}px, ${-C.uy * C.ih}px)`;
  Object.assign($("#cropBox").style, { left: (C.VW - C.FW) / 2 + "px", top: (C.VH - C.FH) / 2 + "px", width: C.FW + "px", height: C.FH + "px" });
  if (document.activeElement !== $("#cropZoom")) $("#cropZoom").value = C.z;
  $("#cropPct").textContent = `${Math.round(100 * C.z)}%`;
  const q = Math.round(C.rot / 90), fine = Math.round((C.rot - q * 90) * 10) / 10;
  if (document.activeElement !== $("#cropRot")) $("#cropRot").value = fine;
  $("#cropDeg").textContent = `${Math.round(C.rot * 10) / 10}°`;
  if (changed) { ED.cropDirty = true; ED.crop = currentCrop(); ED.rotate = C.rot; cropResult(); }
}
// small finished piece with this crop, the photo's colour and its design
function cropResult(delay = 260) {
  clearTimeout(C.rt);
  if (!C.p) return;
  C.rt = setTimeout(() => {
    const crop = ED.cropDirty ? ED.crop : C.p.crop;
    let u = lookURL(C.p, ED.look, 420);
    if (crop) u += `&crop=${encodeURIComponent(JSON.stringify(crop))}`;
    else if (ED.cropDirty) u += "&crop=auto";
    if (ED.cropDirty) u += `&rotate=${C.rot}`;
    const seq = (C.rseq = (C.rseq || 0) + 1);
    $("#cropSpin").hidden = false;
    const pre = new Image();
    pre.onload = () => { if (seq === C.rseq) { $("#cropResult").src = pre.src; $("#cropSpin").hidden = true; } };
    pre.onerror = () => { if (seq === C.rseq) $("#cropSpin").hidden = true; };
    pre.src = u;
  }, delay);
}
function cropZoomTo(z) { C.z = z; drawBox(true); }
function cropTurn(deg, abs = false) {
  C.rot = normDeg(abs ? deg : C.rot + deg);
  const was = C.aspect; cropLayout();
  if (Math.abs(was - C.aspect) > 1e-3) C.z = Math.max(1, C.z);  // frame turned with the photo
  drawBox(true);
}
// move the photo by a distance on the screen (the photo follows the finger)
function cropPan(dx, dy) {
  const sc = cropScale(), co = Math.cos(rad(-C.rot)), si = Math.sin(rad(-C.rot));
  C.ux -= (dx * co - dy * si) / sc / C.iw; C.uy -= (dx * si + dy * co) / sc / C.ih;
  drawBox(true);
}
// arrows move the frame over the photo: "left" shows more of the left side
function cropNudge(dx, dy) { cropPan(-dx * C.FW * 0.08, -dy * C.FH * 0.08); }
$("#cropZoom").oninput = (e) => cropZoomTo(+e.target.value);
$("#cropRot").oninput = (e) => { const q = Math.round(C.rot / 90); cropTurn(q * 90 + +e.target.value, true); };
$("#edCrop").addEventListener("click", (e) => {
  const b = e.target.closest("[data-crop]"); if (!b) return;
  const a = b.dataset.crop;
  if (a === "in") cropZoomTo(C.z * 1.15);
  else if (a === "out") cropZoomTo(C.z / 1.15);
  else if (a === "center") { C.ux = 0.5; C.uy = 0.5; drawBox(true); }
  else if (a === "rotl") cropTurn(-90);
  else if (a === "rotr") cropTurn(90);
  else if (a === "straight") cropTurn(Math.round(C.rot / 90) * 90, true);
  else if (a === "reset") { C.rot = 0; C.z = 1; C.ux = 0.5; C.uy = 0.5; cropLayout(); drawBox(true); }
  else cropNudge(a === "left" ? -1 : a === "right" ? 1 : 0, a === "up" ? -1 : a === "down" ? 1 : 0);
});
document.addEventListener("keydown", (e) => {
  if ($("#edCrop").hidden) return;
  if (!$("#edCrop").closest(".modal")?.classList.contains("open") || e.target.closest("input, select, textarea")) return;
  const k = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
  if (k) { e.preventDefault(); e.stopPropagation(); cropNudge(...k); }
  else if (e.key === "+" || e.key === "=") cropZoomTo(C.z * 1.15);
  else if (e.key === "-") cropZoomTo(C.z / 1.15);
  else if (e.key === "[") cropTurn(-1);
  else if (e.key === "]") cropTurn(1);
  else if (e.key === "r" || e.key === "R") cropTurn(e.shiftKey ? -90 : 90);
}, true);
(() => {
  let drag = null; const wrap = $("#cropWrap");
  const pts = new Map();
  const two = () => { const [a, b] = [...pts.values()]; return { d: Math.hypot(a.x - b.x, a.y - b.y), ang: Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 }; };
  wrap.addEventListener("pointerdown", (e) => {
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    wrap.setPointerCapture(e.pointerId);
    wrap.classList.add("dragging");
    if (pts.size === 2) { const t = two(); drag = { pinch: t, z: C.z, rot: C.rot }; return; }
    drag = { x: e.clientX, y: e.clientY };
  });
  wrap.addEventListener("pointermove", (e) => {
    if (!drag || !pts.has(e.pointerId)) return;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (drag.pinch && pts.size === 2) {  // pinch to zoom, turn two fingers to rotate, move both to pan
      const t = two();
      C.z = drag.z * t.d / Math.max(20, drag.pinch.d);
      const turn = t.ang - drag.pinch.ang;
      if (Math.abs(turn) > 2 || drag.turning) { drag.turning = true; C.rot = normDeg(drag.rot + turn); cropLayout(); }
      const mdx = t.mx - (drag.mx ?? t.mx), mdy = t.my - (drag.my ?? t.my); drag.mx = t.mx; drag.my = t.my;
      cropPan(mdx, mdy);
      return;
    }
    if (drag.pinch) return;
    cropPan(e.clientX - drag.x, e.clientY - drag.y); drag.x = e.clientX; drag.y = e.clientY;
  });
  const end = (e) => { pts.delete(e.pointerId); if (!pts.size) { drag = null; wrap.classList.remove("dragging"); } else if (pts.size === 1) { const [p] = [...pts.values()]; drag = { x: p.x, y: p.y }; } };
  wrap.addEventListener("pointerup", end); wrap.addEventListener("pointercancel", end);
  wrap.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (e.altKey || e.shiftKey) cropTurn(e.deltaY > 0 ? 1 : -1);
    else cropZoomTo(C.z * (e.deltaY > 0 ? 0.94 : 1.06));
  }, { passive: false });
  window.addEventListener("resize", () => { if (C.p && !$("#edCrop").hidden) { cropLayout(); drawBox(); } });
})();
$("#cropAuto").onclick = () => { C.z = 1; C.ux = 0.5; C.uy = 0.5; drawBox(); ED.cropDirty = true; ED.crop = null; ED.rotate = C.rot; cropResult(0); toast("Auto crop (faces kept in the picture) will be used when you save", "info"); };

/* ======================= Products & sheets ======================= */
const UNITS = { in: 1, mm: 25.4, cm: 2.54 };
const QUICK = [[2, 2], [2.5, 2.5], [2, 3], [2.5, 3.5], [3, 3], [3.5, 3.5], [3, 4], [4, 6]];
const E = { pid: null, p: null, isNew: false, dirty: false, unit: localStorage.getItem("ss-unit") || "in", timer: 0, layouts: {} };
const toU = (inch) => { const v = inch * UNITS[E.unit]; return E.unit === "mm" ? +v.toFixed(1) : +v.toFixed(2); };
const fromU = (v) => (parseFloat(v) || 0) / UNITS[E.unit];

// where the photo sits on a piece turned 90° (as the sheet prints it)
const turnWin = ([x, y, w, h]) => [y, 1 - x - w, h, w];
// the border line round one piece, as in imaging.draw_border_lines
function borderSVG(x, y, pw, ph, cb, turned, unit) {
  if (!cb || !cb.enabled) return "";
  let sides = cb.sides || [true, true, true, true], offs = (cb.offset_in || [0, 0, 0, 0]).map(Number);
  if (turned) { sides = [sides[1], sides[2], sides[3], sides[0]]; offs = [offs[1], offs[2], offs[3], offs[0]]; }
  const w = Math.max(unit * 1.4, (+cb.width_mm || 0.25) / 25.4);
  const [t, r, b, l] = offs, x0 = x - l - w / 2, x1 = x + pw + r + w / 2, y0 = y - t - w / 2, y1 = y + ph + b + w / 2;
  const dash = cb.style === "dashed" ? `stroke-dasharray="${w * 4} ${w * 3}"` : cb.style === "dotted" ? `stroke-dasharray="${w} ${w * 1.6}"` : "";
  const ln = (a, b2, c, d2) => `<line x1="${a}" y1="${b2}" x2="${c}" y2="${d2}" stroke="${esc(cb.color || "#7a7a7a")}" stroke-width="${w}" ${dash}/>`;
  return (sides[0] ? ln(x0 - w / 2, y0, x1 + w / 2, y0) : "") + (sides[2] ? ln(x0 - w / 2, y1, x1 + w / 2, y1) : "")
    + (sides[3] ? ln(x0, y0 - w / 2, x0, y1 + w / 2) : "") + (sides[1] ? ln(x1, y0 - w / 2, x1, y1 + w / 2) : "");
}
// the cutting marks of a sheet preview, drawn as they print (edge, corners, outline, dashed)
function cutSVG(list, pw, ph, style, W) {
  if (!style || style === "none" || !list.length) return "";
  const sw = W / 450, c = "#9a9aa3";
  if (style === "edge") {
    const xs = [...new Set(list.flatMap(([x]) => [x, x + pw]))], ys = [...new Set(list.flatMap(([, y]) => [y, y + ph]))];
    const t = Math.min(...list.map(([, y]) => y)), b = Math.max(...list.map(([, y]) => y + ph));
    const l = Math.min(...list.map(([x]) => x)), r = Math.max(...list.map(([x]) => x + pw)), k = 0.1;
    return xs.map((x) => `<line x1="${x}" y1="${Math.max(0, t - k)}" x2="${x}" y2="${t - 0.02}" stroke="${c}" stroke-width="${sw}"/><line x1="${x}" y1="${b + 0.02}" x2="${x}" y2="${b + k}" stroke="${c}" stroke-width="${sw}"/>`).join("")
      + ys.map((y) => `<line x1="${Math.max(0, l - k)}" y1="${y}" x2="${l - 0.02}" y2="${y}" stroke="${c}" stroke-width="${sw}"/><line x1="${r + 0.02}" y1="${y}" x2="${r + k}" y2="${y}" stroke="${c}" stroke-width="${sw}"/>`).join("");
  }
  if (style === "corners") {
    const a = 0.1, o = 0.012;
    return list.map(([x, y]) => [[x, y, -1, -1], [x + pw, y, 1, -1], [x, y + ph, -1, 1], [x + pw, y + ph, 1, 1]].map(([cx, cy, sx, sy]) =>
      `<path d="M${cx + sx * o} ${cy}h${sx * a}M${cx} ${cy + sy * o}v${sy * a}" stroke="${c}" stroke-width="${sw * 1.3}" fill="none"/>`).join("")).join("");
  }
  const dash = style === "dashed" ? `stroke-dasharray="${W / 200} ${W / 200}"` : "";
  return list.map(([x, y]) => `<rect x="${x}" y="${y}" width="${pw}" height="${ph}" fill="none" stroke="${c}" stroke-width="${sw}" ${dash}/>`).join("");
}
function sheetSVG(lay, { mini = false, win = null, part = null, border = null, turned = false, cut = "" } = {}) {
  if (!lay) return "";
  const [W, H] = lay.sheet_in; const [pw, ph] = lay.piece_in;
  const pad = mini ? 0.2 : Math.max(W, H) * 0.04;
  const wv = win ? (lay.rotated ? turnWin(win) : win) : null;
  const framed = wv && (wv[0] > 0.004 || wv[1] > 0.004 || wv[2] < 0.992 || wv[3] < 0.992);
  const piece = (x, y, i, faint = false) => {
    const op = faint ? 0.14 : 0.78 + 0.22 * ((i * 7) % 5) / 4, r = Math.min(pw, ph) * (framed ? 0.02 : 0.06);
    if (!framed) return `<rect x="${x}" y="${y}" width="${pw}" height="${ph}" rx="${r}" fill="url(#pg)" opacity="${op}"/>`;
    return `<rect x="${x}" y="${y}" width="${pw}" height="${ph}" rx="${r}" fill="#fff" stroke="#c9cbd6" stroke-width="${W / 500}" opacity="${faint ? 0.5 : 1}"/>
      <rect x="${x + wv[0] * pw}" y="${y + wv[1] * ph}" width="${wv[2] * pw}" height="${wv[3] * ph}" fill="url(#pg)" opacity="${op}"/>`;
  };
  const bl = (list) => (border && border.enabled ? list.map(([x, y]) => borderSVG(x, y, pw, ph, border, turned, W / 900)).join("")
    : "") + (mini || (border && border.enabled && !border.keep_marks) ? "" : cutSVG(list, pw, ph, cut, W));
  const cells = part
    ? lay.cells.map(([x, y]) => `<rect x="${x}" y="${y}" width="${pw}" height="${ph}" fill="none" stroke="#c9cbd6" stroke-width="${W / 500}" stroke-dasharray="${W / 120} ${W / 160}"/>`).join("")
      + part.cells.map(([x, y], i) => piece(x, y, i)).join("") + bl(part.cells)
    : lay.cells.map(([x, y], i) => piece(x, y, i)).join("") + bl(lay.cells);
  const marg = !mini && lay.margin_in ? `<rect x="${lay.margin_in}" y="${lay.margin_in}" width="${W - 2 * lay.margin_in}" height="${H - 2 * lay.margin_in}" fill="none" stroke="#b9bdd3" stroke-width="${W / 400}" stroke-dasharray="${W / 80} ${W / 120}"/>` : "";
  return `<svg ${mini ? 'class="mini"' : ""} viewBox="${-pad} ${-pad} ${W + 2 * pad} ${H + 2 * pad}" preserveAspectRatio="xMidYMid meet">
    <defs><linearGradient id="pg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#7b5cff"/><stop offset=".6" stop-color="#b444e8"/><stop offset="1" stop-color="#ff5c8a"/></linearGradient></defs>
    <rect x="0" y="0" width="${W}" height="${H}" fill="#fff" stroke="#d6d9e6" stroke-width="${W / 300}"/>${marg}${cells}</svg>`;
}
// one piece: white space, photo and the words line (polaroid style)
function pieceSVG(p, win) {
  const [w, h] = p.size_in; const [x, y, ww, wh] = win || [0, 0, 1, 1];
  const textOn = p.text?.enabled && (p.frame_in?.[2] || 0) > 0;
  const by = (y + wh) * h, bh = h - by;
  const pad = Math.max(w, h) * 0.06;
  return `<svg id="pieceSvg" viewBox="${-pad} ${-pad} ${w + 2 * pad} ${h + 2 * pad}" preserveAspectRatio="xMidYMid meet">
    <defs><linearGradient id="pg2" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#7b5cff"/><stop offset=".6" stop-color="#b444e8"/><stop offset="1" stop-color="#ff5c8a"/></linearGradient></defs>
    <rect x="0" y="0" width="${w}" height="${h}" fill="${esc(p.fit_background || "#fff")}" stroke="#c9cbd6" stroke-width="${Math.max(w, h) / 160}" rx="${Math.min(w, h) * 0.02}"/>
    <rect x="${x * w}" y="${y * h}" width="${ww * w}" height="${wh * h}" fill="url(#pg2)"/>
    ${textOn ? `<rect x="${w * 0.25}" y="${by + bh * 0.42}" width="${w * 0.5}" height="${Math.max(bh * 0.16, h * 0.012)}" rx="${h * 0.01}" fill="#9a9aa3"/>` : ""}</svg>`;
}

async function openProducts() {
  S.settings = await api("/api/settings");
  if (!S.presets.length) S.presets = (await api("/api/sheets")).presets;
  $("#p_preset").innerHTML = S.presets.map((s) => `<option value="${esc(s.name)}">${esc(s.name)} — ${fmtIn(s.w)} × ${fmtIn(s.h)} in (${esc(s.mm)})</option>`).join("") +
    '<option value="Custom">Custom size…</option>';
  $("#p_cur").textContent = `(${S.settings.config.report.currency || ""})`;
  await fillTemplates();
  const prods = products();
  if (!E.pid || (!E.isNew && !prods[E.pid])) selectProduct(S.settings.config.active_product);
  else if (!E.dirty && !E.isNew) selectProduct(E.pid);
  else renderEditor();
  await renderProductList();
}
async function renderProductList() {
  const prods = products(); const active = S.settings.config.active_product;
  await Promise.all(Object.entries(prods).map(async ([k, v]) => {
    const key = JSON.stringify([v.size_in, v.sheet]);
    if (E.layouts[k]?.key !== key) E.layouts[k] = { key, lay: (await api("/api/products/preview", { json: v })).layout };
  }));
  const items = Object.entries(prods).map(([k, v]) => {
    const lay = E.layouts[k]?.lay;
    return `<div class="pitem ${k === E.pid && !E.isNew ? "sel" : ""}" data-pid="${esc(k)}">${sheetSVG(lay, { mini: true })}
      <div class="t"><b>${esc(v.label || k)}</b><span>${esc(sizeText(v.size_in))} · ${v.mix ? "on the mixed sheet" : `${lay?.count ?? "?"} on ${esc(v.sheet.preset === "Custom" ? sizeText(v.sheet.size_in) : v.sheet.preset)}`}</span>
      <div class="muted small">${v.price ? esc(money(v.price)) + " each" : "no price"}</div></div>${k === active ? '<span class="tag">in use</span>' : ""}</div>`;
  });
  if (E.isNew) items.push(`<div class="pitem sel"><div class="t"><b>${esc(E.p.label || "New size")}</b><span>not saved yet</span></div></div>`);
  $("#productList").innerHTML = items.join("");
}
$("#productList").onclick = (e) => {
  const it = e.target.closest("[data-pid]"); if (!it) return;
  if (E.dirty && !confirm("Discard unsaved changes to this product?")) return;
  selectProduct(it.dataset.pid); renderProductList();
};
function selectProduct(pid) {
  E.pid = pid; E.p = clone(products()[pid]); E.isNew = false; E.dirty = false;
  renderEditor();
}
function setUnit(u) {
  if (E.p) readForm();
  E.unit = u; localStorage.setItem("ss-unit", u);
  $$("#unitSeg button").forEach((b) => b.classList.toggle("on", b.dataset.u === u));
  $$("#editor .u").forEach((i) => (i.textContent = `(${u === "in" ? "inch" : u})`));
  if (E.p) renderEditor(true);
}
$("#unitSeg").onclick = (e) => { const b = e.target.closest("button"); if (b) setUnit(b.dataset.u); };

function renderEditor(keepDirty = false) {
  const p = E.p; if (!p) return;
  const sh = p.sheet;
  const set = (id, v) => { const el = $("#" + id); if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? ""; };
  $("#edTitle").textContent = E.isNew ? "New size" : p.label || E.pid;
  $("#edId").textContent = E.isNew ? "" : (E.pid === S.settings.config.active_product ? "Used for new photos" : "");
  set("p_label", p.label); set("p_price", p.price);
  set("p_w", toU(p.size_in[0])); set("p_h", toU(p.size_in[1]));
  set("p_preset", sh.preset || "Custom"); set("p_orient", sh.orientation || "auto");
  set("p_sw", toU(sh.size_in[0])); set("p_sh", toU(sh.size_in[1]));
  set("p_margin", toU(sh.margin_in)); set("p_gap", toU(sh.gap_in));
  const manual = Array.isArray(sh.layout);
  set("p_layout", manual ? "manual" : "auto"); set("p_cols", manual ? sh.layout[0] : ""); set("p_rows", manual ? sh.layout[1] : "");
  set("p_rotate", sh.rotate !== false); set("p_sheetlabel", sh.label); set("p_mix", p.mix);
  set("p_cutstyle", sh.cut_marks ? (sh.cut_style || "edge") : "none");
  $$("#p_align button").forEach((b) => b.classList.toggle("on", b.dataset.al === (sh.align || "top")));
  const cb = { enabled: false, sides: [true, true, true, true], offset_in: [0, 0, 0, 0], width_mm: 0.25, color: "#7a7a7a", style: "solid", ...(p.cut_border || {}) };
  set("p_bl_on", cb.enabled); set("p_bl_w", cb.width_mm); set("p_bl_s", cb.style || "solid"); set("p_bl_c", cb.color || "#7a7a7a");
  ["t", "r", "b", "l"].forEach((k, i) => { set("p_bl_" + k, cb.sides[i] !== false); set("p_bo_" + k, toU(+cb.offset_in[i] || 0)); });
  set("p_bl_marks", cb.keep_marks);
  const fr = p.frame_in || [0, 0, 0, 0];
  set("p_ft", toU(fr[0])); set("p_fr", toU(fr[1])); set("p_fb", toU(fr[2])); set("p_fl", toU(fr[3]));
  set("p_crop", p.crop); set("p_border", toU(p.border_in || 0)); set("p_dpi", p.dpi); set("p_match", p.match_orientation);
  set("p_template", p.template || "");
  set("p_text_on", p.text?.enabled); set("p_text", p.text?.content); set("p_text_size", p.text?.size_pt); set("p_text_color", p.text?.color || "#ffffff");
  $("#quickSizes").innerHTML = QUICK.map(([w, h]) => `<button data-q="${w},${h}" class="${p.size_in[0] == w && p.size_in[1] == h ? "on" : ""}">${w} × ${h}″</button>`).join("");
  $("#p_delete").hidden = E.isNew; $("#p_dup").hidden = E.isNew;
  if (!keepDirty) E.dirty = false;
  formVisibility(); markDirty(E.dirty); preview();
}
function formVisibility() {
  $("#customRow").hidden = $("#p_preset").value !== "Custom";
  $("#manualRow").hidden = $("#p_layout").value !== "manual";
  $("#textRow").hidden = !$("#p_text_on").checked;
  $("#blRow").hidden = !$("#p_bl_on").checked;
  // where this size's cutting marks really come from
  const mix = $("#p_mix").checked, blOff = $("#p_bl_on").checked && !$("#p_bl_marks").checked;
  $("#p_cutstyle").disabled = mix || blOff;
  $("#p_cutnote").innerHTML = blOff ? "Off: the <b>border line</b> below is where you cut. Tick <i>Also print the cutting marks</i> to have both."
    : mix ? `This size prints on the <b>mixed sheet</b>, so its marks come from the mixed sheet (now: <b>${esc(CUT_TXT[mixedCut() || "none"])}</b>). <a href="#" id="p_cutmix">Change them</a>`
    : "";
  $("#p_mixnote").hidden = !mix;
}
const CUT_TXT = { none: "none", edge: "marks in the sheet margin", corners: "marks at every corner", outline: "thin line round each piece", dashed: "dashed line round each piece" };
const mixedCut = () => { const m = S.settings?.config?.mixed_sheet || {}; return m.cut_marks === false ? "" : m.cut_style || "corners"; };
function readForm() {
  const p = E.p; const v = (id) => $("#" + id).value; const c = (id) => $("#" + id).checked;
  p.label = v("p_label").trim(); p.price = parseFloat(v("p_price")) || 0;
  p.size_in = [fromU(v("p_w")), fromU(v("p_h"))].map((x) => +x.toFixed(4));
  const preset = v("p_preset");
  const sp = S.presets.find((s) => s.name === preset);
  p.sheet = { ...p.sheet, preset, orientation: v("p_orient"),
    size_in: sp ? [sp.w, sp.h] : [fromU(v("p_sw")), fromU(v("p_sh"))].map((x) => +x.toFixed(4)),
    margin_in: +fromU(v("p_margin")).toFixed(4), gap_in: +fromU(v("p_gap")).toFixed(4),
    layout: v("p_layout") === "manual" ? [parseInt(v("p_cols")) || 1, parseInt(v("p_rows")) || 1] : "auto",
    rotate: c("p_rotate"), cut_marks: v("p_cutstyle") !== "none", cut_style: v("p_cutstyle") === "none" ? (p.sheet.cut_style || "edge") : v("p_cutstyle"),
    label: c("p_sheetlabel"), align: $("#p_align .on")?.dataset.al || "top" };
  p.frame_in = ["p_ft", "p_fr", "p_fb", "p_fl"].map((id) => +Math.max(0, fromU(v(id))).toFixed(4));
  p.cut_border = { enabled: c("p_bl_on"), sides: ["t", "r", "b", "l"].map((k) => c("p_bl_" + k)),
    offset_in: ["t", "r", "b", "l"].map((k) => +fromU(v("p_bo_" + k)).toFixed(4)),
    width_mm: Math.max(0.05, Math.min(3, parseFloat(v("p_bl_w")) || 0.25)), color: v("p_bl_c") || "#7a7a7a", style: v("p_bl_s") || "solid",
    keep_marks: c("p_bl_marks") };
  p.mix = c("p_mix");
  p.crop = v("p_crop"); p.border_in = +fromU(v("p_border")).toFixed(4); p.dpi = parseInt(v("p_dpi")) || 300; p.match_orientation = c("p_match");
  p.template = v("p_template");
  p.text = { ...(p.text || {}), enabled: c("p_text_on"), content: v("p_text"), size_pt: parseFloat(v("p_text_size")) || 10, color: v("p_text_color") };
  return p;
}
function markDirty(on = true) { E.dirty = on; $("#p_dirty").textContent = on ? "Unsaved changes" : ""; }
$("#editor").addEventListener("input", (e) => {
  if (e.target.closest("#unitSeg") || e.target.type === "file") return;
  if (e.target.id === "p_preset" && e.target.value === "Custom") {
    const sp = S.presets.find((s) => s.name === E.p.sheet.preset);
    if (sp) { $("#p_sw").value = toU(sp.w); $("#p_sh").value = toU(sp.h); }
  }
  formVisibility(); readForm(); markDirty();
  $$("#quickSizes button").forEach((b) => { const [w, h] = b.dataset.q.split(",").map(Number); b.classList.toggle("on", Math.abs(E.p.size_in[0] - w) < 1e-3 && Math.abs(E.p.size_in[1] - h) < 1e-3); });
  clearTimeout(E.timer); E.timer = setTimeout(preview, 160);
});
$("#quickSizes").onclick = (e) => {
  const b = e.target.closest("[data-q]"); if (!b) return;
  const [w, h] = b.dataset.q.split(",").map(Number);
  $("#p_w").value = toU(w); $("#p_h").value = toU(h);
  if (!$("#p_label").value || /^\d/.test($("#p_label").value) || E.isNew) $("#p_label").value = `${w} × ${h} in magnet`;
  $("#p_w").dispatchEvent(new Event("input", { bubbles: true }));
};
$("#p_swap").onclick = () => { const w = $("#p_w").value; $("#p_w").value = $("#p_h").value; $("#p_h").value = w; $("#p_w").dispatchEvent(new Event("input", { bubbles: true })); };
async function preview() {
  if (!E.p) return;
  try {
    const r = await api("/api/products/preview", { json: readForm() });
    const lay = r.layout;
    E.last = r;
    const part = E.pv === "part" && r.example ? r.example : null;
    $("#sheetSvg").outerHTML = sheetSVG(lay || { sheet_in: E.p.sheet.size_in, piece_in: [0, 0], cells: [] }, { win: r.window, part, border: E.p.cut_border, turned: lay?.rotated && E.p.size_in[0] !== E.p.size_in[1], cut: E.p.mix ? mixedCut() : E.p.sheet.cut_marks ? E.p.sheet.cut_style || "edge" : "" }).replace("<svg", '<svg id="sheetSvg"');
    $("#pieceSvg").outerHTML = pieceSVG(E.p, r.window);
    const [wx, wy, ww, wh] = r.window || [0, 0, 1, 1];
    $("#pieceTxt").textContent = `Photo ${toU(ww * E.p.size_in[0])} × ${toU(wh * E.p.size_in[1])} ${E.unit}`;
    $("#pvMode").hidden = !r.example;
    const fsum = (E.p.frame_in || []).reduce((a, b) => a + b, 0);
    $("#frameNote").textContent = fsum ? `The photo is ${toU(ww * E.p.size_in[0])} × ${toU(wh * E.p.size_in[1])} ${E.unit}. Words printed on each piece go in the white space below the photo.` : "";
    $("#pvCount").textContent = lay ? lay.count : "0";
    const sheetName = E.p.sheet.preset === "Custom" ? `${toU(E.p.sheet.size_in[0])} × ${toU(E.p.sheet.size_in[1])} ${E.unit} sheet` : E.p.sheet.preset;
    $("#pvText").textContent = part ? `pieces per ${sheetName} · example with ${part.n}, placed at the ${E.p.sheet.align || "top"}` : `pieces per ${sheetName}`;
    $("#pvDetail").innerHTML = lay && lay.count
      ? `${lay.cols} across × ${lay.rows} down · sheet ${lay.sheet_in[0] > lay.sheet_in[1] ? "landscape" : "portrait"}${lay.rotated ? " · pieces turned" : ""}<br>piece ${toU(lay.piece_in[0])} × ${toU(lay.piece_in[1])} ${E.unit}`
      : "";
    $("#p_problem").textContent = (r.problems || []).join(" ");
    $("#p_save").disabled = $("#p_save_active").disabled = !!(r.problems || []).length;
  } catch (e) { $("#p_problem").textContent = e.message; }
}
function slugFor(label) {
  const base = (label || "product").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 30) || "product";
  let id = /^[a-z0-9]/.test(base) ? base : "p_" + base, n = 2;
  while (products()[id]) id = `${base}_${n++}`;
  return id;
}
async function saveProduct(makeActive) {
  const p = readForm();
  if (!p.label) { $("#p_problem").textContent = "Give the product a name."; return; }
  const pid = E.isNew ? slugFor(p.label) : E.pid;
  try {
    await api(`/api/products/${pid}`, { method: "PUT", json: p });
    if (makeActive) await api("/api/settings", { json: { active_product: pid } });
    E.isNew = false; E.pid = pid; E.dirty = false;
    await refreshState();
    await openProducts();
    toast(makeActive ? `${p.label} saved. New photos use it.` : `${p.label} saved`, "info");
  } catch (e) { $("#p_problem").textContent = e.message; }
}
$("#p_save").onclick = () => saveProduct(false);
$("#p_save_active").onclick = () => saveProduct(true);
$("#p_dup").onclick = () => { readForm(); E.p = clone(E.p); E.p.label = (E.p.label || "") + " copy"; E.isNew = true; renderEditor(); markDirty(); renderProductList(); };
function newBlankSize() {
  const base = clone(products()[S.settings.config.active_product]);
  E.p = { ...base, label: "New magnet", price: 0, template: "", template_landscape: "", photo_area: [0, 0, 1, 1], frame_in: [0, 0, 0, 0], mix: false, design: "", text: { ...(base.text || {}), enabled: false } };
  E.isNew = true; renderEditor(); markDirty(); renderProductList(); $("#p_label").select();
}
const LIB = { data: null, group: "all" };
$("#newProductBtn").onclick = async () => {
  if (E.dirty && !confirm("Discard unsaved changes to this product?")) return;
  try { LIB.data = LIB.data || await api("/api/sizes/library"); } catch (err) { return toast(err.message); }
  $("#libSearch").value = ""; renderLib();
  $("#sizeLib").classList.add("open");
  setTimeout(() => $("#libSearch").focus(), 50);
};
function libCard(e) {
  const [w, h] = e.size_in, fr = e.frame_in || [0, 0, 0, 0];
  const s = 74 / Math.max(w, h), W = w * s, H = h * s;
  const mm = (v) => Math.round(v * 25.4);
  return `<button class="lib-card" data-lib="${esc(e.id)}"><span class="lib-art"><svg viewBox="-4 -4 ${W + 8} ${H + 8}" style="width:${W + 8}px;height:${H + 8}px">
      <rect x="0" y="0" width="${W}" height="${H}" rx="2" fill="#fff" stroke="#c9cbd6"/>
      <rect x="${fr[3] * s}" y="${fr[0] * s}" width="${W - (fr[1] + fr[3]) * s}" height="${H - (fr[0] + fr[2]) * s}" fill="url(#lg)" rx="${fr[0] ? 0 : 2}"/></svg></span>
    <b>${esc(e.name)}</b><span class="muted small">${fmtIn(w)} × ${fmtIn(h)} in · ${mm(w)} × ${mm(h)} mm</span>${e.note ? `<span class="muted small">${esc(e.note)}</span>` : ""}</button>`;
}
function renderLib() {
  const d = LIB.data; if (!d) return;
  $("#libGroups").innerHTML = [["all", "All"], ...d.groups.map((g) => [g.id, g.name])].map(([k, n]) => `<button data-g="${k}" class="${k === LIB.group ? "on" : ""}">${esc(n)}</button>`).join("");
  const q = $("#libSearch").value.trim().toLowerCase();
  const list = d.sizes.filter((e) => (LIB.group === "all" || e.group === LIB.group) && (!q || `${e.name} ${e.note || ""} ${e.group}`.toLowerCase().includes(q)));
  const groups = d.groups.filter((g) => list.some((e) => e.group === g.id));
  $("#libGrid").innerHTML = `<svg width="0" height="0" style="position:absolute"><defs><linearGradient id="lg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#7b5cff"/><stop offset=".6" stop-color="#b444e8"/><stop offset="1" stop-color="#ff5c8a"/></linearGradient></defs></svg>`
    + (groups.map((g) => `<h3>${esc(g.name)}</h3><div class="lib-row">${list.filter((e) => e.group === g.id).map(libCard).join("")}</div>`).join("") || '<p class="muted">No ready-made size matches. Try “Blank custom size”.</p>');
}
$("#libGroups").onclick = (e) => { const b = e.target.closest("[data-g]"); if (!b) return; LIB.group = b.dataset.g; renderLib(); };
$("#libSearch").oninput = () => renderLib();
$("#libGrid").onclick = async (e) => {
  const b = e.target.closest("[data-lib]"); if (!b) return;
  try {
    const r = await api(`/api/sizes/library/${encodeURIComponent(b.dataset.lib)}`);
    const base = clone(products()[S.settings.config.active_product] || {});
    E.p = { ...base, ...r.product, price: 0, template: "", template_landscape: "", photo_area: [0, 0, 1, 1], design: "", mix: false };
    E.isNew = true; $("#sizeLib").classList.remove("open");
    renderEditor(); markDirty(); renderProductList(); $("#p_label").select();
    toast(`${r.product.label}: check the price and paper, then press Save`, "info");
  } catch (err) { toast(err.message); }
};
$("#libBlank").onclick = () => { $("#sizeLib").classList.remove("open"); newBlankSize(); };
// placement and white space quick buttons
$("#p_align").onclick = (e) => {
  const b = e.target.closest("[data-al]"); if (!b) return;
  $$("#p_align button").forEach((x) => x.classList.toggle("on", x === b));
  if (E.pv !== "part") { E.pv = "part"; $$("#pvMode button").forEach((x) => x.classList.toggle("on", x.dataset.pv === "part")); }
  readForm(); markDirty(); preview();
};
$("#pvMode").onclick = (e) => { const b = e.target.closest("[data-pv]"); if (!b) return; E.pv = b.dataset.pv; $$("#pvMode button").forEach((x) => x.classList.toggle("on", x === b)); preview(); };
$("#p_bl_same").onclick = () => {
  const t = $("#p_bo_t").value; ["r", "b", "l"].forEach((k) => ($("#p_bo_" + k).value = t));
  ["t", "r", "b", "l"].forEach((k) => ($("#p_bl_" + k).checked = true));
  $("#p_bo_t").dispatchEvent(new Event("input", { bubbles: true }));
};
$("#frameQuick").onclick = (e) => {
  const b = e.target.closest("[data-fq]"); if (!b) return;
  readForm();
  const [w, h] = E.p.size_in, m = Math.min(w, h);
  const r2 = (v) => Math.round(v * 100) / 100;
  const fr = { none: [0, 0, 0, 0], even: [r2(m * 0.06), r2(m * 0.06), r2(m * 0.06), r2(m * 0.06)],
    polaroid: [r2(m * 0.057), r2(m * 0.057), r2(h - (w - 2 * r2(m * 0.057)) - r2(m * 0.057)), r2(m * 0.057)], bottom: [0, 0, r2(h * 0.18), 0] }[b.dataset.fq];
  if (b.dataset.fq === "polaroid" && fr[2] < h * 0.12) fr[2] = r2(h * 0.2);  // landscape pieces: keep a clear strip below
  ["p_ft", "p_fr", "p_fb", "p_fl"].forEach((id, i) => ($("#" + id).value = toU(fr[i])));
  if (b.dataset.fq === "polaroid" || b.dataset.fq === "bottom") { if (!$("#p_text").value || $("#p_text").value === "{event} | {date}") $("#p_text").value = "{name}"; $("#p_text_color").value = "#333333"; }
  $("#p_ft").dispatchEvent(new Event("input", { bubbles: true }));
};
$("#p_delete").onclick = async () => {
  if (!confirm(`Delete the product "${E.p.label || E.pid}"? Photos already printed are not affected.`)) return;
  try { await api(`/api/products/${E.pid}`, { method: "DELETE" }); E.pid = null; E.dirty = false; await openProducts(); await refreshState(); toast("Product deleted", "info"); }
  catch (e) { toast(e.message); }
};
async function fillTemplates() {
  const list = await api("/api/templates");
  $("#p_template").innerHTML = ['<option value="">No frame (plain photo)</option>'].concat(list.map((t) => `<option>${esc(t)}</option>`)).join("");
  if (E.p) $("#p_template").value = E.p.template || "";
}
$("#p_template_file").onchange = async (e) => {
  const f = e.target.files[0]; if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  try { const r = await api("/api/templates", { method: "POST", body: fd }); await fillTemplates(); $("#p_template").value = r.path; readForm(); markDirty(); preview(); toast("Frame uploaded", "info"); }
  catch (err) { toast(err.message); }
  e.target.value = "";
};
window.addEventListener("beforeunload", (e) => { if (E.dirty) { e.preventDefault(); e.returnValue = ""; } });

/* ======================= Sales ======================= */
function barList(rows, labelFn, valueFn, textFn) {
  if (!rows.length) return '<p class="muted">Nothing printed yet.</p>';
  const max = Math.max(...rows.map(valueFn), 1);
  return `<div class="barlist">${rows.map((r) => `<div class="barrow"><div class="lbl"><span>${labelFn(r)}</span><b>${textFn(r)}</b></div>
    <div class="track"><i style="width:${(100 * valueFn(r)) / max}%"></i></div></div>`).join("")}</div>`;
}
function renderSalesPage() {
  const r = S.state?.report; if (!r) return;
  $("#salesEvent").textContent = r.event || "";
  $("#heroAmount").textContent = money(r.amount); M.countUp($("#heroAmount"), "hero");
  $("#heroSub").textContent = `${num(r.pieces)} piece(s) on ${num(r.sheets)} sheet(s)`;
  const avg = r.pieces ? r.amount / r.pieces : 0;
  $("#salesKpis").innerHTML =
    kpi("g1", "print", "Pieces printed", num(r.pieces)) + kpi("g5", "sheet", "Sheets", num(r.sheets)) +
    kpi("g3", "cam", "Photos received", num(r.photos_received), `${num(r.photos_printed)} printed · ${num(r.rejected)} rejected`) +
    kpi("g2", "coin", "Average per piece", esc(money(avg)));
  $("#byProduct").innerHTML = r.products.length
    ? barList(r.products, (p) => `${esc(p.label)} <span class="muted small">${p.pieces} × ${esc(money(p.price))}</span>`, (p) => p.amount || p.pieces, (p) => esc(p.price ? money(p.amount) : `${p.pieces} pcs`))
    : '<p class="muted">Nothing printed yet.</p>';
  $("#bySource").innerHTML = barList(r.sources || [], (s) => esc(srcText(s.source)), (s) => s.pieces, (s) => `${num(s.pieces)} pcs <span class="muted small">· ${num(s.photos)} photos</span>`);
  $("#byPrinter").innerHTML = barList(r.printers || [], (p) => esc(p.printer || "Default printer"), (p) => p.sheets, (p) => `${num(p.sheets)} sheets`);
  renderHourly(r.hourly || []);
}
function renderHourly(rows) {
  const box = $("#hourlyChart");
  const hour = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric" });
  $("#hourlyTable").innerHTML = `<table><tr><th>Hour</th><th class="n">Pieces</th></tr>${rows.map((h) => `<tr><td>${hour(h.t)} – ${hour(h.t + 3600)}</td><td class="n">${h.pieces}</td></tr>`).join("")}</table>`;
  if (!rows.length) { box.innerHTML = '<div class="chart-empty">The chart fills in as sheets print.</div>'; return; }
  // continuous hours from first to last
  const all = []; for (let t = rows[0].t; t <= rows[rows.length - 1].t; t += 3600) all.push({ t, pieces: rows.find((h) => h.t === t)?.pieces || 0 });
  const W = Math.max(box.clientWidth || 700, 300), H = 240, L = 40, R = 10, T = 18, B = 28;
  const max = Math.max(...all.map((h) => h.pieces), 1);
  const step = Math.pow(10, Math.floor(Math.log10(max))); const nice = Math.ceil(max / step) * step;
  const ticks = [0, nice / 2, nice];
  const band = (W - L - R) / all.length; const bw = Math.min(24, band * 0.6);
  const y = (v) => T + (H - T - B) * (1 - v / nice);
  const css = getComputedStyle(document.documentElement);
  const grid = css.getPropertyValue("--border").trim(), muted = css.getPropertyValue("--muted").trim(), bar = css.getPropertyValue("--chart").trim();
  const labelEvery = Math.ceil(all.length / Math.floor((W - L) / 54));
  const bars = all.map((h, i) => {
    const x = L + band * i + (band - bw) / 2, top = y(h.pieces), hgt = H - B - top;
    const r = Math.min(4, hgt);
    const path = h.pieces ? `M${x},${H - B} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${H - B} Z` : "";
    return `<g data-i="${i}"><rect x="${L + band * i}" y="${T}" width="${band}" height="${H - T - B}" fill="transparent"/>${path ? `<path d="${path}" fill="${bar}"/>` : ""}
      ${i % labelEvery === 0 ? `<text x="${x + bw / 2}" y="${H - 8}" text-anchor="middle" font-size="11" fill="${muted}">${hour(h.t)}</text>` : ""}</g>`;
  }).join("");
  const peak = all.reduce((a, b) => (b.pieces > a.pieces ? b : a));
  const pi = all.indexOf(peak);
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Pieces printed per hour, peak ${peak.pieces} at ${hour(peak.t)}">
    ${ticks.map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="${grid}" stroke-width="1"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="${muted}">${v}</text>`).join("")}
    ${bars}
    <text x="${L + band * pi + band / 2}" y="${y(peak.pieces) - 6}" text-anchor="middle" font-size="11.5" font-weight="600" fill="${css.getPropertyValue("--text").trim()}">${peak.pieces}</text>
  </svg><div class="tip" hidden></div>`;
  const tip = $(".tip", box);
  $("svg", box).addEventListener("mousemove", (e) => {
    const g = e.target.closest("[data-i]"); if (!g) { tip.hidden = true; return; }
    const h = all[+g.dataset.i]; const bb = box.getBoundingClientRect();
    tip.innerHTML = `${hour(h.t)} – ${hour(h.t + 3600)}<br><b>${h.pieces} piece(s)</b>`;
    tip.style.left = `${((L + band * (+g.dataset.i + 0.5)) / W) * bb.width}px`; tip.style.top = `${(y(h.pieces) / H) * bb.height}px`; tip.hidden = false;
  });
  $("svg", box).addEventListener("mouseleave", () => (tip.hidden = true));
}
$("#hourlyTableBtn").onclick = () => { const t = $("#hourlyTable"); t.hidden = !t.hidden; $("#hourlyTableBtn").textContent = t.hidden ? "Show table" : "Hide table"; };
window.addEventListener("resize", () => { if (S.page === "sales") renderHourly(S.state?.report?.hourly || []); });

/* ======================= Events ======================= */
async function openEvents() {
  const r = await api("/api/events");
  const date = (t) => (t ? new Date(t * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "");
  $("#eventsList").innerHTML = r.events.map((e) => `
    <div class="ecard ${e.current ? "current" : ""}" data-ev="${esc(e.folder)}">
      <div class="ev-main"><b style="font-size:16px">${esc(e.name)}</b> ${e.current ? '<span class="tag">open now</span>' : ""}
        <div class="muted small">${date(e.started)} · ${esc(e.folder)}${e.date_text ? ` · date on prints: ${esc(e.date_text)}` : ""}</div></div>
      <div class="nums"><span><b>${num(e.photos)}</b>photos</span><span><b>${num(e.sheets)}</b>sheets</span></div>
      <div class="ev-btns">
        ${e.current ? "" : `<button class="soft" data-folder="${esc(e.folder)}">Open this event</button>`}
        <button class="ghost" data-ev-act="edit" title="Change the name and the date printed on photos">✎ Edit</button>
        <button class="ghost del-btn" data-ev-act="delete" title="${e.current ? "Open another event first to delete this one" : "Delete this event from the laptop"}" ${e.current ? "disabled" : ""}>🗑</button>
      </div>
      <form class="ev-edit" hidden>
        <label class="field grow2"><span>Name</span><input name="name" maxlength="80" value="${esc(e.name)}" required></label>
        <label class="field"><span>Date on the prints <i class="muted">({date})</i></span><input name="date_text" maxlength="40" value="${esc(e.date_text || "")}" placeholder="empty = today"></label>
        <div class="ev-edit-btns"><button type="button" class="ghost" data-ev-act="cancel">Cancel</button><button class="primary">Save</button></div>
      </form>
    </div>`).join("") || '<p class="muted">No events yet.</p>';
}
function busyWarning() {
  const q = S.queue || {};
  const waiting = (q.buckets || []).reduce((n, b) => n + b.pending, 0) + (q.jobs_waiting || 0);
  return waiting ? `\n\n${waiting} piece(s)/sheet(s) are still waiting to print in this event. They will print when you come back to it.` : "";
}
$("#newEventBtn").onclick = async () => {
  const name = $("#newEventName").value.trim();
  if (!name) return $("#newEventName").focus();
  if (!confirm(`Start the new event "${name}"?${busyWarning()}`)) return;
  try { $("#newEventBtn").disabled = true; await api("/api/events", { json: { name } }); location.hash = "live"; location.reload(); }
  catch (err) { toast(err.message); $("#newEventBtn").disabled = false; }
};
$("#eventsList").addEventListener("submit", async (e) => {
  e.preventDefault();
  const card = e.target.closest("[data-ev]"), f = e.target;
  try {
    await api("/api/events/edit", { json: { folder: card.dataset.ev, name: f.name.value.trim(), date_text: f.date_text.value.trim() } });
    toast("Event saved", "info");
    await openEvents();
    if (card.classList.contains("current")) refreshState?.();
  } catch (err) { toast(err.message); }
});
$("#eventsList").addEventListener("click", async (e) => {
  const act = e.target.closest("[data-ev-act]")?.dataset.evAct;
  if (act) {
    const card = e.target.closest("[data-ev]"), form = card.querySelector(".ev-edit");
    if (act === "edit") { form.hidden = !form.hidden; if (!form.hidden) form.name.focus(); }
    else if (act === "cancel") form.hidden = true;
    else if (act === "delete") {
      const name = card.querySelector("b").textContent;
      const typed = prompt(`Delete the event "${name}" from this laptop?\n\nIts photos, sheets, PDFs and sales are removed for good (photos still on the camera card or phones stay there).\n\nType DELETE to confirm:`);
      if (typed === null) return;
      if (typed.trim().toUpperCase() !== "DELETE") { toast("Not deleted: type DELETE to confirm", "info"); return; }
      try { await api("/api/events/delete", { json: { folder: card.dataset.ev, confirm: "DELETE" } }); M.out?.(card); setTimeout(openEvents, 300); toast(`Event "${name}" deleted`, "info"); }
      catch (err) { toast(err.message); }
    }
    return;
  }
  const b = e.target.closest("[data-folder]"); if (!b) return;
  if (!confirm(`Open this event?${busyWarning()}`)) return;
  try { b.disabled = true; await api("/api/events/switch", { json: { folder: b.dataset.folder } }); location.hash = "live"; location.reload(); }
  catch (err) { toast(err.message); b.disabled = false; }
});

/* ======================= Devices ======================= */
const AV = ["g1", "g2", "g3", "g4", "g5"];
function renderDevices(devs) {
  const n = (devs || []).filter((d) => Date.now() / 1000 - d.last_seen < 300).length;
  $("#navDevices").textContent = n || "";
  if (!devs?.length) return;
  $("#devices").innerHTML = devs.map((d, i) => {
    const fresh = Date.now() / 1000 - d.last_seen < 300;
    const sn = srcName(d.source);
    return `<div class="dev"><span class="av ${AV[i % AV.length]}">${esc((sn.name || "?")[0].toUpperCase())}</span>
      <span class="grow"><b>${esc(sn.name)}</b><div class="muted small">${esc(sn.kind)}${sn.kind ? " · " : ""}${num(d.count)} photo(s) · last ${ago(d.last_seen)}</div></span>
      <span class="status-pill ${fresh ? "" : "warn"}">${fresh ? "active" : "idle"}</span></div>`;
  }).join("");
}
function renderDevicesPage() {
  const st = S.state; if (!st) return;
  $("#qrUpload").src = "/qr/upload.png?" + Date.now();
  $("#uploadUrl").textContent = st.urls.upload; $("#uploadUrl").href = st.urls.upload;
  $("#camQrBox").hidden = $("#camHelp").hidden = !st.urls.camera;
  if (st.urls.camera) $("#qrCamera").src = "/qr/camera.png?" + Date.now();
  const port = location.port || 80;
  $("#otherIps").textContent = st.urls.ips.length > 1 ? "Other addresses of this laptop: " + st.urls.ips.slice(1).map((i) => `${i}:${port}`).join(", ") : "";
  $("#wifiQrBox").hidden = !st.wifi; $("#qrStep").textContent = st.wifi ? "2. " : "";
  if (st.wifi) { $("#qrWifi").src = "/qr/wifi.png?" + Date.now(); $("#wifiName").textContent = S.settings?.config.network.wifi_ssid || ""; }
  const ip = st.urls.ips[0] || "this laptop's IP";
  $("#ftpInfo").innerHTML = st.ftp.enabled
    ? `<div class="kv"><span>Server</span><b>${esc(ip)}</b><span>Port</span><b>${st.ftp.port}</b><span>Mode</span><b>Passive mode ON</b></div>
       <p class="muted small">On the Canon: Wi-Fi function → Transfer images to FTP server → enter these. Use one login per camera so you can see who took each photo.</p>`
    : '<p class="muted">Camera FTP is turned off in config.yaml (sources.ftp.enabled).</p>';
  const users = S.settings?.config?.sources?.ftp?.users || {};
  $("#ftpUsers").innerHTML = Object.entries(users).map(([u, pw]) => ftpRow(u, pw)).join("") || ftpRow("", "");
  $("#hotFolders").innerHTML = st.hot_folders.map((f) => `<div class="kv"><span>Folder</span><code>${esc(f)}</code></div>`).join("") || '<p class="muted">No hot folder set.</p>';
  $$(".hot-path").forEach((el) => (el.textContent = st.hot_folders[0] || "hotfolder"));
  renderDevices(st.devices);
  const net = S.settings?.config?.network || {};
  if (!document.activeElement?.closest("#wifiPanel")) { $("#w_ssid").value = net.wifi_ssid || ""; $("#w_pass").value = net.wifi_password || ""; }
}
async function openCustomers() {
  if (!S.settings) S.settings = await api("/api/settings");
  renderCustomerPanel();
}
$("#w_save").onclick = async () => {
  if (await saveSettings({ network: { wifi_ssid: $("#w_ssid").value.trim(), wifi_password: $("#w_pass").value } }, "Stall Wi-Fi saved: the Wi-Fi QR codes are updated")) {
    document.activeElement?.blur(); renderDevicesPage();
  }
};
const ftpRow = (u, pw) => `<div class="field-row ftp-row"><label class="field"><span>Login</span><input class="fu" value="${esc(u)}" maxlength="24"></label>
  <label class="field"><span>Password</span><input class="fp" value="${esc(pw)}"></label><button class="ghost" data-rm title="Remove">✕</button></div>`;
$("#ftpAdd").onclick = () => { const n = $$(".ftp-row").length + 1; $("#ftpUsers").insertAdjacentHTML("beforeend", ftpRow(`cam${n}`, String(1000 + Math.floor(Math.random() * 9000)))); };
$("#ftpUsers").onclick = (e) => { if (e.target.closest("[data-rm]")) e.target.closest(".ftp-row").remove(); };
$("#ftpSave").onclick = async () => {
  const users = {};
  for (const r of $$(".ftp-row")) { const u = $(".fu", r).value.trim(); if (u) users[u] = $(".fp", r).value.trim(); }
  try { await api("/api/ftp/users", { method: "PUT", json: { users } }); S.settings = await api("/api/settings"); await refreshState(); renderDevicesPage(); toast("Camera logins saved. They work at once.", "info"); }
  catch (e) { toast(e.message); }
};

/* ======================= Settings ======================= */
async function saveSettings(changes, okMsg) {
  try { S.settings = await api("/api/settings", { json: changes }); await refreshState(); if (okMsg) toast(okMsg, "info"); return true; }
  catch (err) { toast(err.message); return false; }
}
async function openSettings() {
  loadAI().then(renderAI);
  S.settings = await api("/api/settings");
  const c = S.settings.config;
  const set = (id, v) => { const el = $("#" + id); if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? ""; };
  set("s_event_name", c.event.name); set("s_event_date", c.event.date_text); set("s_currency", c.report.currency);
  $("#s_look").innerHTML = lookText(c.adjust).map((t) => `<span>${esc(t)}</span>`).join("");
  set("s_upload_on", c.sources.upload.enabled); set("s_maxside", [0, 2400, 3000, 4000].includes(+c.sources.upload.max_side) ? String(+c.sources.upload.max_side || 0) : "0");

  set("s_pin", c.server.dashboard_pin); set("s_theme", localStorage.getItem("ss-theme") || document.documentElement.dataset.theme);
  setAccent(localStorage.getItem("ss-accent") || c.ui?.accent); set("s_sound", c.ui?.sound !== false);
  set("s_auto_update", c.update?.auto_check !== false);
  $("#dataDir").textContent = S.state?.data_dir || "";
  $("#s_error").textContent = "";
  renderUpdate(S.update || S.state?.update);
}
$("#s_look_edit").onclick = () => openEditor({ mode: "default" });
$("#s_theme").onchange = (e) => setTheme(e.target.value);
$("#s_save").onclick = async () => {
  const v = (id) => $("#" + id).value, c = (id) => $("#" + id).checked;
  const changes = {
    event: { name: v("s_event_name"), date_text: v("s_event_date") },
    report: { currency: v("s_currency").trim() },
    sources: { upload: { enabled: c("s_upload_on"), max_side: parseInt(v("s_maxside")) || 0 } },
    server: { dashboard_pin: v("s_pin").trim() },
    ui: { theme: v("s_theme"), sound: c("s_sound"), accent: localStorage.getItem("ss-accent") || "coral" },
    update: { auto_check: c("s_auto_update") },
  };
  try { S.settings = await api("/api/settings", { json: changes }); $("#s_error").textContent = ""; await refreshState(); toast("Settings saved", "info"); }
  catch (err) { $("#s_error").textContent = err.message; }
};
$("#s_apply_waiting").onclick = async () => {
  try { const r = await api("/api/photos/reprocess_waiting", { json: {} }); toast(`Re-making ${r.count} photo(s) not printed yet`, "info"); } catch (err) { toast(err.message); }
};

/* ======================= Print settings ======================= */
const PR = { names: [], caps: {}, opts: {} };
async function openPrint() {
  S.settings = await api("/api/settings");
  const c = S.settings.config.print;
  const set = (id, v) => { const el = $("#" + id); if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? ""; };
  $$("#pr_mode button").forEach((b) => b.classList.toggle("on", b.dataset.mode === c.mode));
  set("pr_copies", c.copies); set("pr_timer", !!c.batch_timer); set("pr_full", !!c.auto_print_full); set("pr_wait", c.batch_wait_sec); set("pr_check", c.check_status);
  set("pr_paper", c.paper || "auto"); set("pr_scale", c.scale); set("pr_sheet_copies", c.sheet_copies || 1); set("pr_mirror", c.mirror);
  fillGapLogo(c);
  $("#pr_error").textContent = "";
  PR.opts = clone(c.printer_options || {});
  let pr = { printers: [], default: "", backend: "folder" };
  try { pr = await api("/api/printers"); } catch (e) {}
  const chosen = c.printers || [""];
  PR.names = [""].concat(pr.printers.filter((n) => n !== ""), chosen.filter((n) => n && !pr.printers.includes(n)));
  PR.found = pr.printers; PR.default = pr.default; PR.backend = pr.backend;
  $("#pr_backend").textContent = pr.backend === "folder" ? "Save-only mode: sheets are saved, not printed (no Windows printer driver here)." : "";
  renderPrinterSetup(chosen);
  for (const n of PR.names) if (!PR.caps[n]) api(`/api/printers/caps?name=${encodeURIComponent(n)}`).then((cp) => { PR.caps[n] = cp; renderPrinterSetup(); }).catch(() => {});
}
function readPrinterSetup() {
  for (const card of $$(".psetup")) {
    const n = card.dataset.name, o = {};
    for (const el of $$("[data-o]", card)) {
      const k = el.dataset.o;
      if (el.type === "number") { const v = parseFloat(el.value); if (!isNaN(v) && v !== (k.startsWith("scale") ? 100 : 0)) o[k] = v; }
      else if (el.value) o[k] = el.value;
    }
    PR.opts[n] = o;
  }
  return $$(".psetup [data-use]:checked").map((x) => x.closest(".psetup").dataset.name);
}
function renderPrinterSetup(chosen) {
  const used = chosen || readPrinterSetup();
  const opt = (list, v) => list.map(([val, text]) => `<option value="${esc(val)}" ${String(v ?? "") === String(val) ? "selected" : ""}>${esc(text)}</option>`).join("");
  const q = S.queue?.printers || [];
  $("#pr_printers").innerHTML = PR.names.map((n) => {
    const o = PR.opts[n] || {}, caps = PR.caps[n] || { media: [], bins: [] };
    const missing = n && !PR.found.includes(n);
    const live = q.find((x) => x.name === n);
    const on = used.includes(n);
    const media = [["", "Printer's setting"]].concat(caps.media.map((m) => [m.code, m.name]));
    const bins = [["", "Printer's setting"]].concat(caps.bins.map((m) => [m.code, m.name]));
    const prods = Object.entries(products()).map(([k, v]) => [k, v.label || k]);
    return `<div class="psetup ${on ? "" : "off"}" data-name="${esc(n)}">
      <div class="ph"><label class="switch"><input type="checkbox" data-use ${on ? "checked" : ""}><i></i></label>
        <div class="grow"><b>${n ? esc(n) : "Windows default printer"}</b><div class="muted small">${!n && PR.default ? esc(PR.default) + " · " : ""}${missing ? '<span class="problem">not found on this laptop</span>' : live ? esc(live.paused ? "Paused: " + (live.reason || "") : live.text || "Ready") : on ? "" : "Not used"}</div></div></div>
      <div class="pb">
        <div class="field-row">
          <label class="field"><span>Quality</span><select data-o="quality">${opt([["", "Printer's setting"], ["high", "Best (photo)"], ["normal", "Normal"], ["draft", "Draft / fast"]], o.quality)}</select></label>
          <label class="field"><span>Colour</span><select data-o="color">${opt([["", "Printer's setting"], ["color", "Colour"], ["mono", "Black & white"]], o.color)}</select></label>
        </div>
        <div class="field-row">
          <label class="field"><span>Paper type</span><select data-o="media">${opt(media, o.media)}</select></label>
          <label class="field"><span>Paper tray</span><select data-o="bin">${opt(bins, o.bin)}</select></label>
        </div>
        <h3>Fine-tune size and position</h3>
        <div class="field-row">
          <label class="field"><span>Size across (%)</span><input type="number" data-o="scale_x_pct" step="0.1" min="90" max="110" value="${o.scale_x_pct ?? 100}"></label>
          <label class="field"><span>Size down (%)</span><input type="number" data-o="scale_y_pct" step="0.1" min="90" max="110" value="${o.scale_y_pct ?? 100}"></label>
        </div>
        <div class="field-row">
          <label class="field"><span>Shift left/right (mm)</span><input type="number" data-o="offset_x_mm" step="0.1" min="-20" max="20" value="${o.offset_x_mm ?? 0}"></label>
          <label class="field"><span>Shift up/down (mm)</span><input type="number" data-o="offset_y_mm" step="0.1" min="-20" max="20" value="${o.offset_y_mm ?? 0}"></label>
        </div>
      </div>
      <div class="pf">
        <select data-test-product title="Sheet layout for the test">${opt(prods, S.settings?.config?.active_product)}</select>
        <button class="soft" data-test>Print test sheet</button>
        ${PR.backend === "windows" ? '<button class="soft" data-prefs>Printer preferences…</button>' : ""}
      </div></div>`;
  }).join("");
}
$("#pr_printers").addEventListener("change", (e) => { if (e.target.matches("[data-use]")) e.target.closest(".psetup").classList.toggle("off", !e.target.checked); });
$("#pr_printers").addEventListener("click", async (e) => {
  const card = e.target.closest(".psetup"); if (!card) return;
  const name = card.dataset.name;
  try {
    if (e.target.closest("[data-test]")) {
      if (!confirm("Save these settings and print a test sheet?")) return;
      if (!(await savePrint(true))) return;
      await api("/api/print/test", { json: { printer: name, product: $("[data-test-product]", card).value } });
      toast("Printing a test sheet…", "info");
    } else if (e.target.closest("[data-prefs]")) {
      await api("/api/printers/preferences", { json: { name } });
      toast("Printer preferences opened on the laptop screen", "info");
    }
  } catch (err) { toast(err.message); }
});
$("#pr_mode").onclick = (e) => { const b = e.target.closest("button"); if (b) $$("#pr_mode button").forEach((x) => x.classList.toggle("on", x === b)); };
async function savePrint(quiet = false) {
  const used = readPrinterSetup();
  if (!used.length) { $("#pr_error").textContent = "Switch on at least one printer."; return false; }
  const v = (id) => $("#" + id).value, c = (id) => $("#" + id).checked;
  const changes = { print: {
    mode: $("#pr_mode button.on")?.dataset.mode || "auto", copies: Math.max(1, parseInt(v("pr_copies")) || 1),
    batch_timer: c("pr_timer"), auto_print_full: c("pr_full"), batch_wait_sec: Math.max(3, parseFloat(v("pr_wait")) || 15), check_status: c("pr_check"),
    paper: v("pr_paper"), scale: v("pr_scale"), sheet_copies: Math.max(1, Math.min(20, parseInt(v("pr_sheet_copies")) || 1)), mirror: c("pr_mirror"),
    printers: used, printer_options: PR.opts, gap_logo: readGapLogo(),
  } };
  try { S.settings = await api("/api/settings", { json: changes }); $("#pr_error").textContent = ""; await refreshState(); if (!quiet) toast("Printing settings saved", "info"); return true; }
  catch (err) { $("#pr_error").textContent = err.message; return false; }
}
$("#pr_save").onclick = () => savePrint();

/* ======================= Designs ======================= */
const DZ = { cat: null, size: "", filter: "all", ver: 1 };
const fontFam = (id) => `dmf-${String(id).replace(/[^a-z0-9]/gi, "_")}`;
async function loadDesigns(force = false) {
  if (DZ.cat && !force) return DZ.cat;
  setDesignCat(await api("/api/designs")); DZ.ver++;
  let st = $("#dzFontCss"); if (!st) { st = document.createElement("style"); st.id = "dzFontCss"; document.head.appendChild(st); }
  st.textContent = DZ.cat.fonts.map((f) => `@font-face{font-family:"${fontFam(f.id)}";src:url("/api/fonts/${encodeURIComponent(f.id)}");font-display:swap}`).join("\n");
  return DZ.cat;
}
// a photo's own studio design is hidden from the lists but still found by id
function setDesignCat(cat) { const all = cat.all || cat.designs || []; DZ.cat = { ...cat, all, designs: all.filter((d) => !d.hidden) }; }
const designById = (id) => (DZ.cat?.all || DZ.cat?.designs || []).find((d) => d.id === id);
const designName = (id) => (!id || id === "none" ? "No design" : designById(id)?.name || id);
const thumbURL = (id, prod, px = 360) => `/api/designs/${encodeURIComponent(id)}/thumb.jpg?product=${encodeURIComponent(prod || "")}&px=${px}&k=${DZ.ver}`;
const pieceRatio = (pid) => { const p = products()[pid]; return p ? p.size_in[0] / p.size_in[1] : 1; };

async function openDesigns() {
  S.settings = await api("/api/settings");
  await loadDesigns(true);
  const prods = products();
  if (!DZ.size || !prods[DZ.size]) DZ.size = S.settings.config.active_product;
  $("#dzSize").innerHTML = Object.entries(prods).map(([k, v]) => `<option value="${esc(k)}" ${k === DZ.size ? "selected" : ""}>${esc(v.label)}</option>`).join("");
  renderDesignUses(); renderDesignGrid(); renderFonts(); renderStudioPhotos();
}
// Designs page: open a live photo in the studio
function renderStudioPhotos() {
  const list = [...S.photos.values()].filter((p) => p.orig_path && p.status !== "rejected").sort((a, b) => b.id - a.id).slice(0, 18);
  $("#dzPhotos").innerHTML = list.length ? list.map((p) => `<button class="dz-ph" data-studio="${p.id}" title="Open photo #${p.id} in the studio">
      <img loading="lazy" src="/media/thumb/${p.id}?v=${p._v || 0}" alt=""><span>#${p.id}${String(p.design || "").startsWith("ph-") ? " ✦" : ""}</span></button>`).join("")
    : '<p class="muted small">No photos yet. Photos from the camera and phones show here.</p>';
}
$("#dzPhotos").onclick = (e) => { const b = e.target.closest("[data-studio]"); if (b) openPhotoStudio(+b.dataset.studio); };
function designOptions(sel, { none = "No design" } = {}) {
  return `<option value="" ${!sel ? "selected" : ""}>${esc(none)}</option>` + DZ.cat.designs.map((d) => `<option value="${esc(d.id)}" ${d.id === sel ? "selected" : ""}>${esc(d.name)}${d.builtin ? "" : " (mine)"}</option>`).join("");
}
function renderDesignUses() {
  $("#dzUses").innerHTML = Object.entries(products()).map(([k, v]) => `<div class="dz-use" data-p="${esc(k)}">
    <div class="dz-use-img" style="aspect-ratio:${pieceRatio(k)}">${v.design ? `<img src="${thumbURL(v.design, k, 160)}" alt="">` : "<span>Photo only</span>"}</div>
    <div class="dz-use-txt"><b>${esc(v.label)}</b><select data-use="${esc(k)}">${designOptions(v.design || "")}</select></div></div>`).join("");
}
$("#dzUses").onchange = async (e) => {
  const sel = e.target.closest("[data-use]"); if (!sel) return;
  await useDesign(sel.dataset.use, sel.value);
};
async function useDesign(prod, did) {
  try {
    const r = await api("/api/designs/apply", { json: { product: prod, design: did } });
    S.settings = await api("/api/settings");
    toast(`${products()[prod]?.label}: ${did ? designName(did) : "no design"}${r.updated ? ` · ${r.updated} waiting photo(s) updated` : ""}`, "info");
    renderDesignUses(); renderDesignGrid();
  } catch (err) { toast(err.message); }
}
function renderDesignGrid() {
  const f = DZ.filter, prods = products();
  const list = DZ.cat.designs.filter((d) => f === "all" || (f === "mine" ? !d.builtin : (d.tags || []).includes(f)));
  const usedBy = (id) => Object.entries(prods).filter(([, v]) => v.design === id).map(([, v]) => shortSize(v));
  const cur = prods[DZ.size];
  $("#dzGrid").innerHTML = list.map((d) => {
    const used = usedBy(d.id);
    return `<div class="dz-card" data-id="${esc(d.id)}">
      <div class="dz-img" style="aspect-ratio:${pieceRatio(DZ.size)}"><img loading="lazy" src="${thumbURL(d.id, DZ.size)}" alt="">${used.length ? `<span class="dz-used">✓ ${esc(used.join(", "))}</span>` : ""}</div>
      <div class="dz-meta"><b>${esc(d.name)}</b><span class="muted small">${d.builtin ? "Bundled" : "Mine"}${d.texts.length ? ` · ${d.texts.length} text${d.texts.length > 1 ? "s" : ""}` : ""}</span></div>
      <div class="dz-btns"><button class="soft" data-dz="use" ${cur?.design === d.id ? "disabled" : ""}>Use for ${esc(shortSize(cur))}</button><button class="ghost" data-dz="edit" title="Edit">✎ Edit</button></div></div>`;
  }).join("") || '<p class="muted">No designs here yet. Press <b>+ New design</b> or <b>Upload PNG frame</b>.</p>';
}
$("#dzGrid").onclick = (e) => {
  const b = e.target.closest("[data-dz]"); if (!b) return;
  const id = b.closest(".dz-card").dataset.id;
  if (b.dataset.dz === "use") useDesign(DZ.size, id); else openDesignEditor(id);
};
$("#dzSize").onchange = (e) => { DZ.size = e.target.value; renderDesignGrid(); };
$("#dzFilter").onclick = (e) => { const b = e.target.closest("[data-f]"); if (!b) return; DZ.filter = b.dataset.f; $$("#dzFilter button").forEach((x) => x.classList.toggle("on", x === b)); renderDesignGrid(); };
function renderFonts() {
  $("#dzFonts").innerHTML = DZ.cat.fonts.map((f) => `<div class="font-item"><span class="font-sample" style="font-family:'${fontFam(f.id)}'">Kaviya &amp; Ravi</span>
    <span class="muted small">${esc(f.name)}${f.builtin ? "" : " · mine"}</span>${f.builtin ? "" : `<button class="ghost" data-font-rm="${esc(f.id)}" title="Remove">✕</button>`}</div>`).join("");
}
$("#dzFonts").onclick = async (e) => {
  const b = e.target.closest("[data-font-rm]"); if (!b || !confirm("Remove this font? Designs that use it fall back to a standard font.")) return;
  try { await api(`/api/fonts/${encodeURIComponent(b.dataset.fontRm)}`, { method: "DELETE" }); await loadDesigns(true); renderFonts(); } catch (err) { toast(err.message); }
};
async function upload(url, file, extra = {}) {
  const fd = new FormData(); fd.append("file", file);
  for (const [k, v] of Object.entries(extra)) fd.append(k, v);
  return api(url, { method: "POST", body: fd });
}
$("#dzFontFile").onchange = async (e) => {
  const f = e.target.files[0]; e.target.value = ""; if (!f) return;
  try { const r = await upload("/api/fonts", f); await loadDesigns(true); renderFonts(); toast(`Font added: ${r.id}. Choose it in a design's Words.`, "info"); } catch (err) { toast(err.message); }
};
$("#dzFrameFile").onchange = async (e) => {
  const f = e.target.files[0]; e.target.value = ""; if (!f) return;
  try {
    const d = await upload("/api/designs/frame", f, { name: f.name.replace(/\.[^.]+$/, "") });
    await loadDesigns(true); renderDesignGrid();
    toast("Frame added. The see-through part is where the photo goes.", "info");
    openDesignEditor(d.id);
  } catch (err) { toast(err.message); }
};
$("#dzNew").onclick = async () => {
  await loadDesigns();
  const base = clone(designById("classic-white") || DZ.cat.designs[0]);
  Object.assign(base, { id: "", name: "My design", builtin: false, tags: [] });
  openDesignEditor(null, base);
};

/* ---- design editor: see studio.js ---- */

/* ---- logo between photos (Print settings) ---- */
const GL = { image: "b:mark.png" };
function fillGapLogo(c) {
  const g = c.gap_logo || {};
  GL.image = g.image || "b:mark.png";
  $("#gl_on").checked = !!g.enabled; $("#gl_size").value = g.size ?? 0.8; $("#gl_size").nextElementSibling.textContent = Math.round((g.size ?? 0.8) * 100) + "%";
  $("#gl_margins").checked = !!g.margins;
  $("#gl_img").src = `/api/designs/asset?ref=${encodeURIComponent(GL.image)}&k=${Date.now()}`;
  const sel = g.products || [];
  $("#gl_products").innerHTML = Object.entries(products()).map(([k, v]) => `<label><input type="checkbox" value="${esc(k)}" ${!sel.length || sel.includes(k) ? "checked" : ""}> ${esc(shortSize(v))} <small>${esc(v.sheet?.preset || "")}${v.sheet?.gap_in ? ` · gap ${fmtIn(v.sheet.gap_in)} in` : " · no gap"}</small></label>`).join("");
}
function readGapLogo() {
  const all = $$("#gl_products input"), on = all.filter((x) => x.checked).map((x) => x.value);
  return { enabled: $("#gl_on").checked, image: GL.image, size: +$("#gl_size").value, margins: $("#gl_margins").checked, products: on.length === all.length ? [] : on };
}
$("#gl_size").oninput = (e) => { e.target.nextElementSibling.textContent = Math.round(e.target.value * 100) + "%"; };
$("#gl_file").onchange = async (e) => {
  const f = e.target.files[0]; e.target.value = ""; if (!f) return;
  try { const r = await upload("/api/print/gap_logo", f); GL.image = r.ref; $("#gl_img").src = `/api/designs/asset?ref=${encodeURIComponent(r.ref)}`; toast("Logo uploaded. Switch it on and save.", "info"); }
  catch (err) { toast(err.message); }
};
$("#gl_gap_set").onclick = async () => {
  const gap = Math.max(0, Math.min(1, +$("#gl_gap").value || 0));
  const ids = $$("#gl_products input").filter((x) => x.checked).map((x) => x.value);
  try {
    for (const id of ids) {
      const p = clone(products()[id]); if (!p) continue;
      p.sheet = { ...p.sheet, gap_in: gap };
      await api(`/api/products/${encodeURIComponent(id)}`, { method: "PUT", json: p });
    }
    S.settings = await api("/api/settings"); await refreshState();
    toast(`Gap between photos set to ${gap} in for ${ids.length} size(s). Check the sheet preview: a wider gap can fit fewer pieces.`, "info");
    fillGapLogo({ ...S.settings.config.print, gap_logo: readGapLogo() });
    S.sheetKey = "";
  } catch (err) { toast(err.message); }
};
$("#gl_reset").onclick = () => { GL.image = "b:mark.png"; $("#gl_img").src = "/api/designs/asset?ref=b%3Amark.png"; };

/* ---- customers (Phones & cameras) ---- */
function renderCustomerPanel() {
  const st = S.state, c = S.settings?.config; if (!st || !c) return;
  const cu = c.customer || {};
  $("#cuQr").src = "/qr/customer.png?" + Date.now();
  $("#cuUrl").textContent = st.urls.customer || ""; $("#cuUrl").href = st.urls.customer || "#";
  $("#cuWifiBox").hidden = !st.wifi; $("#cuStep").textContent = st.wifi ? "2. " : "";
  if (st.wifi) { $("#cuQrWifi").src = "/qr/wifi.png?" + Date.now(); $("#cuWifiName").textContent = c.network.wifi_ssid || ""; }
  renderInternet(st.internet);
  $("#cuWifiNote").innerHTML = c.network.wifi_ssid
    ? `Stall Wi-Fi in the QR: <b>${esc(c.network.wifi_ssid)}</b> · <a data-goto="devices" data-anchor="wifiPanel">change</a>`
    : `Tip: add your stall Wi-Fi name on <a data-goto="devices" data-anchor="wifiPanel">Phones &amp; cameras</a> to show a "join Wi-Fi" QR too.`;
  if (document.activeElement?.closest("#custPanel")) return;  // do not overwrite what is being typed
  $("#cu_on").checked = cu.enabled !== false; $("#cu_title").value = cu.title || ""; $("#cu_msg").value = cu.message || "";

  $("#cu_name").checked = cu.ask_name !== false; $("#cu_nodesign").checked = cu.allow_no_design !== false; $("#cu_auto").checked = !!cu.auto_print;
  const sel = cu.products || [];
  $("#cu_products").innerHTML = Object.entries(products()).map(([k, v]) => `<label><input type="checkbox" value="${esc(k)}" ${!sel.length || sel.includes(k) ? "checked" : ""}> ${esc(v.label)}${v.price ? ` <small>${esc(money(v.price))}</small>` : ""}</label>`).join("");
}
async function saveCustomer() {
  const all = $$("#cu_products input"), on = all.filter((x) => x.checked).map((x) => x.value);
  if (!on.length) return toast("Choose at least one size for customers");
  const ok = await saveSettings({
    customer: { enabled: $("#cu_on").checked, title: $("#cu_title").value.trim() || "Send your photos", message: $("#cu_msg").value.trim(),
      ask_name: $("#cu_name").checked, allow_no_design: $("#cu_nodesign").checked, auto_print: $("#cu_auto").checked, products: on.length === all.length ? [] : on },
  }, "Customer page saved");
  if (ok) { document.activeElement?.blur(); renderCustomerPanel(); }
}
$("#cu_save").onclick = saveCustomer;
$("#cu_on").onchange = () => saveCustomer();
$("#cu_print").onclick = async () => {
  try { await api("/api/poster/print", { json: {} }); toast("Poster sent to the printer (A4)", "info"); } catch (err) { toast(err.message); }
};


/* ---- customers on their own mobile data (internet link) ---- */
const IN = { mode: "quick", info: null, url: "" };
function renderInternet(info) {
  if (!info) return;
  IN.info = info;
  const st = info.state, on = info.enabled;
  const pill = $("#inetPill");
  const text = { off: "Off", downloading: `Downloading ${Math.round((info.progress || 0) * 100)}%`, starting: "Connecting…", online: "Online", error: "Not connected" };
  pill.textContent = on ? text[st] || st : "Off";
  pill.className = "status-pill " + (!on ? "" : st === "online" ? "" : st === "error" ? "bad" : "warn");
  if (!on) pill.className = "status-pill muted-pill";
  $("#inetErr").hidden = !(on && info.error); $("#inetErr").textContent = info.error || "";
  $("#inetProg").hidden = st !== "downloading"; $("#inetProg i").style.width = Math.round((info.progress || 0) * 100) + "%";
  const live = st === "online" && info.url;
  $("#inetQrBox").hidden = !live; $("#in_poster").hidden = $("#in_print").hidden = !live;
  $("#inetUrl").textContent = live ? info.url : ""; $("#inetUrl").href = live ? info.url : "#";
  if (live && IN.url !== info.url) { IN.url = info.url; $("#inetQr").src = "/qr/customer.png?link=internet&k=" + encodeURIComponent(info.url); }
  if (document.activeElement?.closest("#inetBox")) return;
  $("#in_on").checked = on;
  setInMode(info.mode || "quick");
  $("#in_url").value = info.own_url || "";
  $("#in_token").placeholder = info.has_token ? "saved (paste a new one to change it)" : "eyJh…";
}
function setInMode(m) {
  IN.mode = m;
  $$("#in_mode button").forEach((b) => b.classList.toggle("on", b.dataset.m === m));
  $("#in_token_box").hidden = m !== "token"; $("#in_quick_help").hidden = m !== "quick";
}
$("#in_mode").onclick = (e) => { const b = e.target.closest("[data-m]"); if (b) setInMode(b.dataset.m); };
async function saveInternet(extra = {}) {
  const body = { enabled: $("#in_on").checked, mode: IN.mode, url: $("#in_url").value.trim(), ...extra };
  const tok = $("#in_token").value.trim(); if (tok) body.token = tok;
  try {
    const info = await api("/api/internet", { json: body });
    $("#in_token").value = ""; document.activeElement?.blur();
    renderInternet(info);
    toast(info.enabled ? "Internet link starting. The QR appears when it is online." : "Internet link off", "info");
  } catch (err) { toast(err.message); }
}
$("#in_save").onclick = () => saveInternet();
$("#in_on").onchange = () => saveInternet();
$("#in_retry").onclick = () => saveInternet({ restart: true });
$("#in_print").onclick = async () => {
  try { await api("/api/poster/print", { json: { link: "internet" } }); toast("Poster with the internet link sent to the printer", "info"); } catch (err) { toast(err.message); }
};
/* ---------- updates ---------- */
function renderUpdate(u) {
  if (!u) return;
  S.update = u;
  const info = u.info || {};
  const newer = !!info.newer;
  $("#navUpdate").hidden = !newer;
  $("#updateBanner").hidden = !newer || S.page === "settings" || localStorage.getItem("ss-skip") === info.latest;
  if (newer) $("#updateBannerText").textContent = `Dear Moments ${info.latest} is ready to install (you have ${u.current}).`;
  let big, sub;
  if (u.state === "checking") { big = "Checking…"; sub = "Looking for a new version on GitHub"; }
  else if (u.state === "downloading") { big = `Downloading ${info.latest || ""}`; sub = `${Math.round((u.progress || 0) * 100)}%`; }
  else if (u.state === "installing") { big = "Installing…"; sub = "Dear Moments will close and open again in a few seconds."; }
  else if (u.state === "error") { big = `Version ${u.current}`; sub = `<span class="problem">${esc(u.error)}</span>`; }
  else if (newer) { big = `New: version ${info.latest}`; sub = `You have ${u.current}${info.published ? " · released " + new Date(info.published).toLocaleDateString() : ""}`; }
  else if (u.checked_at) { big = `Version ${u.current}`; sub = "You have the newest version ✓"; }
  else { big = `Version ${u.current}`; sub = "Connect the laptop to the internet, then check for updates."; }
  $("#updState").innerHTML = `<div class="kpi" style="box-shadow:none;border:none;padding:0;background:none"><div class="ico ${newer ? "g3" : "g1"}">${ICON.bolt}</div><div><div class="big">${big}</div><div class="muted small">${sub}</div></div></div>`;
  const busy = u.state === "downloading" || u.state === "installing" || u.state === "checking";
  $("#updProgress").hidden = !(u.state === "downloading" || u.state === "installing");
  $("i", $("#updProgress")).style.width = `${Math.round((u.progress || 0) * 100)}%`;
  $("#updNotes").hidden = !(newer && info.notes); $("#updNotes").textContent = info.notes || "";
  $("#updInstall").hidden = !newer || !u.can_install;
  $("#updInstall").disabled = busy || !info.installer;
  $("#updInstall").textContent = info.installer ? `Update now to ${info.latest}` : "Installer not ready yet";
  $("#updCheck").disabled = busy;
}
$("#updCheck").onclick = () => api("/api/update/check", { json: {} }).then(renderUpdate).catch((e) => toast(e.message));
$("#updInstall").onclick = async () => {
  const q = S.queue || {};
  const busy = (q.buckets || []).reduce((n, b) => n + b.pending, 0) + (q.jobs_waiting || 0);
  if (!confirm(`Install Dear Moments ${S.update?.info?.latest} now?\n\nDear Moments closes for about a minute and opens again by itself. Windows may ask "Allow changes?" - click Yes.${busy ? `\n\n${busy} piece(s)/sheet(s) are still waiting; they print after the update.` : ""}`)) return;
  try { renderUpdate(await api("/api/update/install", { json: {} })); } catch (e) { toast(e.message); }
};

/* ======================= live connection ======================= */
async function refreshState(full = false) {
  const st = await api("/api/state");
  checkBuild(st);
  S.state = st;
  renderHeader(); renderQueue(st.queue); renderLiveKpis(); renderDevices(st.devices);
  S.jobs.clear(); for (const j of st.jobs) S.jobs.set(j.id, j);
  if (full) {
    S.loading = true;
    try { for (const p of [...st.photos].reverse()) upsertPhoto(p); } finally { S.loading = false; }
    if (!S.staggered) { S.staggered = true; M.stagger([...$("#grid").children].filter((c) => !c.hidden).slice(0, 24), 30); }
  }
  updateCounts();
  if (S.page === "sales") renderSalesPage();
  if (S.page === "queue") renderQueuePage();
  if (S.page === "devices" && full) renderDevicesPage();
  if (S.page === "customers" && full) renderCustomerPanel();
  const cu = S.settings?.config?.customer;
  $("#navCust").textContent = cu && cu.enabled === false ? "" : st.internet?.state === "online" ? "📶" : "";
}
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  S.ws = ws;
  ws.onopen = async () => {
    $("#connDot").className = "dot ok"; $("#connText").textContent = "Live";
    try {
      S.settings = await api("/api/settings");
      const theme = S.settings.config.ui?.theme; if (theme && !localStorage.getItem("ss-theme")) setTheme(theme);
      const accent = S.settings.config.ui?.accent; if (accent && !localStorage.getItem("ss-accent")) setAccent(accent);
      await refreshState(true);
      const first = !S.started; S.started = true;
      if (first) { go((location.hash || "#live").slice(1).replace(/[^a-z]/g, "") || "live"); requestAnimationFrame(() => M.ready()); }
    } catch (e) {}
  };
  ws.onclose = (ev) => {
    if (ev.code === 4401) { location.href = document.querySelector('meta[name="remote-stall"]') ? "/remote" : "/login"; return; }
    $("#connDot").className = "dot bad"; $("#connText").textContent = "Reconnecting…";
    setTimeout(connect, 1500);
  };
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.type === "photo" && m.photo) { upsertPhoto(m.photo, true); renderLiveKpis(); }
    else if (m.type === "photo_removed") { S.cards.get(m.id)?.remove(); S.cards.delete(m.id); S.photos.delete(m.id); updateCounts(); }
    else if (m.type === "job") { if (!m.job.deleted) S.jobs.set(m.job.id, m.job); if (S.page === "queue") renderJobs(); }
    else if (m.type === "job_deleted") { S.jobs.delete(m.id); if (S.page === "queue") renderJobs(); }
    else if (m.type === "jobs_deleted") { refreshState(); }
    else if (m.type === "queue") renderQueue(m.queue);
    else if (m.type === "devices") renderDevices(m.devices);
    else if (m.type === "alert") toast(m.message, m.level);
    else if (m.type === "update") renderUpdate(m.update);
    else if (m.type === "settings") { S.settings = m.settings; refreshState(); }
    else if (m.type === "internet") { if (S.state) S.state.internet = m.internet; renderInternet(m.internet); }
    else if (m.type === "designs") { if (DZ.cat) { setDesignCat({ ...DZ.cat, ...m, all: m.designs }); DZ.ver++; if (S.page === "designs") { renderDesignGrid(); renderStudioPhotos(); } } }
    else if (m.type === "event_switched") location.reload();
  };
}
setInterval(() => { if (S.ws?.readyState === 1) api("/api/state").then((st) => { S.state = st; renderLiveKpis(); renderDevices(st.devices); if (S.page === "sales") renderSalesPage(); }).catch(() => {}); }, 15000);
setUnit(E.unit);
connect();

/* ======================= Mixed sheet: different sizes on one sheet ======================= */
const MX = { timer: 0, colors: ["#7b5cff", "#ff5c8a", "#14a08d", "#f2a33a", "#3a86ff", "#b444e8", "#e0573f", "#2bb3c0"] };
function mxRead() {
  const v = (id) => $("#" + id).value, preset = v("mx_preset");
  const sp = S.presets.find((x) => x.name === preset);
  return { preset, orientation: v("mx_orient"), size_in: sp ? [sp.w, sp.h] : [parseFloat(v("mx_sw")) || 8.27, parseFloat(v("mx_sh")) || 11.69],
    margin_in: Math.max(0, parseFloat(v("mx_margin")) || 0), gap_in: Math.max(0, parseFloat(v("mx_gap")) || 0),
    align: $("#mx_align .on")?.dataset.al || "top", cut_marks: v("mx_cut") !== "none", cut_style: v("mx_cut") === "none" ? "corners" : v("mx_cut"),
    rotate: $("#mx_rotate").checked, label: $("#mx_label").checked };
}
const mxChosen = () => $$("#mixSizes input:checked").map((i) => i.value);
async function openMixed() {
  S.settings = await api("/api/settings");
  if (!S.presets.length) S.presets = (await api("/api/sheets")).presets;
  const m = S.settings.config.mixed_sheet || {};
  $("#mx_preset").innerHTML = S.presets.map((x) => `<option value="${esc(x.name)}">${esc(x.name)} — ${fmtIn(x.w)} × ${fmtIn(x.h)} in</option>`).join("") + '<option value="Custom">Custom size…</option>';
  $("#mx_preset").value = m.preset || "A4"; $("#mx_orient").value = m.orientation || "portrait";
  $("#mx_sw").value = (m.size_in || [8.27])[0]; $("#mx_sh").value = (m.size_in || [0, 11.69])[1];
  $("#mx_margin").value = m.margin_in ?? 0.2; $("#mx_gap").value = m.gap_in ?? 0.12;
  $("#mx_cut").value = m.cut_marks === false ? "none" : (m.cut_style || "corners");
  $("#mx_rotate").checked = m.rotate !== false; $("#mx_label").checked = m.label !== false;
  $$("#mx_align button").forEach((b) => b.classList.toggle("on", b.dataset.al === (m.align || "top")));
  $("#mixSizes").innerHTML = Object.entries(products()).map(([k, v], i) => `<label class="mix-size"><input type="checkbox" value="${esc(k)}" ${v.mix ? "checked" : ""}>
    <i style="background:${MX.colors[i % MX.colors.length]}"></i><span><b>${esc(v.label || k)}</b><span class="muted small">${esc(sizeText(v.size_in))}</span></span></label>`).join("");
  $("#mx_problem").textContent = "";
  $("#mxCustomRow").hidden = $("#mx_preset").value !== "Custom";
  $("#mixedModal").classList.add("open");
  mxPreview(0);
}
function mxPreview(delay = 150) {
  clearTimeout(MX.timer);
  MX.timer = setTimeout(async () => {
    try {
      const chosen = mxChosen();
      const r = await api("/api/mixed/preview", { json: { sheet: mxRead(), sizes: chosen, each: 2 } });
      const [W, H] = r.sheet_in, pad = Math.max(W, H) * 0.04, keys = Object.keys(products());
      const col = (k) => MX.colors[keys.indexOf(k) % MX.colors.length];
      const m = r.margin_in || 0;
      $("#mixSvg").outerHTML = `<svg id="mixSvg" viewBox="${-pad} ${-pad} ${W + 2 * pad} ${H + 2 * pad}" preserveAspectRatio="xMidYMid meet">
        <rect x="0" y="0" width="${W}" height="${H}" fill="#fff" stroke="#d6d9e6" stroke-width="${W / 300}"/>
        ${m ? `<rect x="${m}" y="${m}" width="${W - 2 * m}" height="${H - 2 * m}" fill="none" stroke="#b9bdd3" stroke-width="${W / 400}" stroke-dasharray="${W / 80} ${W / 120}"/>` : ""}
        ${r.pieces.map((p) => `<rect x="${p.box[0]}" y="${p.box[1]}" width="${p.box[2]}" height="${p.box[3]}" rx="${Math.min(p.box[2], p.box[3]) * 0.04}" fill="${col(p.product)}" opacity=".85"/>`).join("")}</svg>`;
      $("#mixTxt").textContent = !chosen.length ? "Tick the sizes that should share this sheet." : r.sheets > 1
        ? `Example: two photos of each size need ${r.sheets} sheets; the first is shown.` : `Example: two photos of each size fit on one sheet.`;
      $("#mx_problem").textContent = r.too_big.length ? `Too big for this sheet: ${r.too_big.join(", ")}` : "";
      $("#mx_save").disabled = !!r.too_big.length;
    } catch (err) { $("#mx_problem").textContent = err.message; }
  }, delay);
}
$("#mixedBtn").onclick = () => openMixed().catch((err) => toast(err.message));
$("#editor").addEventListener("click", (e) => { if (e.target.id === "p_cutmix") { e.preventDefault(); openMixed().catch((err) => toast(err.message)); } });
$("#mixedModal").addEventListener("input", (e) => {
  if (e.target.id === "mx_preset") $("#mxCustomRow").hidden = e.target.value !== "Custom";
  mxPreview();
});
$("#mx_align").onclick = (e) => { const b = e.target.closest("[data-al]"); if (!b) return; $$("#mx_align button").forEach((x) => x.classList.toggle("on", x === b)); mxPreview(0); };
$("#mx_save").onclick = async () => {
  $("#mx_problem").textContent = "";
  try {
    await api("/api/settings", { json: { mixed_sheet: mxRead() } });
    const chosen = new Set(mxChosen());
    for (const [k, v] of Object.entries(products())) {
      if (!!v.mix !== chosen.has(k)) await api(`/api/products/${encodeURIComponent(k)}`, { method: "PUT", json: { ...v, mix: chosen.has(k) } });
    }
    S.settings = await api("/api/settings");
    await refreshState();
    if (S.page === "products") openProducts();
    $("#mixedModal").classList.remove("open");
    toast(chosen.size ? `Mixed sheet saved: ${chosen.size} size(s) print together` : "Mixed sheet off: every size has its own sheets", "info");
  } catch (err) { $("#mx_problem").textContent = err.message; }
};


/* ---------- Locations: other stalls over the internet, and this stall's control from far away ---------- */
const FAR = document.querySelector('meta[name="remote-stall"]')?.content || "";
const LOC = { list: [], status: {}, edit: null, timer: 0 };
async function openLocations() {
  $("#rmFar").hidden = !FAR;
  $("#locAddPanel").hidden = !!FAR;
  if (FAR) { $("#locList").innerHTML = ""; $("#rmOn").disabled = true; $("#rmBody").hidden = true; return; }
  const [l, r] = await Promise.all([api("/api/locations"), api("/api/remote")]);
  LOC.list = l.locations; renderRemote(r); renderLocations();
  refreshLocations();
  clearInterval(LOC.timer);
  LOC.timer = setInterval(() => { if (S.page !== "locations") { clearInterval(LOC.timer); return; } refreshLocations(); api("/api/remote").then(renderRemote).catch(() => {}); }, 10000);
}
function renderLocations() {
  if (!LOC.list.length) {
    $("#locList").innerHTML = `<div class="panel loc-empty muted">No other stalls yet. Add one below with its invite.</div>`;
    return;
  }
  $("#locList").innerHTML = LOC.list.map((l) => {
    const s = LOC.status[l.id];
    const state = !s ? `<span class="loc-dot wait"></span>Checking…` : s.ok ? `<span class="loc-dot on"></span>Online · ${esc(s.event || "")}` : `<span class="loc-dot off"></span>${esc(s.error || "Offline")}`;
    const st = s?.ok ? s.stats || {} : {};
    const printers = s?.ok ? (s.printers || []).map((p) => `<span class="chip ${p.paused ? "warn" : p.ok ? "ok" : "bad"}" title="${esc(p.text || "")}">${esc(p.label || p.name || "Printer")}${p.paused ? " · paused" : ""}</span>`).join("") : "";
    const thumbs = s?.ok ? (s.recent || []).map((p) => `<img loading="lazy" src="/api/locations/${encodeURIComponent(l.id)}/thumb/${p.id}" alt="Photo #${p.id}" title="#${p.id} · ${esc(p.status)}${p.created ? " · " + ago(p.created) : ""}">`).join("") : "";
    return `<div class="panel loc-card ${s?.ok ? "online" : ""}" data-loc="${esc(l.id)}">
      <div class="loc-head"><div><h3>${esc(l.name)}</h3><div class="muted small loc-state">${state}</div></div>
        <div class="loc-btns"><button class="primary" data-loc-act="open" ${s?.ok ? "" : "disabled"} title="Open this stall's dashboard: see its photos and print on its printer">Open stall ↗</button>
        <button class="ghost" data-loc-act="edit" title="Change the name, link or code">✎</button><button class="ghost" data-loc-act="delete" title="Remove from this list">🗑</button></div></div>
      ${s?.ok ? `<div class="loc-nums"><div><b>${st.received || 0}</b><span>photos</span></div><div><b>${st.waiting || 0}</b><span>waiting</span></div><div><b>${s.on_sheets || 0}</b><span>on sheets</span></div><div><b>${st.sheets || 0}</b><span>sheets printed</span></div></div>
      <div class="loc-printers">${printers}${s.paused ? '<span class="chip warn">Queue paused</span>' : ""}</div>
      <div class="loc-thumbs">${thumbs || '<span class="muted small">No photos yet</span>'}</div>` : ""}
    </div>`;
  }).join("");
}
async function refreshLocations() {
  await Promise.all(LOC.list.map(async (l) => {
    try { LOC.status[l.id] = await api(`/api/locations/${encodeURIComponent(l.id)}/status`); }
    catch (e) { LOC.status[l.id] = { ok: false, error: e.message }; }
  }));
  if (S.page === "locations") renderLocations();
}
$("#locList").onclick = async (e) => {
  const b = e.target.closest("[data-loc-act]"); if (!b) return;
  const id = b.closest("[data-loc]").dataset.loc, l = LOC.list.find((x) => x.id === id);
  if (b.dataset.locAct === "open") {
    const win = window.open("about:blank", "_blank");  // opened now, so the browser does not block it
    try {
      const r = await api(`/api/locations/${encodeURIComponent(id)}/open`, { method: "POST" });
      if (win) win.location = r.url; else location.href = r.url;
    } catch (err) { win?.close(); toast(err.message, "error"); }
  } else if (b.dataset.locAct === "edit") {
    LOC.edit = id; $("#locName").value = l.name; $("#locInvite").value = l.url; $("#locCode").value = "";
    $("#locCode").placeholder = "same code (type to change)"; $("#locFormTitle").textContent = `Change ${l.name}`;
    $("#locSave").textContent = "Save"; $("#locCancel").hidden = false; $("#locAddPanel").scrollIntoView({ behavior: "smooth", block: "center" });
  } else if (b.dataset.locAct === "delete") {
    if (!confirm(`Remove ${l.name} from this list? The stall itself is not changed.`)) return;
    LOC.list = (await api("/api/locations/delete", { json: { id } })).locations; renderLocations();
  }
};
function resetLocForm() {
  LOC.edit = null; ["locName", "locInvite", "locCode"].forEach((i) => ($("#" + i).value = ""));
  $("#locCode").placeholder = "XXXX-XXXX-XXXX"; $("#locFormTitle").textContent = "Add a stall"; $("#locSave").textContent = "Add stall";
  $("#locCancel").hidden = true; $("#locProblem").textContent = "";
}
$("#locCancel").onclick = resetLocForm;
$("#locSave").onclick = async () => {
  $("#locProblem").textContent = "";
  try {
    const body = { id: LOC.edit || "", name: $("#locName").value.trim(), invite: $("#locInvite").value.trim(), code: $("#locCode").value.trim() };
    LOC.list = (await api("/api/locations", { json: body })).locations;
    toast(LOC.edit ? "Stall saved" : "Stall added", "info"); resetLocForm(); renderLocations(); refreshLocations();
  } catch (e) { $("#locProblem").textContent = e.message; }
};
// this stall
const RM_STATE = { off: "Internet link off", downloading: "Getting the internet link ready (first time only)…", starting: "Connecting to the internet…", online: "Online: you can watch this stall from far away", error: "No internet" };
function renderRemote(r) {
  if (!r) return;
  $("#rmOn").checked = r.enabled; $("#rmBody").hidden = !r.enabled;
  if (document.activeElement !== $("#rmName")) $("#rmName").value = r.own_name || "";
  const st = r.internet?.state || "off";
  $("#rmStatus").innerHTML = `<span class="loc-dot ${st === "online" ? "on" : st === "error" ? "off" : "wait"}"></span>${esc(RM_STATE[st] || st)}${r.internet?.error ? ` · <span class="problem">${esc(r.internet.error)}</span>` : ""}${st === "downloading" ? ` (${Math.round((r.internet.progress || 0) * 100)}%)` : ""}`;
  $("#rmInvite").hidden = !r.enabled || !r.code;
  $("#rmCode").textContent = r.code || "";
  $("#rmLink").textContent = r.link ? r.link + "/remote" : "waiting for the internet link…";
  $("#rmCopy").disabled = !r.invite; $("#rmCopy").dataset.invite = r.invite || "";
}
$("#rmOn").onchange = async () => {
  try { renderRemote(await api("/api/remote", { json: { enabled: $("#rmOn").checked } })); toast($("#rmOn").checked ? "Control from far away is on" : "Control from far away is off", "info"); }
  catch (e) { toast(e.message, "error"); $("#rmOn").checked = !$("#rmOn").checked; }
};
$("#rmName").onchange = async () => { try { renderRemote(await api("/api/remote", { json: { name: $("#rmName").value.trim() } })); } catch (e) { toast(e.message, "error"); } };
$("#rmNewCode").onclick = async () => {
  if (!confirm("Make a new access code? Every far-away window is logged out, and you send the new invite again.")) return;
  try { renderRemote(await api("/api/remote", { json: { new_code: true } })); toast("New code made", "info"); } catch (e) { toast(e.message, "error"); }
};
$("#rmCopy").onclick = async () => {
  const text = `Dear Moments · ${$("#rmName").value.trim() || "stall"}: ${$("#rmCopy").dataset.invite}`;
  try { await navigator.clipboard.writeText(text); toast("Invite copied: send it to the laptop that watches this stall", "info"); }
  catch { prompt("Copy this invite:", text); }
};
// opened from far away: say which stall these buttons control
if (FAR) {
  const bar = document.createElement("div");
  bar.className = "far-bar"; bar.id = "farBar";
  bar.innerHTML = `<span class="loc-dot on"></span>You are controlling <b>${esc(FAR)}</b> from far away · Print uses that stall's printer`;
  document.body.prepend(bar); document.body.classList.add("far");
  $("#lockBtn")?.setAttribute("hidden", "");
}


/* ---------- 3.10: background blur model + eye check ---------- */
const AI = { info: null, timer: 0 };
async function loadAI() { try { AI.info = await api("/api/ai"); } catch { AI.info = null; } return AI.info; }
function aiNote() {
  const n = $("#aiNote"); if (!n) return;
  const set = () => {
    const i = AI.info;
    if (!i) { n.textContent = ""; return; }
    if (!i.available) { n.textContent = "Background blur is not available on this laptop."; return; }
    n.innerHTML = i.quality === "best" ? "Blur uses the better model." : 'Blur uses the built-in model. For cleaner edges round hair and hats, get the better one in <a data-goto="settings" data-anchor="aiPanel">Settings</a>.';
  };
  if (AI.info) set(); else loadAI().then(set);
}
function renderAI() {
  const i = AI.info; if (!i || !$("#aiState")) return;
  const d = i.download || {}, busy = d.state === "downloading";
  $("#aiState").innerHTML = !i.available ? '<span class="dot bad"></span><span>Not available on this laptop</span>'
    : i.quality === "best" ? '<span class="dot ok"></span><span>Using the <b>better model</b>: clean edges round hair and hats</span>'
    : '<span class="dot warn"></span><span>Using the <b>built-in model</b>: good, faces always sharp</span>';
  $("#aiProgress").hidden = !busy;
  if (busy) $("#aiProgress i").style.width = `${Math.round(100 * (d.done || 0) / (d.total || 1))}%`;
  $("#aiDownload").hidden = i.quality === "best";
  $("#aiDownload").disabled = busy;
  $("#aiDownload").textContent = busy ? `Downloading… ${Math.round((d.done || 0) / 1e6)} of ${Math.round((d.total || 0) / 1e6)} MB` : `Download the better model (${i.size_mb} MB)`;
  $("#aiRemove").hidden = i.quality !== "best";
  $("#aiHelp").innerHTML = d.state === "error" ? `<span class="problem">${esc(d.error)}</span>`
    : i.quality === "best" ? "" : `Download once at home on Wi-Fi; after that it works without internet. Or copy <code>u2net_human_seg.onnx</code> into <code>${esc(i.folder)}</code>.`;
  clearTimeout(AI.timer);
  if (busy) AI.timer = setTimeout(() => loadAI().then(renderAI), 1000);
}
$("#aiDownload").onclick = async () => { try { AI.info = await api("/api/ai/download", { json: {} }); renderAI(); } catch (err) { toast(err.message); } };
$("#aiRemove").onclick = async () => { if (!confirm("Go back to the built-in model? You can download the better one again later.")) return; try { AI.info = await api("/api/ai/remove", { json: {} }); renderAI(); } catch (err) { toast(err.message); } };

const EY = { id: null, z: 1, fit: 1, x: 0, y: 0, w: 0, h: 0, faces: [], pts: new Map(), drag: null };
function eyeIds() { const ids = typeof visibleIds === "function" ? visibleIds() : []; return ids.filter((id) => S.photos.get(id)?.orig_path); }
async function openEyeCheck(id) {
  const p = S.photos.get(id); if (!p?.orig_path) return;
  EY.id = id; EY.faces = [];
  $("#eyeTitle").textContent = `Eye check · #${id}`;
  $("#eyeFaces").innerHTML = '<span class="muted small">Finding faces…</span>';
  $("#eyeCheck").classList.add("open");
  const img = $("#eyeImg"); $("#eyeSpin").hidden = false; img.style.opacity = "0";
  const ids = eyeIds(); $(".eye-nav.prev", $("#eyeCheck")).disabled = ids.indexOf(id) <= 0; $(".eye-nav.next", $("#eyeCheck")).disabled = ids.indexOf(id) < 0 || ids.indexOf(id) >= ids.length - 1;
  const loaded = new Promise((res) => { img.onload = res; img.onerror = res; });
  img.src = `/api/photos/${id}/full.jpg?v=${p._v || 0}`;
  const faces = api(`/api/photos/${id}/faces`).then((r) => r.faces || []).catch(() => []);
  await loaded; if (EY.id !== id) return;
  $("#eyeSpin").hidden = true; img.style.opacity = "1";
  EY.w = img.naturalWidth || 1; EY.h = img.naturalHeight || 1; eyeFit();
  EY.faces = await faces; if (EY.id !== id) return;
  $("#eyeFaces").innerHTML = EY.faces.length
    ? EY.faces.map((f, i) => `<button class="soft" data-face="${i}">Face ${i + 1}</button>`).join("")
    : '<span class="muted small">No faces found: zoom in by hand.</span>';
  if (EY.faces.length) eyeFace(0);
}
function eyeStage() { const r = $("#eyeStage").getBoundingClientRect(); return { W: r.width, H: r.height, r }; }
function eyeApply(smooth = false) {
  const img = $("#eyeImg");
  img.style.transition = smooth ? "transform .35s cubic-bezier(.2,.8,.2,1)" : "none";
  img.style.width = EY.w + "px"; img.style.height = EY.h + "px";
  img.style.transform = `translate(${EY.x}px, ${EY.y}px) scale(${EY.z})`;
  $("#eyePct").textContent = `${Math.round(EY.z * 100)}%`;
}
function eyeClamp() {
  const { W, H } = eyeStage(), w = EY.w * EY.z, h = EY.h * EY.z;
  EY.x = w <= W ? (W - w) / 2 : Math.min(0, Math.max(W - w, EY.x));
  EY.y = h <= H ? (H - h) / 2 : Math.min(0, Math.max(H - h, EY.y));
}
function eyeFit() { const { W, H } = eyeStage(); EY.fit = Math.min(W / EY.w, H / EY.h); EY.z = EY.fit; eyeClamp(); eyeApply(); }
function eyeZoomAt(z, cx, cy, smooth = false) {
  z = Math.max(EY.fit, Math.min(4, z));
  const ix = (cx - EY.x) / EY.z, iy = (cy - EY.y) / EY.z;
  EY.z = z; EY.x = cx - ix * z; EY.y = cy - iy * z; eyeClamp(); eyeApply(smooth);
}
function eyeFace(i) {
  const f = EY.faces[i]; if (!f) return;
  const { W, H } = eyeStage();
  const z = Math.max(EY.fit, Math.min(4, Math.min(W / (f[2] * EY.w * 1.9), H / (f[3] * EY.h * 1.9))));
  EY.z = z; EY.x = W / 2 - (f[0] + f[2] / 2) * EY.w * z; EY.y = H / 2 - (f[1] + f[3] * 0.45) * EY.h * z;
  eyeClamp(); eyeApply(true);
  $$("#eyeFaces [data-face]").forEach((b) => b.classList.toggle("on", +b.dataset.face === i));
}
function eyeStep(d) { const ids = eyeIds(), i = ids.indexOf(EY.id); const n = ids[i + d]; if (n != null) { setFocus?.(n); openEyeCheck(n); } }
$("#eyeFaces").onclick = (e) => { const b = e.target.closest("[data-face]"); if (b) eyeFace(+b.dataset.face); };
$("#eyeCheck").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-eye]"); if (!b) return;
  const a = b.dataset.eye, { W, H } = eyeStage();
  try {
    if (a === "in" || a === "out") eyeZoomAt(EY.z * (a === "in" ? 1.5 : 1 / 1.5), W / 2, H / 2, true);
    else if (a === "fit") { eyeFit(); $("#eyeImg").style.transition = "transform .3s"; }
    else if (a === "real") eyeZoomAt(1, W / 2, H / 2, true);
    else if (a === "prev" || a === "next") eyeStep(a === "next" ? 1 : -1);
    else if (a === "print") { await printPhoto(EY.id); eyeStep(1); }
    else if (a === "reject") { await api(`/api/photos/${EY.id}/reject`, { json: {} }); toast(`Photo #${EY.id} will not print`, "info"); eyeStep(1); }
    else if (a === "edit") { const p = S.photos.get(EY.id); $("#eyeCheck").classList.remove("open"); if (p && !$("#photoEditor").classList.contains("open")) openEditor({ p }); }
  } catch (err) { toast(err.message); }
});
(() => {
  const st = $("#eyeStage");
  st.addEventListener("wheel", (e) => { e.preventDefault(); const r = st.getBoundingClientRect(); eyeZoomAt(EY.z * Math.exp(-e.deltaY * 0.0016), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
  st.addEventListener("dblclick", (e) => { const r = st.getBoundingClientRect(); eyeZoomAt(EY.z > EY.fit * 1.05 ? EY.fit : Math.max(1, EY.fit * 2.5), e.clientX - r.left, e.clientY - r.top, true); });
  st.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return;
    st.setPointerCapture(e.pointerId); EY.pts.set(e.pointerId, [e.clientX, e.clientY]);
    EY.drag = { x: EY.x, y: EY.y, px: e.clientX, py: e.clientY, z: EY.z, d: 0 };
    if (EY.pts.size === 2) { const [a, b] = [...EY.pts.values()]; EY.drag.d = Math.hypot(a[0] - b[0], a[1] - b[1]); }
    st.classList.add("grabbing");
  });
  st.addEventListener("pointermove", (e) => {
    if (!EY.drag || !EY.pts.has(e.pointerId)) return;
    EY.pts.set(e.pointerId, [e.clientX, e.clientY]);
    const r = st.getBoundingClientRect();
    if (EY.pts.size === 2 && EY.drag.d) {
      const [a, b] = [...EY.pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      eyeZoomAt(EY.drag.z * d / EY.drag.d, (a[0] + b[0]) / 2 - r.left, (a[1] + b[1]) / 2 - r.top);
    } else if (EY.pts.size === 1) { EY.x = EY.drag.x + e.clientX - EY.drag.px; EY.y = EY.drag.y + e.clientY - EY.drag.py; eyeClamp(); eyeApply(); }
  });
  const up = (e) => { EY.pts.delete(e.pointerId); if (!EY.pts.size) { EY.drag = null; st.classList.remove("grabbing"); } else { const [p] = [...EY.pts.values()]; EY.drag = { x: EY.x, y: EY.y, px: p[0], py: p[1], z: EY.z, d: 0 }; } };
  st.addEventListener("pointerup", up); st.addEventListener("pointercancel", up);
  window.addEventListener("resize", () => { if ($("#eyeCheck").classList.contains("open")) eyeFit(); });
})();
document.addEventListener("keydown", (e) => {
  if (!$("#eyeCheck").classList.contains("open") || e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input, select, textarea")) return;
  const k = e.key, { W, H } = eyeStage(), click = (a) => $(`#eyeCheck [data-eye="${a}"]`).click();
  if (k === "ArrowRight") eyeStep(1); else if (k === "ArrowLeft") eyeStep(-1);
  else if (k === "+" || k === "=") eyeZoomAt(EY.z * 1.5, W / 2, H / 2, true);
  else if (k === "-") eyeZoomAt(EY.z / 1.5, W / 2, H / 2, true);
  else if (k === "0") click("fit"); else if (k === "1") click("real");
  else if (k === "p" || k === "P") click("print"); else if (k === "x" || k === "X" || k === "Delete") click("reject");
  else if (k === "e" || k === "E") click("edit");
  else if (/^f$/i.test(k) && EY.faces.length) { const on = $("#eyeFaces .on"); eyeFace(((on ? +on.dataset.face : -1) + 1) % EY.faces.length); }
  else return;
  e.preventDefault(); e.stopPropagation();
}, true);
