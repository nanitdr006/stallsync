/* Dear Moments · design studio: drag and drop design editor (Canva-style).
   The server draws the design exactly as it prints. While something is dragged, the server's
   picture of the design without it and a see-through picture of it alone are moved in the
   browser, so dragging is smooth, then the real result is drawn again. Works fully offline. */
"use strict";

const DE = { d: null, builtin: false, id: null, sel: null, timer: 0, seq: 0, url: "", v: 0,
  boxes: {}, order: [], hist: [], fut: [], lastTag: "", lastT: 0, zoom: 0, rail: "elements",
  pre: null, drag: null, dirty: false };

const DECOR_LABEL = { doodles: "Doodles around the photo", confetti: "Confetti dots & hearts", heart: "Heart", sparkle: "Sparkle", wave: "Wave band",
  cloud: "Cloud", rainbow: "Rainbow", swirl: "Swirl line with heart", line: "Underline swash", rect: "Box / border line", image: "Picture / sticker",
  doodle: "Doodle", shape: "Shape" };
const SHAPE_LABEL = { circle: "Circle", star: "Star", triangle: "Triangle", diamond: "Diamond", ribbon: "Ribbon banner", bubble: "Speech bubble", burst: "Badge", arch: "Arch" };
const DOODLE_LABEL = { heart: "Heart", hearts: "Two hearts", envelope: "Love letter", key: "Key", arrow: "Cupid arrow", bubble: "Love bubble", sparkle: "Sparkle", star: "Star", lock: "Lock", flower: "Flower" };
const DECOR_NEW = {
  doodles: { set: "love", color: "#222222", size: 0.09, density: 0.9, width: 0.0065 },
  confetti: { colors: ["#f2c14e", "#e0573f"], size: 0.025, density: 0.7, hearts: true, area: "margin" },
  heart: { x: 0.5, y: 0.5, size: 0.14, color: "#e3171e", outline: false, rotate: 0 },
  sparkle: { x: 0.5, y: 0.5, size: 0.1, color: "#f9c31b" },
  wave: { top: 0.76, amp: 0.035, color: "#d9a07e", opacity: 0.88, line: true, color2: "#ffffff" },
  cloud: { x: 0.5, y: 0.5, w: 0.5, h: 0.16, color: "#ffffff", opacity: 0.96 },
  rainbow: { x: 0.5, y: 0.5, size: 0.16 },
  swirl: { x: 0.14, y: 0.9, size: 0.09, color: "#f2c14e", width: 0.007, end: 0.95 },
  line: { x: 0.3, y: 0.5, w: 0.4, color: "#222222", width: 0.006 },
  rect: { box: [0.04, 0.03, 0.92, 0.94], color: "#c9a45c", outline: true, width: 0.006, radius: 0, opacity: 1 },
  image: { asset: "b:mark.png", x: 0.5, y: 0.5, w: 0.25, rotate: 0, opacity: 1 },
  doodle: { kind: "heart", x: 0.5, y: 0.5, size: 0.16, color: "#222222", width: 0.007, rotate: 0, opacity: 1 },
  shape: { kind: "circle", x: 0.5, y: 0.5, w: 0.3, h: 0.3, color: "#ff5c8a", outline: false, width: 0.008, rotate: 0, opacity: 1 },
};
const XY = [["x", "Across", 0, 1], ["y", "Down", 0, 1]];
const TURN = ["rotate", "range", "Turn", -180, 180, 1, 1, "°"];
const DECOR_FIELDS = {
  doodles: [["set", "select", "Pictures", [["love", "Love (hearts, letters, keys)"], ["stars", "Stars"], ["flowers", "Flowers"]]], ["color", "color", "Colour"], ["size", "range", "Size", 0.04, 0.2, 0.005], ["density", "range", "How many", 0.3, 2, 0.05], ["width", "range", "Line width", 0.002, 0.02, 0.0005]],
  confetti: [["colors", "colors", "Colours"], ["size", "range", "Size", 0.01, 0.06, 0.001], ["density", "range", "How many", 0.2, 2, 0.05], ["hearts", "check", "Some hearts"], ["area", "select", "Where", [["margin", "Around the photo only"], ["all", "Everywhere"]]]],
  heart: [["color", "color", "Colour"], ["outline", "check", "Outline only"], ["size", "range", "Size", 0.03, 0.8, 0.005], TURN],
  sparkle: [["color", "color", "Colour"], ["size", "range", "Size", 0.02, 0.4, 0.005]],
  wave: [["top", "range", "Height", 0.4, 0.95, 0.01], ["amp", "range", "Wave", 0, 0.1, 0.002], ["color", "color", "Colour"], ["opacity", "range", "Strength", 0.2, 1, 0.02], ["line", "check", "Thin line on top"], ["color2", "color", "Line colour"]],
  cloud: [["color", "color", "Colour"], ["w", "range", "Width", 0.1, 1.2, 0.01], ["h", "range", "Height", 0.05, 0.6, 0.01], ["opacity", "range", "Strength", 0.3, 1, 0.02]],
  rainbow: [["size", "range", "Size", 0.04, 0.6, 0.005]],
  swirl: [["color", "color", "Colour"], ["size", "range", "Size", 0.04, 0.3, 0.005], ["width", "range", "Line width", 0.002, 0.02, 0.0005], ["end", "range", "Ends at", 0.4, 1, 0.01]],
  line: [["color", "color", "Colour"], ["w", "range", "Length", 0.05, 1, 0.01], ["width", "range", "Line width", 0.002, 0.02, 0.0005]],
  rect: [["color", "color", "Colour"], ["outline", "check", "Outline only"], ["width", "range", "Line width", 0.002, 0.03, 0.0005], ["radius", "range", "Round corners", 0, 0.2, 0.005], ["opacity", "range", "Strength", 0.1, 1, 0.02]],
  image: [["asset", "asset", "Picture"], ["w", "range", "Width", 0.03, 1.2, 0.01], TURN, ["opacity", "range", "Strength", 0.1, 1, 0.02]],
  doodle: [["kind", "select", "Picture", Object.entries(DOODLE_LABEL)], ["color", "color", "Colour"], ["size", "range", "Size", 0.04, 0.8, 0.005], ["width", "range", "Line width", 0.002, 0.03, 0.0005], TURN, ["opacity", "range", "Strength", 0.1, 1, 0.02]],
  shape: [["kind", "select", "Shape", Object.entries(SHAPE_LABEL)], ["color", "color", "Colour"], ["outline", "check", "Outline only"], ["width", "range", "Line width", 0.002, 0.04, 0.0005], TURN, ["opacity", "range", "Strength", 0.1, 1, 0.02]],
};
// how each element can be moved and resized on the stage
const FREE = new Set(["photo", "rect", "cloud", "shape"]);            // any handle, any shape
const UNIFORM = new Set(["heart", "sparkle", "rainbow", "doodle", "image", "swirl"]);  // corners keep the shape
const TURNS = new Set(["text", "heart", "image", "doodle", "shape"]);
const FIXED = new Set(["doodles", "confetti"]);                        // spread round the photo: settings only

/* ---------- small helpers ---------- */
function dget(path) { return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), DE.d); }
function dset(path, v) {
  const ks = path.split("."); let o = DE.d;
  for (const k of ks.slice(0, -1)) o = o[k];
  o[ks[ks.length - 1]] = v;
}
const r4 = (v) => Math.round(v * 10000) / 10000;
const pctTxt = (v, scale, unit) => scale === 1 ? `${Math.round(v * 1000) / 1000}${unit || ""}` : `${Math.round(v * scale)}${unit ?? "%"}`;
function fRange(label, path, min, max, step, scale = 100, unit) {
  const v = +(dget(path) ?? min);
  return `<label class="slider"><span>${esc(label)}</span><input type="range" data-k="${path}" data-num min="${min}" max="${max}" step="${step}" value="${v}" data-scale="${scale}" data-unit="${unit ?? ""}"><b>${pctTxt(v, scale, unit)}</b></label>`;
}
const fColor = (label, path) => `<label class="de-color"><span>${esc(label)}</span><input type="color" data-k="${path}" value="${esc(dget(path) || "#000000")}"></label>`;
const fCheck = (label, path) => `<label class="de-check"><input type="checkbox" data-k="${path}" ${dget(path) ? "checked" : ""}> ${esc(label)}</label>`;
const fText = (label, path, ph = "", hint = "") => `<label class="field"><span>${esc(label)}${hint ? ` <i>${hint}</i>` : ""}</span><input data-k="${path}" value="${esc(dget(path) ?? "")}" placeholder="${esc(ph)}"></label>`;
const fSelect = (label, path, opts) => `<label class="field"><span>${esc(label)}</span><select data-k="${path}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${String(dget(path) ?? "") === String(v) ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>`;
function fFont(label, path, allowNone = false) {
  const cur = dget(path) || "";
  return `<label class="field"><span>${esc(label)}</span><select data-k="${path}" class="font-sel" style="font-family:'${fontFam(cur)}'">${allowNone ? `<option value="" ${!cur ? "selected" : ""}>Same as the main font</option>` : ""}${DZ.cat.fonts.map((f) => `<option value="${esc(f.id)}" style="font-family:'${fontFam(f.id)}'" ${f.id === cur ? "selected" : ""}>${esc(f.name)}</option>`).join("")}</select></label>`;
}
function fAsset(label, path, none = "") {
  const cur = dget(path) || "";
  return `<div class="field"><span>${esc(label)}</span><div class="de-asset">${cur ? `<img src="/api/designs/asset?ref=${encodeURIComponent(cur)}" alt="">` : ""}
    <select data-k="${path}">${none ? `<option value="">${esc(none)}</option>` : ""}${DZ.cat.assets.map((a) => `<option value="${esc(a.ref)}" ${a.ref === cur ? "selected" : ""}>${esc(a.name)}</option>`).join("")}</select>
    <span class="file-btn soft">Upload<input type="file" accept="image/png,image/jpeg,image/webp" data-asset-for="${path}"></span></div></div>`;
}
function fBox(path, labels = ["From left", "From top", "Width", "Height"]) {
  return `<details class="de-more"><summary>Exact position</summary>${[0, 1, 2, 3].map((i) => fRange(labels[i], `${path}.${i}`, i < 2 ? -0.2 : 0.02, i < 2 ? 1 : 1.2, 0.005)).join("")}</details>`;
}

/* ---------- elements ---------- */
const kindOf = (key) => (key === "photo" ? "photo" : key?.startsWith("t:") ? "text" : DE.d.decor[+key.slice(2)]?.type);
const elOf = (key) => (key === "photo" ? DE.d.photo : key.startsWith("t:") ? DE.d.texts[+key.slice(2)] : DE.d.decor[+key.slice(2)]);
function keysInOrder() {
  const d = DE.d;
  return [...d.decor.map((it, i) => (it.under ? "d:" + i : null)).filter(Boolean), "photo",
    ...d.decor.map((it, i) => (it.under ? null : "d:" + i)).filter(Boolean), ...d.texts.map((_, i) => "t:" + i)];
}
function elName(key) {
  const k = kindOf(key), el = elOf(key);
  if (k === "photo") return "Photo";
  if (k === "text") {  // "{name}" means little in a list: show the example words instead
    const words = /^\s*\{\w+\}\s*$/.test(el.content || "") ? el.placeholder || el.content : el.content || el.placeholder;
    return (words || "Words").replace(/\*/g, "").slice(0, 28) || "Words";
  }
  if (k === "shape") return SHAPE_LABEL[el.kind] || "Shape";
  if (k === "doodle") return DOODLE_LABEL[el.kind] || "Doodle";
  if (k === "image") return DZ.cat.assets.find((a) => a.ref === el.asset)?.name || "Picture";
  return DECOR_LABEL[k] || k;
}
const DE_ICON = { photo: "▣", text: "T", heart: "♥", sparkle: "✦", rainbow: "◠", cloud: "☁", wave: "〰", swirl: "➰", line: "⁓", rect: "▢", image: "🖼", doodles: "✎", confetti: "⁘", doodle: "✎", shape: "◆" };

// apply a move / resize to one element. t = {ax, ay, sx, sy, dx, dy, s} (shares of the piece)
function xform(key, o, t) {
  const k = kindOf(key);
  const el = clone(o);
  const f = (x, y) => [r4(t.ax + (x - t.ax) * t.sx + t.dx), r4(t.ay + (y - t.ay) * t.sy + t.dy)];
  const box = k === "photo" || k === "text" || k === "rect";
  if (box) {
    const [x, y, w, h] = el.box; const [nx, ny] = f(x, y);
    el.box = [nx, ny, r4(Math.max(0.02, w * t.sx)), r4(Math.max(0.02, h * t.sy))];
    if (k === "text" && t.uniform) el.size = r4(Math.max(0.01, el.size * t.sx));
  } else if (k === "wave") {
    el.top = r4(Math.min(0.98, Math.max(0.1, (el.top ?? 0.76) + t.dy)));
  } else if (!FIXED.has(k)) {
    const [nx, ny] = f(el.x ?? 0.5, el.y ?? 0.5); el.x = nx; el.y = ny;
    if (k === "cloud" || k === "shape") { el.w = r4(Math.max(0.02, (el.w ?? 0.3) * t.sx)); el.h = r4(Math.max(0.02, (el.h ?? 0.3) * t.sy)); }
    else if (k === "image" || k === "line") el.w = r4(Math.max(0.02, (el.w ?? 0.3) * t.sx));
    else el.size = r4(Math.max(0.01, (el.size ?? 0.1) * t.s));
  }
  return el;
}
function putEl(key, el) {
  if (key === "photo") DE.d.photo = el;
  else if (key.startsWith("t:")) DE.d.texts[+key.slice(2)] = el;
  else DE.d.decor[+key.slice(2)] = el;
}

/* ---------- history ---------- */
function remember(tag = "") {
  const now = Date.now();
  if (tag && tag === DE.lastTag && now - DE.lastT < 900) { DE.lastT = now; return; }
  DE.lastTag = tag; DE.lastT = now;
  DE.hist.push(snap()); if (DE.hist.length > 80) DE.hist.shift();
  DE.fut = []; DE.dirty = true; histButtons();
}
const snap = () => JSON.stringify({ d: DE.d, v: DE.ph?.v, look: DE.ph?.look });
function unsnap(txt) {
  const o = JSON.parse(txt);
  DE.d = o.d;
  if (DE.ph && o.v) { DE.ph.v = o.v; DE.ph.look = o.look; DE.ph.viewDirty = true; if (DE.rail === "photo") renderRail(); }
}
function histButtons() { $("#deUndo").disabled = !DE.hist.length; $("#deRedo").disabled = !DE.fut.length; }
function undo(redo = false) {
  const from = redo ? DE.fut : DE.hist, to = redo ? DE.hist : DE.fut;
  if (!from.length) return;
  to.push(snap()); unsnap(from.pop()); DE.lastTag = "";
  if (DE.sel && !elOf(DE.sel)) DE.sel = null;
  histButtons(); changed({ props: true, rail: true });
}

/* ---------- drawing ---------- */
const PX = 900;
const body = (extra = {}) => JSON.stringify({ design: DE.d, product: $("#deSize").value, photo_id: +$("#dePhoto").value || null, max_px: PX, ...phBody(), ...extra });
async function fetchURL(url, extra) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body(extra) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Preview failed");
  return URL.createObjectURL(await r.blob());
}
function dePreview(delay = 200) {
  clearTimeout(DE.timer);
  DE.v++;
  DE.timer = setTimeout(async () => {
    const seq = ++DE.seq;
    $("#deSpin").hidden = false;
    try {
      const url = await fetchURL("/api/designs/preview.jpg");
      if (seq !== DE.seq) return URL.revokeObjectURL(url);
      await loadImg($("#deImg"), url);
      if (DE.url) URL.revokeObjectURL(DE.url);
      DE.url = url;
      if (!DE.drag) { $("#dePart").hidden = true; $("#dePart").style.transform = ""; }
      $("#deNote").textContent = "";
    } catch (err) { $("#deNote").textContent = err.message; }
    finally { if (seq === DE.seq) $("#deSpin").hidden = true; }
    refreshBoxes();
  }, delay);
}
const loadImg = (img, url) => new Promise((ok) => { img.onload = img.onerror = () => ok(); img.src = url; });
async function refreshBoxes() {
  const v = DE.v;
  try {
    const r = await api("/api/designs/boxes", { json: { design: DE.d, product: $("#deSize").value, swap: DE.ph ? phSwap() : false } });
    if (v !== DE.v) return;
    DE.boxes = r.boxes; DE.order = r.order;
    drawSel(); prefetch();
  } catch { /* the stage keeps the last boxes */ }
}
// the design without the selected element, and the element alone: ready before a drag starts
async function prefetch() {
  const key = DE.sel, v = DE.v;
  if (!key || FIXED.has(kindOf(key)) || (DE.pre && DE.pre.key === key && DE.pre.v === v)) return;
  const pre = { key, v, ready: false };
  DE.pre = pre;
  try {
    const [skip, part] = await Promise.all([fetchURL("/api/designs/preview.jpg", { skip: key }), fetchURL("/api/designs/part.png", { key })]);
    if (DE.pre !== pre) { URL.revokeObjectURL(skip); URL.revokeObjectURL(part); return; }
    Object.assign(pre, { skip, part, ready: true });
  } catch { if (DE.pre === pre) DE.pre = null; }
}
function dropPre() { if (DE.pre?.ready) { URL.revokeObjectURL(DE.pre.skip); URL.revokeObjectURL(DE.pre.part); } DE.pre = null; }

/* ---------- stage ---------- */
function pieceIn() {
  const p = products()[$("#deSize").value] || Object.values(products())[0];
  return DE.ph && phSwap() ? [p.size_in[1], p.size_in[0]] : p.size_in;
}
function fitStage() {
  const st = $("#deScroll"); const [w, h] = pieceIn();
  const aw = st.clientWidth - 48, ah = st.clientHeight - 48;
  const fit = Math.max(120, Math.min(aw / w, ah / h));
  const s = DE.zoom ? fit * DE.zoom : fit;
  Object.assign($("#deCanvas").style, { width: `${Math.round(w * s)}px`, height: `${Math.round(h * s)}px` });
  $("#deZoomTxt").textContent = DE.zoom ? `${Math.round(DE.zoom * 100)}%` : "Fit";
  drawSel();
}
const cv = () => { const c = $("#deCanvas"); return { W: c.clientWidth, H: c.clientHeight }; };
function drawSel(box) {
  const sel = $("#deSel"), fl = $("#deFloat");
  const b = box || (DE.sel && DE.boxes[DE.sel]);
  if (!DE.sel || !b) { sel.hidden = true; fl.hidden = true; return; }
  const { W, H } = cv(), k = kindOf(DE.sel);
  Object.assign(sel.style, { left: `${b[0] * W}px`, top: `${b[1] * H}px`, width: `${b[2] * W}px`, height: `${b[3] * H}px` });
  sel.hidden = false;
  sel.dataset.mode = FIXED.has(k) ? "fixed" : FREE.has(k) || k === "text" ? "free" : UNIFORM.has(k) ? "uniform" : k === "line" ? "line" : "none";
  sel.classList.toggle("turns", TURNS.has(k));
  if (!box) {
    fl.hidden = false;
    const c = $("#deCanvas").getBoundingClientRect(), s = $("#deStage").getBoundingClientRect();
    const fx = c.left - s.left + (b[0] + b[2] / 2) * W, fy = c.top - s.top + b[1] * H - 46;
    fl.style.transform = `translate(${Math.round(Math.max(60, Math.min(fx, s.width - 60)))}px, ${Math.round(Math.max(6, fy))}px) translateX(-50%)`;
    $('[data-act="fwd"]', fl).hidden = $('[data-act="back"]', fl).hidden = $('[data-act="dup"]', fl).hidden = k === "photo";
    $('[data-act="del"]', fl).hidden = k === "photo";
  }
}
function select(key, { props = true } = {}) {
  if (key !== DE.sel) dropPre();
  DE.sel = key;
  drawSel();
  if (props) renderProps();
  $$("#deLayers [data-key]").forEach((r) => r.classList.toggle("on", r.dataset.key === key));
  prefetch();
}
function hitTest(x, y) {
  const order = (DE.order.length ? DE.order : keysInOrder()).slice().reverse();
  for (const key of order) {
    const b = DE.boxes[key]; const k = kindOf(key);
    if (!b || FIXED.has(k)) continue;
    const pad = 0.01;
    if (x >= b[0] - pad && x <= b[0] + b[2] + pad && y >= b[1] - pad && y <= b[1] + b[3] + pad) return key;
  }
  return null;
}

// guides: piece edges and centre, and the edges and centres of the other elements
function snapLines(key) {
  const xs = [0, 0.5, 1], ys = [0, 0.5, 1];
  for (const [k, b] of Object.entries(DE.boxes)) {
    if (k === key || !b || FIXED.has(kindOf(k))) continue;
    xs.push(b[0], b[0] + b[2] / 2, b[0] + b[2]); ys.push(b[1], b[1] + b[3] / 2, b[1] + b[3]);
  }
  return { xs, ys };
}
function snapMove(b, lines, W, H) {
  const tx = 6 / W, ty = 6 / H;
  let dx = 0, dy = 0, gx = null, gy = null, best = tx;
  for (const p of [b[0], b[0] + b[2] / 2, b[0] + b[2]]) for (const l of lines.xs) { const d = l - p; if (Math.abs(d) < best) { best = Math.abs(d); dx = d; gx = l; } }
  best = ty;
  for (const p of [b[1], b[1] + b[3] / 2, b[1] + b[3]]) for (const l of lines.ys) { const d = l - p; if (Math.abs(d) < best) { best = Math.abs(d); dy = d; gy = l; } }
  return { dx, dy, gx, gy };
}
function showGuides(gx, gy) {
  const { W, H } = cv();
  $("#deGuides").innerHTML = (gx != null ? `<i class="gx" style="left:${gx * W}px"></i>` : "") + (gy != null ? `<i class="gy" style="top:${gy * H}px"></i>` : "");
}

function startDrag(e, mode, handle) {
  const key = DE.sel, k = kindOf(key), b0 = DE.boxes[key];
  if (!key || !b0 || FIXED.has(k)) return;
  e.preventDefault();
  const c = $("#deCanvas").getBoundingClientRect(), { W, H } = cv();
  const pre = DE.pre && DE.pre.key === key && DE.pre.v === DE.v && DE.pre.ready ? DE.pre : null;
  DE.drag = { key, mode, handle, x0: e.clientX, y0: e.clientY, b0, o: clone(elOf(key)), c, W, H, t: null, lines: snapLines(key), pre, moved: false };
  $("#deCanvas").setPointerCapture?.(e.pointerId);
  $("#deFloat").hidden = true;
}
function onDrag(e) {
  const g = DE.drag; if (!g) return;
  const k = kindOf(g.key), b = g.b0, { W, H } = g;
  const mx = (e.clientX - g.x0) / W, my = (e.clientY - g.y0) / H;
  if (!g.moved && Math.hypot(e.clientX - g.x0, e.clientY - g.y0) < 3) return;
  if (!g.moved) {
    g.moved = true;
    if (g.pre) { $("#deImg").src = g.pre.skip; const p = $("#dePart"); p.src = g.pre.part; p.hidden = false; }
    $("#deStage").classList.add("dragging");
  }
  let t, nb, css;
  if (g.mode === "move") {
    let dx = mx, dy = k === "wave" ? my : my;
    if (k === "wave") dx = 0;
    let moved = [b[0] + dx, b[1] + dy, b[2], b[3]];
    if (!e.altKey) { const s = snapMove(moved, g.lines, W, H); dx += s.dx; dy += s.dy; showGuides(k === "wave" ? null : s.gx, s.gy); moved = [b[0] + dx, b[1] + dy, b[2], b[3]]; }
    t = { ax: 0, ay: 0, sx: 1, sy: 1, s: 1, dx, dy };
    nb = moved;
    css = `translate(${dx * W}px, ${dy * H}px)`;
  } else if (g.mode === "rot") {
    const cx = g.c.left + (b[0] + b[2] / 2) * W, cy = g.c.top + (b[1] + b[3] / 2) * H;
    const a0 = Math.atan2(g.y0 - cy, g.x0 - cx), a1 = Math.atan2(e.clientY - cy, e.clientX - cx);
    let deg = ((a1 - a0) * 180) / Math.PI + (g.o.rotate || 0);
    deg = ((deg + 540) % 360) - 180;
    if (!e.shiftKey) for (const s of [-180, -90, -45, 0, 45, 90, 180]) if (Math.abs(deg - s) < 4) deg = s;
    g.rot = Math.round(deg);
    $("#deHint").textContent = `Turn ${g.rot}°`;
    css = `rotate(${g.rot - (g.o.rotate || 0)}deg)`;
    $("#dePart").style.transformOrigin = `${(b[0] + b[2] / 2) * 100}% ${(b[1] + b[3] / 2) * 100}%`;
    nb = b;
  } else {
    const h = g.handle;
    const ax = h.includes("w") ? b[0] + b[2] : h.includes("e") ? b[0] : b[0] + b[2] / 2;
    const ay = h.includes("n") ? b[1] + b[3] : h.includes("s") ? b[1] : b[1] + b[3] / 2;
    let sx = h.includes("e") ? (b[2] + mx) / b[2] : h.includes("w") ? (b[2] - mx) / b[2] : 1;
    let sy = h.includes("s") ? (b[3] + my) / b[3] : h.includes("n") ? (b[3] - my) / b[3] : 1;
    const corner = h.length === 2;
    const uniform = UNIFORM.has(k) || (k === "text" && corner) || (corner && e.shiftKey);
    if (uniform) { const s = corner ? Math.max(sx, sy) : h === "e" || h === "w" ? sx : sy; sx = sy = s; }
    sx = Math.max(0.05, sx); sy = Math.max(0.05, sy);
    t = { ax, ay, sx, sy, s: sx, dx: 0, dy: 0, uniform };
    nb = [ax + (b[0] - ax) * sx, ay + (b[1] - ay) * sy, b[2] * sx, b[3] * sy];
    css = `scale(${sx}, ${sy})`;
    $("#dePart").style.transformOrigin = `${ax * 100}% ${ay * 100}%`;
    const p = elOf(g.key);
    $("#deHint").textContent = k === "text" && uniform ? `Text size ${Math.round(p.size * sx * 1000) / 10}` : `${Math.round(nb[2] * 100)}% × ${Math.round(nb[3] * 100)}% of the piece`;
  }
  g.t = t;
  if (g.mode === "move") $("#dePart").style.transformOrigin = "0 0";
  $("#dePart").style.transform = css;
  drawSel(nb); g.nb = nb;
}
function endDrag() {
  const g = DE.drag; if (!g) return;
  DE.drag = null;
  $("#deGuides").innerHTML = "";
  $("#deStage").classList.remove("dragging");
  $("#deHint").textContent = HINT;
  if (!g.moved) { drawSel(); return; }
  remember();
  if (g.mode === "rot") { const el = clone(g.o); el.rotate = g.rot ?? el.rotate; putEl(g.key, el); }
  else if (g.t) putEl(g.key, xform(g.key, g.o, g.t));
  if (g.nb && g.mode !== "rot") DE.boxes[g.key] = g.nb;
  dropPre();
  changed({ props: true, delay: 0 });
}
const HINT = "Click something to change it. Drag to move it, pull a corner to resize, ⟳ to turn. Alt turns snapping off.";

/* ---------- panels ---------- */
function renderProps() {
  const key = DE.sel, P = $("#deProps");
  if (!key || !elOf(key)) {
    P.innerHTML = `<h3>Design</h3>${fText("Name", "name")}
      ${fCheck("Customers can choose it on their phone", "customer")}
      <label class="field"><span>Tags <i>love, kids, name… (for the filter)</i></span><input id="deTags" value="${esc((DE.d.tags || []).join(", "))}"></label>
      <div class="de-tip"><b>Tips</b><ul><li>Click the photo, words or a picture to change it.</li><li>Drag to move, corners to resize, ⟳ to turn.</li><li>Arrow keys move it, Delete removes it, Ctrl+D copies it, Ctrl+Z undoes.</li></ul></div>`;
    return;
  }
  const k = kindOf(key), i = +key.slice(2);
  let h = `<div class="de-props-head"><span class="de-ic">${DE_ICON[k] || "◆"}</span><h3>${esc(elName(key))}</h3></div>`;
  const align = `<div class="de-align"><span class="muted small">Line up on the piece</span><div class="seg tiny">
    <button data-al="l" title="Left">⇤</button><button data-al="c" title="Centre across">↔</button><button data-al="r" title="Right">⇥</button>
    <button data-al="t" title="Top">⤒</button><button data-al="m" title="Middle">↕</button><button data-al="b" title="Bottom">⤓</button></div></div>`;
  if (k === "photo") {
    h += `<div class="row-btns"><button class="soft" data-box="0,0,1,1">Full piece</button><button class="soft" data-box="0.06,0.06,0.88,0.76">Polaroid</button><button class="soft" data-box="0.1,0.1,0.8,0.8">Even border</button><button class="soft" data-box="0.2,0.2,0.6,0.43">Small window</button></div>` +
      fSelect("Shape", "photo.shape", [["rect", "Rectangle"], ["circle", "Circle / oval"], ["heart", "Heart"]]) + fRange("Round corners", "photo.radius", 0, 0.3, 0.005) +
      fRange("Border round the photo", "photo.border", 0, 0.08, 0.002) + `<div class="de-row">${fColor("Border colour", "photo.border_color")}${fCheck("Soft shadow", "photo.shadow")}</div>` + align + fBox("photo.box");
  } else if (k === "text") {
    const p = `texts.${i}`;
    h += `<label class="field"><span>Words <i>{name} {event} {date} · *word* = accent</i></span><textarea id="deWords" rows="2" data-k="${p}.content">${esc(dget(`${p}.content`) ?? "")}</textarea></label>` +
      `<div class="de-tokens"><button data-tok="{name}">+ name</button><button data-tok="{event}">+ event</button><button data-tok="{date}">+ date</button><button data-tok="*">*accent*</button></div>` +
      fFont("Font", `${p}.font`) +
      `<div class="de-row">${fColor("Colour", `${p}.color`)}${fSelect("Align", `${p}.align`, [["center", "Centre"], ["left", "Left"], ["right", "Right"]])}</div>` +
      fRange("Size", `${p}.size`, 0.02, 0.5, 0.005) + fRange("Letter spacing", `${p}.tracking`, 0, 0.4, 0.01) + fRange("Turn", `${p}.rotate`, -180, 180, 1, 1, "°") +
      `<div class="de-row">${fCheck("CAPITALS", `${p}.upper`)}${fCheck("Shadow", `${p}.shadow`)}</div>${fCheck("Can be changed for each photo", `${p}.editable`)}` +
      `<details class="de-more"><summary>Label, example and accent</summary><div class="de-row">${fText("Label (customers see it)", `${p}.label`)}${fText("Example when empty", `${p}.placeholder`)}</div>
        ${fFont("Accent font (words between *stars*)", `${p}.accent_font`, true)}<div class="de-row">${fColor("Accent colour", `${p}.accent_color`)}</div>${fRange("Accent size", `${p}.accent_scale`, 0.5, 2, 0.05, 100)}</details>` +
      align + fBox(`${p}.box`, ["Area from left", "Area from top", "Area width", "Area height"]);
  } else {
    const it = DE.d.decor[i];
    h += (DECOR_FIELDS[k] || []).map(([f, kind, label, a, b, c, scale, unit]) => {
      const p = `decor.${i}.${f}`;
      if (dget(p) === undefined && DECOR_NEW[k]?.[f] !== undefined) dset(p, clone(DECOR_NEW[k][f]));
      if (kind === "range") return fRange(label, p, a, b, c, scale ?? (b <= 1.2 ? 100 : 1), unit);
      if (kind === "color") return fColor(label, p);
      if (kind === "check") return fCheck(label, p);
      if (kind === "select") return fSelect(label, p, a);
      if (kind === "asset") return fAsset(label, p);
      if (kind === "colors") return `<div class="de-row">${(dget(p) || []).map((_, j) => fColor(j ? "" : label, `${p}.${j}`)).join("")}<button class="ghost" data-color-add="${p}" title="Add a colour">+</button>${(dget(p) || []).length > 1 ? `<button class="ghost" data-color-rm="${p}" title="Remove a colour">−</button>` : ""}</div>`;
      return "";
    }).join("");
    h += fCheck("Behind the photo", `decor.${i}.under`);
    if (k === "rect") h += fBox(`decor.${i}.box`);
    if (!FIXED.has(k) && k !== "wave" && k !== "rect") h += align;
    if (FIXED.has(k)) h += `<p class="muted small">These are spread round the photo by themselves, so they are changed here and not dragged.</p>`;
    void it;
  }
  h += `<div class="de-props-acts">${k === "photo" ? "" : `<button class="soft" data-act="dup">⧉ Duplicate</button><button class="danger-soft" data-act="del">🗑 Delete</button>`}</div>`;
  P.innerHTML = h;
}

const SW = ["#ffffff", "#fdf6ec", "#fbe3e8", "#e8f1fb", "#e9f6ef", "#fff3c4", "#ead6b6", "#1d1d1f", "#ff5c8a", "#7b5cff", "#14a08d", "#f2a33a"];
function shapeIcon(kind, outline) {
  const st = outline ? 'style="fill:none;stroke:currentColor;stroke-width:2.2"' : 'style="fill:currentColor;stroke:none"';
  const P = {
    circle: `<circle cx="16" cy="16" r="12" ${st}/>`, triangle: `<path d="M16 4 L29 27 H3 Z" ${st}/>`, diamond: `<path d="M16 3 L29 16 L16 29 L3 16 Z" ${st}/>`,
    star: `<path d="M16 3 l3.9 8.1 8.9 1.2 -6.5 6.2 1.6 8.8 -7.9 -4.3 -7.9 4.3 1.6 -8.8 -6.5 -6.2 8.9 -1.2 Z" ${st}/>`,
    ribbon: `<path d="M2 10 H30 L26 16 L30 22 H2 L6 16 Z" ${st}/>`, bubble: `<path d="M5 5 H27 a3 3 0 0 1 3 3 V20 a3 3 0 0 1 -3 3 H13 L7 29 V23 H5 a3 3 0 0 1 -3 -3 V8 a3 3 0 0 1 3 -3 Z" ${st}/>`,
    burst: `<path d="M16 2 l2.6 4.3 4.9 -1.2 .4 5 4.6 2 -2.3 4.4 2.3 4.4 -4.6 2 -.4 5 -4.9 -1.2 L16 30 l-2.6 -4.3 -4.9 1.2 -.4 -5 -4.6 -2 2.3 -4.4 -2.3 -4.4 4.6 -2 .4 -5 4.9 1.2 Z" ${st}/>`,
    arch: `<path d="M5 29 V14 a11 11 0 0 1 22 0 V29 Z" ${st}/>`,
  };
  return `<svg viewBox="0 0 32 32" width="30" height="30">${P[kind]}</svg>`;
}
const TEXT_PRESETS = [
  { name: "Heading", font: "Poppins-SemiBold.ttf", size: 0.12, content: "Happy Birthday", style: "font-size:20px" },
  { name: "Name in script", font: "GreatVibes.ttf", size: 0.16, content: "{name}", placeholder: "Kaviya & Ravi", style: "font-size:22px" },
  { name: "Hand writing", font: "Caveat-Bold.ttf", size: 0.1, content: "Best day ever", style: "font-size:19px" },
  { name: "Event & date", font: "Montserrat-SemiBold.ttf", size: 0.05, content: "{event} · {date}", placeholder: "Our wedding · 26 Dec", upper: true, tracking: 0.15, style: "font-size:12px;letter-spacing:.12em;text-transform:uppercase" },
  { name: "Big bold", font: "BebasNeue.ttf", size: 0.16, content: "LOVE", style: "font-size:24px" },
  { name: "Classic", font: "PlayfairDisplay-Italic.ttf", size: 0.09, content: "Forever & always", style: "font-size:18px" },
  { name: "Fun", font: "Fredoka-SemiBold.ttf", size: 0.1, content: "Party time!", style: "font-size:19px" },
  { name: "Elegant capitals", font: "Cinzel-SemiBold.ttf", size: 0.07, content: "Mr & Mrs", style: "font-size:16px" },
];
function renderRail() {
  $$("#deRail [data-rail]").forEach((b) => b.classList.toggle("on", b.dataset.rail === DE.rail));
  const D = $("#deDrawer"), size = $("#deSize").value;
  if (DE.rail === "photo" && DE.ph) {
    D.innerHTML = phPanel();
  } else if (DE.rail === "templates") {
    D.innerHTML = `<h3>Templates</h3><p class="muted small">Start from a ready layout. Undo takes you back.</p><div class="de-tpls">${DZ.cat.designs.filter((d) => d.id !== DE.id).map((d) =>
      `<button class="de-tpl" data-tpl="${esc(d.id)}" title="${esc(d.name)}"><img loading="lazy" src="${thumbURL(d.id, size, 200)}" alt=""><span>${esc(d.name)}</span></button>`).join("")}</div>`;
  } else if (DE.rail === "text") {
    D.innerHTML = `<h3>Text</h3><button class="primary wide" data-addtext="-1">+ Add a text box</button><div class="de-txts">${TEXT_PRESETS.map((t, i) =>
      `<button class="de-txt" data-addtext="${i}" style="font-family:'${fontFam(t.font)}';${t.style}">${esc((t.placeholder || t.content).replace(/[{}]/g, ""))}</button>`).join("")}</div>
      <p class="muted small">{name}, {event} and {date} fill in by themselves for each photo.</p>`;
  } else if (DE.rail === "elements") {
    D.innerHTML = `<h3>Shapes</h3><div class="de-els">${Object.keys(SHAPE_LABEL).map((s) => `<button data-add="shape" data-kind="${s}" title="${SHAPE_LABEL[s]}">${shapeIcon(s)}</button>`).join("")}
      ${["circle", "star", "arch", "ribbon"].map((s) => `<button data-add="shape" data-kind="${s}" data-outline="1" title="${SHAPE_LABEL[s]} outline">${shapeIcon(s, true)}</button>`).join("")}</div>
      <h3>Love &amp; doodles</h3><div class="de-els">${Object.keys(DOODLE_LABEL).map((k) => `<button data-add="doodle" data-kind="${k}" title="${DOODLE_LABEL[k]}"><img src="/api/designs/doodle/${k}.png" alt="" loading="lazy" onerror="this.replaceWith(document.createTextNode('✎'))"></button>`).join("")}</div>
      <h3>Decorations</h3><div class="de-list">${["heart", "sparkle", "rainbow", "cloud", "line", "swirl", "wave", "rect"].map((t) => `<button data-add="${t}"><span class="de-ic">${DE_ICON[t]}</span>${DECOR_LABEL[t]}</button>`).join("")}</div>
      <h3>Spread round the photo</h3><div class="de-list">${["doodles", "confetti"].map((t) => `<button data-add="${t}"><span class="de-ic">${DE_ICON[t]}</span>${DECOR_LABEL[t]}</button>`).join("")}</div>`;
  } else if (DE.rail === "uploads") {
    D.innerHTML = `<h3>Uploads</h3><label class="file-btn primary wide">⇪ Upload a picture or logo<input type="file" accept="image/png,image/jpeg,image/webp" id="deUp"></label>
      <p class="muted small">PNG with a see-through background works best for stickers and logos. Everything stays on this laptop.</p>
      <div class="de-assets">${DZ.cat.assets.map((a) => `<button data-asset="${esc(a.ref)}" title="${esc(a.name)}"><img loading="lazy" src="/api/designs/asset?ref=${encodeURIComponent(a.ref)}" alt=""></button>`).join("")}</div>`;
  } else if (DE.rail === "background") {
    const bg = DE.d.bg, kind = bg.texture ? bg.texture : bg.color2 ? "gradient" : "plain";
    D.innerHTML = `<h3>Background</h3><div class="de-swatches">${SW.map((c) => `<button data-sw="${c}" style="background:${c}" title="${c}"></button>`).join("")}</div>
      <label class="field"><span>Style</span><select id="deBgKind"><option value="plain" ${kind === "plain" ? "selected" : ""}>One colour</option><option value="gradient" ${kind === "gradient" ? "selected" : ""}>Two colours (top → bottom)</option><option value="wood" ${kind === "wood" ? "selected" : ""}>Light wood</option><option value="paper" ${kind === "paper" ? "selected" : ""}>Paper</option></select></label>
      <div class="de-row">${fColor(kind === "wood" || kind === "paper" ? "Tint" : "Colour", "bg.color")}${kind === "gradient" ? fColor("Bottom colour", "bg.color2") : ""}</div>
      ${fAsset("Background picture", "bg.image", "None")}
      ${fAsset("Frame picture on top (PNG with a see-through window)", "overlay", "None")}`;
  } else {
    const keys = keysInOrder().slice().reverse();
    D.innerHTML = `<h3>Layers</h3><p class="muted small">Top of the list is in front.</p><div class="de-layers" id="deLayers">${keys.map((k) =>
      `<div class="de-layer ${k === DE.sel ? "on" : ""}" data-key="${k}"><span class="de-ic">${DE_ICON[kindOf(k)] || "◆"}</span><span class="grow">${esc(elName(k))}</span>
        ${k === "photo" ? "" : `<button class="ghost" data-lay="fwd" title="Forward">⬆</button><button class="ghost" data-lay="back" title="Backward">⬇</button><button class="ghost" data-lay="del" title="Delete">✕</button>`}</div>`).join("")}</div>`;
  }
}

/* ---------- changes ---------- */
function changed({ props = false, rail = false, delay = 160 } = {}) {
  dropPre();
  if (props) renderProps();
  if (rail || DE.rail === "layers") renderRail();
  drawSel();
  dePreview(delay);
}
function addDecor(type, extra = {}) {
  remember();
  const it = { type, ...clone(DECOR_NEW[type]), ...extra };
  DE.d.decor.push(it);
  const key = "d:" + (DE.d.decor.length - 1);
  DE.sel = key; DE.boxes[key] = null;
  changed({ props: true, delay: 0 });
}
function addText(i) {
  remember();
  const t = TEXT_PRESETS[i] || { name: "Text", font: "Poppins-SemiBold.ttf", size: 0.09, content: "Your text" };
  DE.d.texts.push({ id: "t" + Date.now().toString(36).slice(-5), label: t.name, content: t.content, placeholder: t.placeholder || "Your text",
    font: t.font, size: t.size, color: "#222222", box: [0.1, 0.42, 0.8, Math.min(0.3, t.size * 1.9)], align: "center", accent_font: "", accent_color: "", accent_scale: 1,
    upper: !!t.upper, tracking: t.tracking || 0, shadow: false, editable: true, rotate: 0 });
  DE.sel = "t:" + (DE.d.texts.length - 1);
  changed({ props: true, delay: 0 });
  setTimeout(() => $("#deWords")?.select(), 30);
}
function removeEl(key) {
  if (!key || key === "photo") return;
  remember();
  if (key.startsWith("t:")) DE.d.texts.splice(+key.slice(2), 1); else DE.d.decor.splice(+key.slice(2), 1);
  DE.sel = null; DE.boxes = {};
  changed({ props: true, delay: 0 });
}
function duplicate(key) {
  if (!key || key === "photo") return;
  remember();
  const t = { ax: 0, ay: 0, sx: 1, sy: 1, s: 1, dx: 0.04, dy: 0.04 };
  const copy = kindOf(key) === "wave" || FIXED.has(kindOf(key)) ? clone(elOf(key)) : xform(key, elOf(key), t);
  if (key.startsWith("t:")) { copy.id = "t" + Date.now().toString(36).slice(-5); DE.d.texts.push(copy); DE.sel = "t:" + (DE.d.texts.length - 1); }
  else { DE.d.decor.push(copy); DE.sel = "d:" + (DE.d.decor.length - 1); }
  changed({ props: true, delay: 0 });
}
function reorder(key, dir) {
  if (!key || key === "photo") return;
  remember();
  const i = +key.slice(2);
  if (key.startsWith("t:")) {
    const j = i + dir; if (j < 0 || j >= DE.d.texts.length) return;
    [DE.d.texts[i], DE.d.texts[j]] = [DE.d.texts[j], DE.d.texts[i]]; DE.sel = "t:" + j;
  } else {
    const it = DE.d.decor[i];
    const same = DE.d.decor.map((x, n) => (!!x.under === !!it.under ? n : -1)).filter((n) => n >= 0);
    const pos = same.indexOf(i), to = same[pos + dir];
    if (to === undefined) { if (dir > 0 && it.under) it.under = false; else if (dir < 0 && !it.under) it.under = true; }
    else { [DE.d.decor[i], DE.d.decor[to]] = [DE.d.decor[to], DE.d.decor[i]]; DE.sel = "d:" + to; }
  }
  DE.boxes = {};
  changed({ props: true, delay: 0 });
}
function alignEl(key, how) {
  const b = DE.boxes[key]; if (!b) return;
  remember();
  const dx = how === "l" ? -b[0] + 0.04 : how === "r" ? 0.96 - (b[0] + b[2]) : how === "c" ? 0.5 - (b[0] + b[2] / 2) : 0;
  const dy = how === "t" ? -b[1] + 0.04 : how === "b" ? 0.96 - (b[1] + b[3]) : how === "m" ? 0.5 - (b[1] + b[3] / 2) : 0;
  putEl(key, xform(key, elOf(key), { ax: 0, ay: 0, sx: 1, sy: 1, s: 1, dx, dy }));
  DE.boxes[key] = [b[0] + dx, b[1] + dy, b[2], b[3]];
  changed({ props: true, delay: 0 });
}
function nudge(key, dx, dy) {
  if (!key || FIXED.has(kindOf(key))) return;
  remember("nudge");
  putEl(key, xform(key, elOf(key), { ax: 0, ay: 0, sx: 1, sy: 1, s: 1, dx, dy }));
  const b = DE.boxes[key]; if (b) DE.boxes[key] = [b[0] + dx, b[1] + dy, b[2], b[3]];
  changed({ delay: 250 });
}

/* ---------- open, save ---------- */
async function openDesignEditor(id, fresh = null, ph = null) {
  await loadDesigns();
  const base = fresh || designById(id);
  if (!base) return toast("Design not found");
  DE.ph = ph;
  DE.d = clone(base); DE.builtin = !!base.builtin; DE.id = base.id || null;
  delete DE.d.builtin;
  Object.assign(DE, { sel: null, boxes: {}, order: [], hist: [], fut: [], zoom: 0, dirty: false, lastTag: "" });
  dropPre(); histButtons();
  $("#deTitle").textContent = DE.builtin ? `${base.name} · bundled (saving makes your own copy)` : DE.id ? `Edit design: ${base.name}` : "New design";
  $("#deDelete").hidden = DE.builtin || !DE.id;
  $("#deCopy").hidden = !DE.id;
  $("#deNote").textContent = ""; $("#deHint").textContent = HINT;
  const prods = products();
  $("#deSize").innerHTML = Object.entries(prods).map(([k, v]) => `<option value="${esc(k)}" ${k === (DZ.size || S.settings?.config?.active_product) ? "selected" : ""}>${esc(v.label)}</option>`).join("");
  const recent = [...S.photos.values()].filter((p) => p.orig_path).sort((a, b) => b.id - a.id).slice(0, 20);
  $("#dePhoto").innerHTML = `<option value="">Sample picture</option>` + recent.map((p) => `<option value="${p.id}">Photo #${p.id} ${esc(srcName(p.source).name)}</option>`).join("");
  $("#deImg").removeAttribute("src"); $("#dePart").hidden = true;
  phModeUI();
  renderRail(); renderProps();
  $("#designEditor").classList.add("open");
  requestAnimationFrame(fitStage);
  dePreview(0);
}
async function deSave(asCopy = false) {
  const b = clone(DE.d);
  if (asCopy) { b.id = ""; b.name = (b.name || "Design") + " copy"; }
  try {
    const d = await api("/api/designs", { json: b });
    await loadDesigns(true);
    DE.dirty = false;
    toast(DE.builtin || asCopy ? `Saved as your own design: ${d.name}` : `Design saved: ${d.name}. Waiting photos with it are updated.`, "info");
    $("#designEditor").classList.remove("open");
    if (S.page === "designs") { renderDesignGrid(); renderDesignUses(); }
  } catch (err) { $("#deNote").textContent = err.message; }
}

/* ---------- events ---------- */
$("#deSave").onclick = () => deSave(false);
$("#deCopy").onclick = () => deSave(true);
$("#deDelete").onclick = async () => {
  if (!DE.id || !confirm(`Delete the design "${DE.d.name}"?`)) return;
  try { await api(`/api/designs/${encodeURIComponent(DE.id)}`, { method: "DELETE" }); await loadDesigns(true); $("#designEditor").classList.remove("open"); renderDesignGrid(); toast("Design deleted", "info"); }
  catch (err) { $("#deNote").textContent = err.message; }
};
$("#deUndo").onclick = () => undo(false);
$("#deRedo").onclick = () => undo(true);
$("#deSize").onchange = () => { DE.boxes = {}; fitStage(); changed({ rail: DE.rail === "templates", delay: 0 }); };
$("#dePhoto").onchange = () => changed({ delay: 0 });
$("#deZoomIn").onclick = () => { DE.zoom = Math.min(3, (DE.zoom || 1) * 1.25); fitStage(); };
$("#deZoomOut").onclick = () => { const z = (DE.zoom || 1) / 1.25; DE.zoom = z <= 1.01 ? 0 : z; fitStage(); };
$("#deZoomTxt").onclick = () => { DE.zoom = 0; fitStage(); };
window.addEventListener("resize", () => { if ($("#designEditor").classList.contains("open")) fitStage(); });

$("#deRail").onclick = (e) => { const b = e.target.closest("[data-rail]"); if (!b) return; DE.rail = b.dataset.rail; renderRail(); };
$("#deDrawer").addEventListener("click", (e) => {
  const t = e.target;
  const tpl = t.closest("[data-tpl]");
  if (tpl) {
    const src = designById(tpl.dataset.tpl); if (!src) return;
    remember();
    for (const k of ["bg", "photo", "texts", "decor", "overlay"]) DE.d[k] = clone(src[k] ?? (k === "texts" || k === "decor" ? [] : ""));
    DE.sel = null; DE.boxes = {};
    toast(`Layout of “${src.name}” used. Undo (Ctrl+Z) takes you back.`, "info");
    return changed({ props: true, delay: 0 });
  }
  const at = t.closest("[data-addtext]"); if (at) return addText(+at.dataset.addtext);
  const ad = t.closest("[data-add]");
  if (ad) {
    const extra = {};
    if (ad.dataset.kind) extra.kind = ad.dataset.kind;
    if (ad.dataset.outline) extra.outline = true;
    if (ad.dataset.add === "shape" && (extra.kind === "ribbon")) Object.assign(extra, { w: 0.7, h: 0.14, color: "#c9a45c" });
    if (ad.dataset.add === "shape" && extra.kind === "bubble") Object.assign(extra, { w: 0.4, h: 0.28, color: "#ffffff" });
    if (ad.dataset.add === "shape" && extra.kind === "arch") Object.assign(extra, { w: 0.5, h: 0.6, under: true, color: "#fbe3e8" });
    return addDecor(ad.dataset.add, extra);
  }
  const as = t.closest("[data-asset]"); if (as) return addDecor("image", { asset: as.dataset.asset });
  const sw = t.closest("[data-sw]");
  if (sw) { remember(); DE.d.bg.color = sw.dataset.sw; DE.d.bg.texture = ""; if (DE.d.bg.color2) DE.d.bg.color2 = ""; renderRail(); return changed({ delay: 0 }); }
  const row = t.closest("[data-key]");
  if (row) {
    const lay = t.closest("[data-lay]");
    if (lay) { const a = lay.dataset.lay; if (a === "del") removeEl(row.dataset.key); else reorder(row.dataset.key, a === "fwd" ? 1 : -1); return; }
    select(row.dataset.key);
  }
});

// canvas: select, move, resize, turn
$("#deCanvas").addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  const h = e.target.closest("[data-h]");
  if (h && DE.sel) return startDrag(e, h.dataset.h === "rot" ? "rot" : "size", h.dataset.h);
  const c = $("#deCanvas").getBoundingClientRect();
  const x = (e.clientX - c.left) / c.width, y = (e.clientY - c.top) / c.height;
  const inSel = DE.sel && DE.boxes[DE.sel] && e.target.closest("#deSel");
  const key = inSel ? DE.sel : hitTest(x, y);
  if (DE.ph?.pan && key === "photo" && !h) { if (DE.sel !== "photo") select("photo"); return phPanStart(e); }
  if (key !== DE.sel) select(key);
  if (key) startDrag(e, "move");
});
$("#deCanvas").addEventListener("pointermove", onDrag);
$("#deCanvas").addEventListener("pointerup", endDrag);
$("#deCanvas").addEventListener("pointercancel", endDrag);
$("#deCanvas").addEventListener("dblclick", () => { if (kindOf(DE.sel) === "text") $("#deWords")?.select(); });
$("#deScroll").addEventListener("pointerdown", (e) => { if (e.target === $("#deScroll")) select(null); });
$("#deFloat").onclick = (e) => {
  const b = e.target.closest("[data-act]"); if (!b) return;
  ({ dup: () => duplicate(DE.sel), del: () => removeEl(DE.sel), fwd: () => reorder(DE.sel, 1), back: () => reorder(DE.sel, -1) })[b.dataset.act]?.();
};

// properties panel
$("#deProps").addEventListener("input", (e) => {
  const el = e.target, k = el.dataset.k;
  if (el.id === "deTags") { DE.d.tags = el.value.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean).slice(0, 6); DE.dirty = true; return; }
  if (!k) return;
  remember("f:" + k);
  const v = el.type === "checkbox" ? el.checked : el.dataset.num !== undefined ? +el.value : el.value;
  dset(k, v);
  if (el.type === "range") $("b", el.parentElement).textContent = pctTxt(v, +el.dataset.scale, el.dataset.unit || undefined);
  if (el.classList.contains("font-sel")) el.style.fontFamily = `'${fontFam(v)}'`;
  if (/^texts\.\d+\.content$/.test(k)) { const hd = $("#deProps h3"); if (hd) hd.textContent = elName(DE.sel); }
  if (DE.rail === "layers" && /content|kind$/.test(k)) renderRail();
  dropPre();
  dePreview(el.type === "range" || el.type === "color" ? 120 : 280);
});
$("#deProps").addEventListener("change", async (e) => {
  const el = e.target;
  if (el.dataset.assetFor) {
    const f = el.files[0]; if (!f) return;
    try { const r = await upload("/api/designs/assets", f); DZ.cat.assets = r.assets; remember(); dset(el.dataset.assetFor, r.ref); renderProps(); dePreview(0); }
    catch (err) { toast(err.message); }
  } else if (el.tagName === "SELECT" && el.dataset.k && /\.asset$|\.kind$|\.shape$/.test(el.dataset.k)) renderProps();
  else if (el.type === "checkbox" && /\.under$/.test(el.dataset.k || "")) { DE.boxes = {}; if (DE.rail === "layers") renderRail(); }
});
$("#deProps").addEventListener("click", (e) => {
  const t = e.target;
  const box = t.closest("[data-box]"); if (box) { remember(); DE.d.photo.box = box.dataset.box.split(",").map(Number); return changed({ props: true, delay: 0 }); }
  const tok = t.closest("[data-tok]");
  if (tok) {
    const inp = $("#deWords"); if (!inp) return;
    const s = inp.selectionStart ?? inp.value.length, en = inp.selectionEnd ?? s, sel = inp.value.slice(s, en);
    const ins = tok.dataset.tok === "*" ? `*${sel || "word"}*` : tok.dataset.tok;
    inp.value = inp.value.slice(0, s) + ins + inp.value.slice(en); inp.focus();
    inp.dispatchEvent(new Event("input", { bubbles: true })); return;
  }
  const al = t.closest("[data-al]"); if (al && DE.sel) return alignEl(DE.sel, al.dataset.al);
  const act = t.closest("[data-act]"); if (act) return act.dataset.act === "dup" ? duplicate(DE.sel) : removeEl(DE.sel);
  const ca = t.closest("[data-color-add]"); if (ca) { remember(); dget(ca.dataset.colorAdd).push("#14a08d"); return changed({ props: true, delay: 0 }); }
  const cr = t.closest("[data-color-rm]"); if (cr) { remember(); dget(cr.dataset.colorRm).pop(); return changed({ props: true, delay: 0 }); }
});
// background drawer
$("#deDrawer").addEventListener("input", (e) => {
  const el = e.target, k = el.dataset.k;
  if (!k) return;
  remember("f:" + k); dset(k, el.value); dePreview(120);
});
$("#deDrawer").addEventListener("change", async (e) => {
  const el = e.target;
  if (el.id === "deBgKind") {
    remember();
    const v = el.value; DE.d.bg.texture = v === "wood" || v === "paper" ? v : "";
    DE.d.bg.color2 = v === "gradient" ? (DE.d.bg.color2 || "#fff3c4") : "";
    if (v === "wood" && DE.d.bg.color === "#ffffff") DE.d.bg.color = "#ead6b6";
    renderRail(); dePreview(0);
  } else if (el.dataset.assetFor || el.id === "deUp") {
    const f = el.files[0]; el.value = ""; if (!f) return;
    try {
      const r = await upload("/api/designs/assets", f); DZ.cat.assets = r.assets;
      if (el.id === "deUp") { renderRail(); addDecor("image", { asset: r.ref }); }
      else { remember(); dset(el.dataset.assetFor, r.ref); renderRail(); dePreview(0); }
    } catch (err) { toast(err.message); }
  } else if (el.tagName === "SELECT" && el.dataset.k) renderRail();
});

// keyboard
document.addEventListener("keydown", (e) => {
  if (!$("#designEditor").classList.contains("open")) return;
  const typing = e.target.closest("input, select, textarea, [contenteditable]");
  const mod = e.ctrlKey || e.metaKey;
  if (e.key === "Escape") {  // first leave the text box, then drop the selection, then close
    if (typing) { e.target.blur(); }
    else if (DE.sel) select(null);
    else if (leaveOK()) { DE.dirty = false; return; }
    e.preventDefault(); e.stopPropagation(); return;
  }
  if (mod && (e.key === "z" || e.key === "Z")) { if (typing && e.target.type !== "range") return; e.preventDefault(); return undo(e.shiftKey); }
  if (mod && (e.key === "y" || e.key === "Y")) { if (typing && e.target.type !== "range") return; e.preventDefault(); return undo(true); }
  if (typing) return;
  const step = e.shiftKey ? 0.05 : 0.005;
  const mv = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
  if (mv && DE.sel) { e.preventDefault(); e.stopPropagation(); return nudge(DE.sel, ...mv); }
  if ((e.key === "Delete" || e.key === "Backspace") && DE.sel && DE.sel !== "photo") { e.preventDefault(); return removeEl(DE.sel); }
  if (mod && (e.key === "d" || e.key === "D") && DE.sel) { e.preventDefault(); return duplicate(DE.sel); }
}, true);
// unsaved changes are not lost by closing the window by mistake
const leaveOK = () => !DE.dirty || confirm("Close the design without saving your changes?");
$("#designEditor").addEventListener("click", (e) => {
  if (e.target.closest("[data-close]") && !leaveOK()) { e.stopPropagation(); e.preventDefault(); }
}, true);


/* ---------- a live photo in the studio ----------
   Everything the studio has (frame, words, stickers, shapes, background) plus the photo's own
   crop, zoom, turn and colour. "Done" saves it on that photo and goes back to Live photos. */
function phSwap() {
  const ph = DE.ph; if (!ph) return false;
  const p = products()[ph.product]; if (!p) return false;
  const [pw, phh] = p.size_in;
  const c = Math.abs(Math.cos(rad(ph.v.rot))), s = Math.abs(Math.sin(rad(ph.v.rot)));
  const RW = ph.iw * c + ph.ih * s, RH = ph.iw * s + ph.ih * c;
  return !!p.match_orientation && pw !== phh && (RW > RH) !== (pw > phh);
}
function phRatio() {
  const [PW, PH] = pieceIn(), b = DE.d.photo.box;
  const w = Math.max(0.01, Math.min(1, b[0] + b[2]) - Math.max(0, b[0])), h = Math.max(0.01, Math.min(1, b[1] + b[3]) - Math.max(0, b[1]));
  return (w * PW) / (h * PH);
}
// the frame (ratio x 1) turned back onto the photo, and the scale where the photo just covers it
function phCover(v, ratio) {
  const c = Math.abs(Math.cos(rad(v.rot))), s = Math.abs(Math.sin(rad(v.rot)));
  const fw = ratio * c + s, fh = ratio * s + c;
  return { fw, fh, s0: Math.max(fw / DE.ph.iw, fh / DE.ph.ih) };
}
function phClamp(v, ratio) {
  const { iw, ih } = DE.ph;
  v.z = Math.max(1, Math.min(8, v.z));
  const { fw, fh, s0 } = phCover(v, ratio), sc = s0 * v.z;
  const hx = Math.max(0, (iw - fw / sc) / 2) / iw, hy = Math.max(0, (ih - fh / sc) / 2) / ih;
  v.x = Math.max(0.5 - hx, Math.min(0.5 + hx, v.x)); v.y = Math.max(0.5 - hy, Math.min(0.5 + hy, v.y));
}
// [x, y, w, h] of the turned photo that fills the frame (same as the crop window on Live photos)
function phCrop() {
  const ph = DE.ph; if (!ph || !ph.viewDirty) return ph?.crop ?? null;
  const v = ph.v, ratio = phRatio(); phClamp(v, ratio);
  const { iw, ih } = ph, { s0 } = phCover(v, ratio), sc = s0 * v.z;
  const c = Math.abs(Math.cos(rad(v.rot))), s = Math.abs(Math.sin(rad(v.rot)));
  const RW = iw * c + ih * s, RH = iw * s + ih * c;
  const px = v.x * iw - iw / 2, py = v.y * ih - ih / 2, co = Math.cos(rad(v.rot)), si = Math.sin(rad(v.rot));
  const qx = px * co - py * si + RW / 2, qy = px * si + py * co + RH / 2;
  const w = Math.min(1, ratio / sc / RW), h = Math.min(1, 1 / sc / RH);
  const cl = (val, m) => Math.max(0, Math.min(1 - m, val));
  return [cl(qx / RW - w / 2, w), cl(qy / RH - h / 2, h), w, h].map((n) => Math.round(n * 1e5) / 1e5);
}
function phFromCrop(crop) {
  const ph = DE.ph, v = ph.v, ratio = phRatio(), { iw, ih } = ph;
  const c = Math.abs(Math.cos(rad(v.rot))), s = Math.abs(Math.sin(rad(v.rot)));
  const RW = iw * c + ih * s, RH = iw * s + ih * c;
  const [x, y, w] = crop, h = crop[3];
  const qx = (x + w / 2) * RW - RW / 2, qy = (y + h / 2) * RH - RH / 2, co = Math.cos(rad(-v.rot)), si = Math.sin(rad(-v.rot));
  v.x = (qx * co - qy * si + iw / 2) / iw; v.y = (qx * si + qy * co + ih / 2) / ih;
  v.z = ratio / Math.max(1e-6, w * RW) / phCover(v, ratio).s0;
  phClamp(v, ratio);
}
function phBody() {
  const ph = DE.ph; if (!ph) return {};
  return { photo_id: ph.pid, adjust: ph.look, crop: phCrop(), rotate: ph.v.rot, swap: phSwap(), name: ph.name ?? null };
}
function phModeUI() {
  const on = !!DE.ph;
  $("#deRail [data-rail=photo]").hidden = !on;
  for (const id of ["#deSave", "#deCopy"]) $(id).hidden = on || (id === "#deCopy" && !DE.id);
  if (on) $("#deDelete").hidden = true;
  $("#deDone").hidden = $("#deDoneSheet").hidden = !on;
  $("#deSize").disabled = $("#dePhoto").disabled = on;
  if (on) {
    $("#deSize").value = DE.ph.product;
    if (![...$("#dePhoto").options].some((o) => +o.value === DE.ph.pid)) $("#dePhoto").insertAdjacentHTML("beforeend", `<option value="${DE.ph.pid}">Photo #${DE.ph.pid}</option>`);
    $("#dePhoto").value = DE.ph.pid;
    $("#deTitle").textContent = `Photo #${DE.ph.pid} · crop, turn, colour, words and stickers`;
    DE.rail = "photo";
  } else if (DE.rail === "photo") DE.rail = "elements";
}
const PH_SLIDERS = [["brightness", "Brightness", 0.5, 1.6, 0.02], ["contrast", "Contrast", 0.5, 1.6, 0.02], ["saturation", "Colour", 0, 2, 0.02], ["warmth", "Warmth", -40, 40, 1], ["sharpness", "Sharpness", 0, 2.5, 0.05]];
function phPanel() {
  const ph = DE.ph, v = ph.v, L = ph.look;
  const q = Math.round(v.rot / 90), fine = Math.round((v.rot - q * 90) * 10) / 10;
  return `<h3>Photo</h3>
    <div class="ph-sec"><b>Crop &amp; zoom</b>
      <div class="ph-row"><button class="soft icon-btn" data-phact="zout" title="Zoom out">−</button><input type="range" data-ph="z" min="1" max="8" step="0.01" value="${v.z}"><button class="soft icon-btn" data-phact="zin" title="Zoom in">+</button><b class="ph-val">${Math.round(v.z * 100)}%</b></div>
      <div class="ph-row"><span class="nudge"><button data-phact="left" title="Show more of the left">←</button><button data-phact="up" title="Up">↑</button><button data-phact="down" title="Down">↓</button><button data-phact="right" title="Right">→</button></span>
        <button class="soft" data-phact="centre">Centre</button><button class="soft" data-phact="fit" title="The whole frame filled, centred, no zoom">Fit</button></div>
      <label class="de-check"><input type="checkbox" data-ph="pan" ${ph.pan ? "checked" : ""}> Drag on the photo moves the picture inside its frame</label>
    </div>
    <div class="ph-sec"><b>Turn</b>
      <div class="ph-row"><button class="soft icon-btn" data-phact="rotl" title="Turn left 90°">⟲</button><input type="range" data-ph="rot" min="-45" max="45" step="0.5" value="${fine}"><button class="soft icon-btn" data-phact="rotr" title="Turn right 90°">⟳</button><b class="ph-val">${Math.round(v.rot * 10) / 10}°</b></div>
      <div class="ph-row"><button class="ghost" data-phact="straight">Straight</button></div>
    </div>
    <div class="ph-sec"><b>Colour</b>
      <div class="ph-looks">${Object.keys(LOOK_NAME).map((k) => `<button data-phlook="${k}" class="${L.preset === k ? "on" : ""}">${esc(LOOK_NAME[k])}</button>`).join("")}</div>
      <label class="de-range"><span>Auto fix</span><input type="range" data-ph="auto" min="0" max="1" step="0.05" value="${L.auto === true ? 1 : +(L.auto || 0)}"><b>${Math.round((L.auto === true ? 1 : +(L.auto || 0)) * 100)}%</b></label>
      ${PH_SLIDERS.map(([k, t, mn, mx, st]) => `<label class="de-range"><span>${t}</span><input type="range" data-ph="${k}" min="${mn}" max="${mx}" step="${st}" value="${L[k] ?? NEUTRAL[k]}"><b>${(+(L[k] ?? NEUTRAL[k])).toFixed(k === "warmth" ? 0 : 2)}</b></label>`).join("")}
      <label class="de-range"><span>Skin brighten</span><input type="range" data-ph="skin" min="0" max="100" step="1" value="${+(L.skin || 0)}"><b>${+(L.skin || 0)}</b></label>
      <label class="de-range"><span>Background blur</span><input type="range" data-ph="blur" min="0" max="100" step="1" value="${+(L.blur || 0)}"><b>${+(L.blur || 0)}</b></label>
      <div class="ph-row"><button class="soft" data-phact="lookreset">Reset colour</button></div>
    </div>
    <p class="muted small">Words: <b>Text</b>. Stickers and shapes: <b>Elements</b>. Frame colour: <b>Background</b>. Click the photo to make its frame bigger, smaller or round.</p>`;
}
function phChanged(view = true, delay = 120) {
  if (view) DE.ph.viewDirty = true;
  DE.dirty = true;
  changed({ delay });
  const vals = $$("#deDrawer .ph-val");
  if (vals[0]) vals[0].textContent = `${Math.round(DE.ph.v.z * 100)}%`;
  if (vals[1]) vals[1].textContent = `${Math.round(DE.ph.v.rot * 10) / 10}°`;
}
function phTurn(deg, abs = false) {
  remember("ph-turn");
  DE.ph.v.rot = normDeg(abs ? deg : DE.ph.v.rot + deg);
  DE.boxes = {}; fitStage();
  phChanged(); renderRail();
}
function phPan(dx, dy) {  // a move on the screen (px): the picture follows
  const ph = DE.ph, v = ph.v, ratio = phRatio(), { s0 } = phCover(v, ratio), sc = s0 * v.z;
  const b = DE.d.photo.box, winW = Math.max(1, $("#deCanvas").clientWidth * b[2]);
  const k = ratio / sc / winW;  // photo pixels per screen pixel
  const co = Math.cos(rad(-v.rot)), si = Math.sin(rad(-v.rot));
  v.x -= ((dx * co - dy * si) * k) / ph.iw; v.y -= ((dx * si + dy * co) * k) / ph.ih;
  phClamp(v, ratio);
}
function phPanStart(e) {
  remember("ph-pan");
  const cvs = $("#deCanvas"); cvs.setPointerCapture(e.pointerId);
  let x = e.clientX, y = e.clientY;
  cvs.classList.add("ph-panning");
  const move = (ev) => { phPan(ev.clientX - x, ev.clientY - y); x = ev.clientX; y = ev.clientY; phChanged(true, 60); };
  const up = () => { cvs.removeEventListener("pointermove", move); cvs.removeEventListener("pointerup", up); cvs.removeEventListener("pointercancel", up); cvs.classList.remove("ph-panning"); phChanged(true, 0); };
  cvs.addEventListener("pointermove", move); cvs.addEventListener("pointerup", up); cvs.addEventListener("pointercancel", up);
  e.stopPropagation();
}
$("#deDrawer").addEventListener("input", (e) => {
  const k = e.target.dataset.ph; if (!k || !DE.ph) return;
  const ph = DE.ph, val = e.target.type === "checkbox" ? e.target.checked : +e.target.value;
  if (k === "pan") { ph.pan = val; $("#deCanvas").classList.toggle("ph-pan", val); return; }
  if (k === "z") { remember("ph-z"); ph.v.z = val; return phChanged(); }
  if (k === "rot") { const q = Math.round(ph.v.rot / 90); ph.v.rot = normDeg(q * 90 + val); remember("ph-rot"); DE.boxes = {}; fitStage(); return phChanged(); }
  remember("ph-look-" + k);
  ph.look[k] = val; const out = e.target.nextElementSibling;
  if (out) out.textContent = k === "auto" ? `${Math.round(val * 100)}%` : k === "skin" || k === "blur" ? String(val) : val.toFixed(k === "warmth" ? 0 : 2);
  phChanged(false, 220);
});
$("#deDrawer").addEventListener("click", (e) => {
  if (!DE.ph) return;
  const lk = e.target.closest("[data-phlook]");
  if (lk) { remember(); DE.ph.look.preset = lk.dataset.phlook; $$("#deDrawer [data-phlook]").forEach((b) => b.classList.toggle("on", b === lk)); return phChanged(false, 0); }
  const a = e.target.closest("[data-phact]")?.dataset.phact; if (!a) return;
  const v = DE.ph.v, step = 40;
  if (a === "zin" || a === "zout") { remember("ph-z"); v.z *= a === "zin" ? 1.15 : 1 / 1.15; phClamp(v, phRatio()); renderRail(); return phChanged(); }
  if (a === "rotl") return phTurn(-90);
  if (a === "rotr") return phTurn(90);
  if (a === "straight") return phTurn(Math.round(v.rot / 90) * 90, true);
  if (a === "centre") { remember(); v.x = 0.5; v.y = 0.5; return phChanged(); }
  if (a === "fit") { remember(); v.x = 0.5; v.y = 0.5; v.z = 1; renderRail(); return phChanged(); }
  if (a === "lookreset") { remember(); DE.ph.look = { ...NEUTRAL }; renderRail(); return phChanged(false, 0); }
  const d = { left: [step, 0], right: [-step, 0], up: [0, step], down: [0, -step] }[a];
  if (d) { remember("ph-move"); phPan(...d); phChanged(); }
});
async function openPhotoStudio(pid) {
  const p = S.photos.get(+pid);
  if (!p || !p.orig_path) return toast("This photo is still arriving");
  await loadDesigns();
  const prod = products()[p.product] || activeProduct();
  if (!prod) return toast("No size for this photo");
  const own = p.design && p.design !== "none" ? designById(p.design) : null;
  const sized = !own && p.design !== "none" && prod.design ? designById(prod.design) : null;
  let base = own || sized;
  if (!base) {  // no design yet: the size's own white space round the photo, nothing else
    const [w, h] = prod.size_in, [t, r, b, l] = prod.frame_in || [0, 0, 0, 0], bd = +prod.border_in || 0;
    base = { name: "Photo", bg: { color: prod.fit_background || "#ffffff" }, decor: [], texts: [],
      photo: { box: [(l + bd) / w, (t + bd) / h, Math.max(0.1, (w - l - r - 2 * bd) / w), Math.max(0.1, (h - t - b - 2 * bd) / h)], radius: 0, border: 0, shape: "rect" } };
  }
  base = clone(base); base.id = own ? base.id : ""; delete base.builtin;
  // the photo's size on screen (for crop maths)
  const img = new Image();
  await new Promise((ok) => { img.onload = img.onerror = ok; img.src = `/media/preview/${p.id}`; });
  const ph = { pid: p.id, product: p.product in products() ? p.product : S.settings?.config?.active_product,
    iw: img.naturalWidth || 1200, ih: img.naturalHeight || 800, look: { ...NEUTRAL, ...(p.adjust || defaultLook()) },
    v: { z: 1, x: 0.5, y: 0.5, rot: normDeg(p.rotate || 0) }, crop: p.crop || null, viewDirty: false, pan: false, name: p.name || "" };
  await openDesignEditor(null, base, ph);
  if (p.crop) { phFromCrop(p.crop); DE.ph.viewDirty = true; }
  fitStage(); renderRail(); dePreview(0);
}
async function phDone(addToSheet) {
  const ph = DE.ph; if (!ph) return;
  const b = { design: DE.d, adjust: ph.look, rotate: ph.v.rot, crop: phCrop(), print_copies: addToSheet ? (S.copies?.[ph.pid] || 1) : 0 };
  try {
    $("#deDone").disabled = $("#deDoneSheet").disabled = true;
    await api(`/api/photos/${ph.pid}/studio`, { json: b });
    await loadDesigns(true);
    DE.dirty = false;
    $("#designEditor").classList.remove("open");
    if (addToSheet) followProduct?.(ph.product);
    toast(`Photo #${ph.pid} saved${addToSheet ? " and added to the sheet" : ""}. It is back in Live photos.`, "info");
    if (S.page !== "live") go("live");
    setTimeout(() => { const card = document.querySelector(`#grid .card[data-id="${ph.pid}"]`); card?.scrollIntoView({ block: "center", behavior: "smooth" }); card?.classList.add("flash"); setTimeout(() => card?.classList.remove("flash"), 1600); }, 500);
  } catch (err) { $("#deNote").textContent = err.message; }
  finally { $("#deDone").disabled = $("#deDoneSheet").disabled = false; }
}
$("#deDone").onclick = () => phDone(false);
$("#deDoneSheet").onclick = () => phDone(true);
