/* Dear Moments motion: smooth, springy, interactive animation for the whole dashboard.
   Only transform and opacity are animated (the GPU does them, the page never re-lays out),
   everything is driven by one requestAnimationFrame at a time, and people who ask their
   computer for less motion get none of it. */
"use strict";
const M = (() => {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const calm = () => reduced.matches;
  const SPRING = "cubic-bezier(.34,1.4,.5,1)";   // a short spring with a small overshoot
  const OUT = "cubic-bezier(.2,.9,.25,1)";       // fast start, soft landing
  const raf = (fn) => requestAnimationFrame(fn);

  /* ---------- gliding highlight under the chosen item (menu, tabs, segmented buttons) ---------- */
  const gliders = new WeakMap();
  function glider(box, sel = "button, a", on = "on") {
    if (!box || gliders.has(box)) return;
    const g = document.createElement("i");
    g.className = "glider";
    g.setAttribute("aria-hidden", "true");
    box.classList.add("has-glider");
    box.prepend(g);
    let first = true, queued = false;
    const place = () => {
      queued = false;
      if (g.parentNode !== box) { box.prepend(g); first = true; }  // the box was re-drawn: put the highlight back
      const cur = [...box.querySelectorAll(sel)].find((el) => el.classList.contains(on) && !el.hidden && el.offsetParent);
      if (!cur || !box.offsetParent) { g.style.opacity = "0"; return; }
      const x = cur.offsetLeft, y = cur.offsetTop, w = cur.offsetWidth, h = cur.offsetHeight;
      if (first || calm()) g.style.transition = "none";
      g.style.opacity = "1";
      g.style.width = w + "px"; g.style.height = h + "px";
      g.style.transform = `translate3d(${x}px, ${y}px, 0)`;
      if (first || calm()) { void g.offsetWidth; g.style.transition = ""; first = false; }
    };
    const later = () => { if (!queued) { queued = true; raf(place); } };
    new MutationObserver(later).observe(box, { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "hidden"] });
    new ResizeObserver(later).observe(box);
    gliders.set(box, later);
    later();
  }
  function glideAll(root = document) {
    for (const el of root.querySelectorAll(".seg, .tabs, #nav, .sheet-tabs")) {
      glider(el, el.id === "nav" ? "a" : "button");
    }
  }

  /* ---------- windows zoom open from the point you clicked (like macOS) ---------- */
  let px = innerWidth / 2, py = innerHeight / 2;
  document.addEventListener("pointerdown", (e) => { px = e.clientX; py = e.clientY; }, { passive: true, capture: true });
  function windows() {
    for (const m of document.querySelectorAll(".modal")) {
      const d = m.querySelector(".dialog");
      if (!d || d._win) continue;
      d._win = true;
      new MutationObserver(() => {
        const open = m.classList.contains("open");
        if (open === m._wasOpen) return;
        m._wasOpen = open;
        if (!open) return;
        // the dialog's own box (offsets ignore its transform): the zoom starts at the click
        d.style.setProperty("--ox", `${Math.round(px - d.offsetLeft)}px`);
        d.style.setProperty("--oy", `${Math.round(py - d.offsetTop)}px`);
      }).observe(m, { attributes: true, attributeFilter: ["class"] });
      // window buttons: the red one closes
      const head = d.querySelector("header"), x = head?.querySelector("[data-close]");
      if (head && x && !head.querySelector(".lights")) {
        const l = document.createElement("span");
        l.className = "lights";
        l.innerHTML = '<i class="r" title="Close (Esc)">×</i><i class="y"></i><i class="g"></i>';
        l.firstChild.addEventListener("click", () => x.click());
        head.prepend(l);
      }
    }
  }

  /* ---------- toolbar turns to frosted glass once the page scrolls ---------- */
  let scrollQ = false;
  function toolbar() {
    scrollQ = false;
    document.querySelector(".topbar")?.classList.toggle("scrolled", scrollY > 6);
  }
  addEventListener("scroll", () => { if (!scrollQ) { scrollQ = true; raf(toolbar); } }, { passive: true });

  /* ---------- 3D tilt and light that follow the mouse ---------- */
  // a gentle, tvOS-like lift: only photos and designs
  const TILT = { ".card": 2.5, ".dz-card": 3 };
  const tiltSel = Object.keys(TILT).join(",");
  let tiltEl = null, tx = 0, ty = 0, tiltQueued = false;
  function tiltFrame() {
    tiltQueued = false;
    if (!tiltEl) return;
    const r = tiltEl.getBoundingClientRect();
    const px = (tx - r.left) / r.width, py = (ty - r.top) / r.height;
    const max = tiltEl._tilt || 4;
    tiltEl.style.setProperty("--rx", `${((0.5 - py) * max).toFixed(2)}deg`);
    tiltEl.style.setProperty("--ry", `${((px - 0.5) * max).toFixed(2)}deg`);
    tiltEl.style.setProperty("--mx", `${(px * 100).toFixed(1)}%`);
    tiltEl.style.setProperty("--my", `${(py * 100).toFixed(1)}%`);
  }
  function leave(el) {
    if (!el) return;
    el.classList.remove("tilting");
    el.style.removeProperty("--rx"); el.style.removeProperty("--ry");
  }
  document.addEventListener("pointermove", (e) => {
    if (calm() || e.pointerType !== "mouse") return;
    const el = e.target.closest(tiltSel);
    if (el !== tiltEl) {
      leave(tiltEl);
      tiltEl = el;
      if (el) {
        for (const [s, deg] of Object.entries(TILT)) if (el.matches(s)) { el._tilt = deg; break; }
        el.classList.add("tilt", "tilting");
      }
    }
    if (!el) return;
    tx = e.clientX; ty = e.clientY;
    if (!tiltQueued) { tiltQueued = true; raf(tiltFrame); }
  }, { passive: true });
  document.addEventListener("pointerleave", () => { leave(tiltEl); tiltEl = null; });

  /* ---------- numbers that count up to their new value ---------- */
  const shown = new Map();
  function parseNum(t) { const m = String(t).replace(/,/g, "").match(/-?\d+(\.\d+)?/); return m ? parseFloat(m[0]) : null; }
  function countUp(el, key) {
    const text = el.textContent, to = parseNum(text);
    const from = shown.has(key) ? shown.get(key) : (calm() ? to : 0);
    shown.set(key, to);
    if (to == null || from == null || from === to || calm()) return;
    const decimals = (String(text).split(".")[1] || "").replace(/\D.*/, "").length;
    const fmt = (v) => text.replace(/-?[\d,]+(\.\d+)?/, Number(v).toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: decimals }));
    const t0 = performance.now(), dur = Math.min(900, 380 + Math.abs(to - from) * 8);
    const step = (now) => {
      const k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 4);
      el.textContent = fmt(from + (to - from) * e);
      if (k < 1) raf(step); else el.textContent = text;
    };
    el.textContent = fmt(from);
    raf(step);
    el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump");
  }
  function countAll(root, prefix) { [...root.querySelectorAll("b")].forEach((b, i) => countUp(b, `${prefix}:${i}`)); }

  /* ---------- a photo flies from its card onto the sheet ---------- */
  function fly(fromEl, toEl, { scaleTo = 0.18, arc = -80, dur = 720, rotate = 0, fade = 0.35, onLand } = {}) {
    if (!fromEl || !toEl || calm()) { onLand?.(); return; }
    const a = fromEl.getBoundingClientRect(), b = toEl.getBoundingClientRect();
    if (!a.width || !b.width) { onLand?.(); return; }
    const ghost = fromEl.cloneNode(true);
    ghost.className = "fly-ghost";
    ghost.removeAttribute("id");
    Object.assign(ghost.style, { left: a.left + "px", top: a.top + "px", width: a.width + "px", height: a.height + "px" });
    document.body.appendChild(ghost);
    const dx = b.left + b.width / 2 - (a.left + a.width / 2), dy = b.top + b.height / 2 - (a.top + a.height / 2);
    const s = Math.min(1, scaleTo);
    const anim = ghost.animate([
      { transform: "translate3d(0,0,0) scale(1) rotate(0deg)", opacity: 1, offset: 0 },
      { transform: `translate3d(${dx * 0.45}px, ${dy * 0.45 + arc}px, 0) scale(${(1 + s) / 1.6}) rotate(${rotate / 2}deg)`, opacity: 1, offset: 0.5 },
      { transform: `translate3d(${dx}px, ${dy}px, 0) scale(${s}) rotate(${rotate}deg)`, opacity: fade, offset: 1 },
    ], { duration: dur, easing: "cubic-bezier(.45,0,.2,1)" });
    anim.onfinish = () => { ghost.remove(); catchIt(toEl); onLand?.(); };
  }
  function catchIt(el) { if (!el || calm()) return; el.classList.remove("catch"); void el.offsetWidth; el.classList.add("catch"); }
  function photoToSheet(card) {
    const img = card?.querySelector(".img img") || card?.querySelector(".img");
    const target = document.querySelector("#sheetList .sc-img") || document.querySelector("#sheetPanel");
    const onLive = typeof S === "undefined" || S.page === "live";
    if (onLive && img && target) fly(img, target, { scaleTo: 0.22, arc: -90, dur: 700 });
  }
  function sheetToPrinter(sheetCard) {
    const img = sheetCard?.querySelector(".sc-img img");
    const target = document.querySelector("#printerChips .chip") || document.querySelector("#nav a[data-page='queue']");
    if (img && target) fly(img, target, { scaleTo: 0.12, arc: -140, dur: 820, rotate: -12, fade: 0 });
  }

  /* ---------- swap HTML without a flash: new pictures are ready before they show ---------- */
  async function swap(box, html, key) {
    const tmp = document.createElement("div");
    tmp.innerHTML = html;
    const imgs = [...tmp.querySelectorAll("img")];
    const token = (box._swap = (box._swap || 0) + 1);
    await Promise.race([
      Promise.all(imgs.map((im) => { const p = new Image(); p.src = im.getAttribute("src"); return p.decode().catch(() => {}); })),
      new Promise((r) => setTimeout(r, 1200)),
    ]);
    if (token !== box._swap) return false;  // a newer update arrived meanwhile
    const oldCards = box.children.length;
    box.replaceChildren(...tmp.childNodes);
    if (key !== undefined) box.dataset.key = key;
    if (!calm() && oldCards) box.querySelectorAll(".sc-img").forEach((el) => catchIt(el));
    return true;
  }

  /* ---------- toasts leave smoothly ---------- */
  function out(el, ms = 260) {
    if (!el || el._leaving) return;
    el._leaving = true;
    if (calm()) { el.remove(); return; }
    el.classList.add("out");
    setTimeout(() => el.remove(), ms);
  }

  /* ---------- entry stagger for cards shown at once ---------- */
  function stagger(els, step = 28, max = 18) {
    if (calm()) return;
    let i = 0;
    for (const el of els) {
      if (el.hidden) continue;
      el.style.setProperty("--d", `${Math.min(i++, max) * step}ms`);
      el.classList.remove("enter"); void el.offsetWidth; el.classList.add("enter");
      el.addEventListener("animationend", () => { el.classList.remove("enter"); el.style.removeProperty("--d"); }, { once: true });
    }
  }
  function arrive(el) {
    if (calm() || !el) return;
    el.classList.add("arrive");
    el.addEventListener("animationend", (e) => { if (e.animationName === "arrive") el.classList.remove("arrive"); });
  }

  /* ---------- splash: the logo springs in while the first data loads ---------- */
  function ready() {
    const sp = document.getElementById("splash");
    if (!sp || sp._done) return;
    sp._done = true;
    document.documentElement.classList.add("booted");
    sp.classList.add("done");
    setTimeout(() => sp.remove(), calm() ? 0 : 650);
  }
  setTimeout(ready, 2500);  // never keep anyone waiting for it

  document.addEventListener("DOMContentLoaded", () => {
    windows(); toolbar();
    glideAll();
    // new segmented controls and tabs appear when pages render
    let q = false;
    new MutationObserver(() => { if (!q) { q = true; raf(() => { q = false; glideAll(); }); } })
      .observe(document.querySelector("main") || document.body, { childList: true, subtree: true });
    for (const m of document.querySelectorAll(".modal")) glideAll(m);
  });

  return { calm, glider, glideAll, countUp, countAll, fly, catchIt, photoToSheet, sheetToPrinter, swap, out, stagger, arrive, ready, SPRING, OUT };
})();
