/* Dear Moments · demo tour (the ⓘ button). Walks through the app page by page with a spotlight
   and a short note at each step. Changes nothing; works fully offline. */
"use strict";
(() => {
  const STEPS = [
    { page: "live", sel: "#nav", title: "Welcome to Dear Moments",
      text: "This short tour shows where everything is. Nothing is changed while you look around. Use the arrow keys or Next." },
    { page: "live", sel: "#grid", fallback: ".grid-wrap, #page-live", title: "Live photos",
      text: "Every photo from the camera, phones and customers lands here within seconds, with no internet needed." },
    { page: "live", sel: "#grid .card .actions", title: "One photo",
      text: "<b>Print</b> puts it on the sheet. <b>Edit</b> changes colour and crop: zoom, turn, pinch and move the picture. <b>✦</b> opens it in the design studio for words, stickers and frames." },
    { page: "live", sel: "#sheetPanel", title: "The sheet being filled",
      text: "See the sheet exactly as it prints. Drag any photo to any place: a grid helps you line it up. The arrows move the picked photo, or all of them. Press <b>Print</b> when you are ready." },
    { page: "live", sel: "#modeSeg", title: "Auto print or approve",
      text: "<b>Auto print</b>: every photo goes on a sheet by itself. <b>Approve first</b>: you choose which photos print." },
    { page: "live", sel: "#printerChips", fallback: ".topbar", title: "Printers",
      text: "A green dot means ready. Click a printer to pause or resume it. If a printer is asleep the sheet still goes to Windows and prints when it wakes." },
    { page: "queue", sel: "#jobs", title: "Print queue · recent sheets",
      text: "Every printed sheet, with <b>PDF</b> download, <b>⟳ Reprint</b> (same sheet again, not counted twice in sales), <b>Retry</b> and delete." },
    { page: "sales", sel: "#salesKpis", fallback: "#page-sales", title: "Sales",
      text: "Pieces, sheets and money for this event, per size and per phone or camera. Download it for Excel." },
    { page: "products", sel: "#editor", title: "Sizes & sheets",
      text: "Each magnet or photo size: paper, white space round the photo, cutting lines and a border line on any side at the distance you want, so cutting is easy." },
    { page: "designs", sel: "#dzPhotos", fallback: "#page-designs", title: "Designs",
      text: "Frames, words and decorations for every size. Open any live photo here to edit it with every studio tool, then <b>Done</b> sends it back to Live photos." },
    { page: "print", sel: "#page-print .panel", fallback: "#page-print", title: "Printing",
      text: "Pick the printer, paper, quality, copies and the print test. Tune the size and position if a printer prints a little off." },
    { page: "devices", sel: "#page-devices .panel", fallback: "#page-devices", title: "Phones & cameras",
      text: "The stall Wi-Fi, the QR code for staff phones, the Canon camera over Wi-Fi and the hot folder." },
    { page: "customers", sel: "#page-customers .panel", fallback: "#page-customers", title: "Customers",
      text: "A QR poster: customers send photos from their own gallery, on the stall Wi-Fi or on their mobile data." },
    { page: "events", sel: "#eventsList", fallback: "#page-events", title: "Events",
      text: "Start a new event for each function. Each keeps its own photos, sheets and sales. <b>✎ Edit</b> renames it, 🗑 deletes an old one." },
    { page: "locations", sel: "#locList", fallback: "#page-locations", title: "Locations: your other stalls",
      text: "Watch your team's stalls live over the internet and print on <b>their</b> printers. At a stall, switch on <b>control from far away</b> and send its invite here." },
    { page: "settings", sel: "#page-settings .panel", fallback: "#page-settings", title: "Settings",
      text: "Event details, the default photo look, phone uploads, the PIN and colours, and one-click updates." },
    { page: "live", sel: "#tourBtn", title: "That's it!",
      text: "Open this tour any time with the <b>ⓘ</b> button. Press <b>?</b> to see the keyboard shortcuts." },
  ];
  const T = { i: 0, on: false, timer: 0 };
  const el = (html) => { const d = document.createElement("div"); d.innerHTML = html.trim(); return d.firstChild; };
  let block, spot, tip;

  function build() {
    if (tip) return;
    block = el('<div class="tour-block" id="tourBlock"></div>');
    spot = el('<div class="tour-spot" id="tourSpot"></div>');
    tip = el(`<div class="tour-tip" id="tourTip" role="dialog" aria-live="polite">
      <div class="tour-top"><span class="tour-n" id="tourN"></span><button class="ghost tour-x" id="tourSkip" title="End the tour (Esc)">✕</button></div>
      <h3 id="tourTitle"></h3><p id="tourText"></p>
      <div class="tour-dots" id="tourDots"></div>
      <div class="tour-btns"><button class="soft" id="tourBack">Back</button><div class="grow"></div><button class="primary" id="tourNext">Next</button></div>
    </div>`);
    document.body.append(block, spot, tip);
    tip.querySelector("#tourBack").onclick = () => show(T.i - 1);
    tip.querySelector("#tourNext").onclick = () => (T.i >= STEPS.length - 1 ? end(true) : show(T.i + 1));
    tip.querySelector("#tourSkip").onclick = () => end(false);
    tip.querySelector("#tourDots").onclick = (e) => { const b = e.target.closest("[data-i]"); if (b) show(+b.dataset.i); };
    block.onclick = () => tip.classList.remove("nudge") || requestAnimationFrame(() => tip.classList.add("nudge"));
    window.addEventListener("resize", () => T.on && place());
    document.addEventListener("keydown", (e) => {
      if (!T.on) return;
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); end(false); }
      else if (e.key === "ArrowRight" || e.key === "Enter") { e.preventDefault(); e.stopPropagation(); T.i >= STEPS.length - 1 ? end(true) : show(T.i + 1); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); e.stopPropagation(); show(T.i - 1); }
    }, true);
  }
  function target(st) {
    for (const sel of [st.sel, st.fallback].filter(Boolean)) {
      for (const one of sel.split(",")) {
        const node = document.querySelector(one.trim());
        if (node && node.getClientRects().length && node.offsetWidth > 0) return node;
      }
    }
    return null;
  }
  function place() {
    const st = STEPS[T.i], node = target(st);
    const vw = innerWidth, vh = innerHeight, pad = 8;
    let r = node ? node.getBoundingClientRect() : null;
    if (r) {  // keep the spotlight on screen for very tall parts
      const top = Math.max(8, r.top - pad), bottom = Math.min(vh - 8, r.bottom + pad);
      r = { left: Math.max(8, r.left - pad), top, width: Math.min(vw - 16, r.width + 2 * pad), height: Math.max(40, bottom - top) };
      Object.assign(spot.style, { left: r.left + "px", top: r.top + "px", width: r.width + "px", height: r.height + "px", opacity: 1 });
    } else Object.assign(spot.style, { left: vw / 2 + "px", top: vh / 2 + "px", width: "0px", height: "0px", opacity: 1 });
    const tw = Math.min(340, vw - 24), th = tip.offsetHeight || 200;
    let x, y;
    if (!r) { x = (vw - tw) / 2; y = (vh - th) / 2; }
    else if (r.left + r.width + tw + 24 < vw && r.width < vw * 0.55) { x = r.left + r.width + 16; y = r.top; }  // right of it
    else if (r.top + r.height + th + 20 < vh) { x = r.left; y = r.top + r.height + 14; }  // below
    else if (r.top - th - 14 > 0) { x = r.left; y = r.top - th - 14; }  // above
    else { x = vw - tw - 16; y = vh - th - 16; }  // over it, in a corner
    x = Math.max(12, Math.min(vw - tw - 12, x)); y = Math.max(12, Math.min(vh - th - 12, y));
    Object.assign(tip.style, { left: x + "px", top: y + "px", width: tw + "px" });
  }
  function show(i) {
    if (i < 0 || i >= STEPS.length) return;
    T.i = i;
    const st = STEPS[i];
    tip.querySelector("#tourN").textContent = `${i + 1} of ${STEPS.length}`;
    tip.querySelector("#tourTitle").textContent = st.title;
    tip.querySelector("#tourText").innerHTML = st.text;
    tip.querySelector("#tourBack").disabled = i === 0;
    tip.querySelector("#tourNext").textContent = i === STEPS.length - 1 ? "Finish" : "Next";
    tip.querySelector("#tourDots").innerHTML = STEPS.map((_, k) => `<button data-i="${k}" class="${k === i ? "on" : ""}" title="Step ${k + 1}"></button>`).join("");
    tip.classList.remove("in"); void tip.offsetWidth; tip.classList.add("in");
    const pageChange = typeof S !== "undefined" && S.page !== st.page;
    if (pageChange && typeof go === "function") go(st.page);
    clearTimeout(T.timer);
    T.timer = setTimeout(() => {
      const node = target(st);
      const r = node?.getBoundingClientRect();
      if (r && (r.top < 60 || r.bottom > innerHeight - 40) && r.height < innerHeight * 0.8) node.scrollIntoView({ block: "center", behavior: "smooth" });
      place(); setTimeout(place, 320);
    }, pageChange ? 380 : 30);
    place();
  }
  function start() {
    build();
    document.querySelectorAll(".modal.open").forEach((m) => m.classList.remove("open"));
    T.on = true;
    document.documentElement.classList.add("touring");
    block.hidden = spot.hidden = tip.hidden = false;
    show(0);
    localStorage.setItem("dm-tour-seen", "1");
    document.getElementById("tourBtn")?.classList.remove("pulse");
  }
  function end(done) {
    T.on = false;
    document.documentElement.classList.remove("touring");
    block.hidden = spot.hidden = tip.hidden = true;
    if (done && typeof toast === "function") toast("Tour finished. The ⓘ button starts it again.", "info");
  }
  window.startTour = start;
  const hook = () => {
    document.getElementById("tourBtn")?.addEventListener("click", start);
    document.getElementById("navTour")?.addEventListener("click", start);
    if (!localStorage.getItem("dm-tour-seen")) document.getElementById("tourBtn")?.classList.add("pulse");
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", hook); else hook();
})();
