---
name: dear-moments
description: Build, fix, test and release Dear Moments (repo nanitdr006/stallsync), the offline Windows app for a live magnet photo stall that pulls photos from a Canon camera and phones without internet and prints magnet sheets. Use whenever the user mentions Dear Moments, StallSync, the magnet stall app, its dashboard, printing, sheets, designs, phone camera, customer QR upload, or asks for a new version or a bug fix.
---

# Dear Moments (StallSync)

The owner runs a **live magnet photo stall** at events where there is often **no signal and no internet**.
Dear Moments runs on a **Windows laptop**: photos come in from a **Canon camera** (FTP over the stall Wi-Fi)
and **Android phones** (browser camera page), are cropped to magnet sizes, arranged on white sheets
(A4, A3, Letter, 4x6, custom) and printed live. Customers can also send photos from their own phone
with a QR code (on the stall Wi-Fi, or over mobile data through a Cloudflare link).

## Working with this user

- Write to them in **short, plain English**, no jargon. They are not a developer. Give step-by-step guides when they ask how to install or test.
- They test on the real stall laptop later; say clearly what you checked here and what is not yet checked on their laptop.
- Repo: public **`nanitdr006/stallsync`**. They authorised pushing **straight to `main`, no pull request**.
- Every release must keep working **fully offline**. Never add anything that needs the internet at the stall (no CDN fonts or scripts).
- Photo quality must stay **original**: phones and customers send the original file, sheets are saved at top quality and also as a PDF of the real paper size.
- **Print** goes to the printer at once. Full sheets **wait for Print** unless "auto print when full" is turned on.
- Do not use real brands' logos or fonts (e.g. the Apple-style look is a generic design language only).

## Where things are

Python package `stallsync/` (app name "Dear Moments"; `__version__` in `stallsync/__init__.py`):

| File | What it does |
|---|---|
| `main.py` | `Hub` (wires everything), tray app, single instance, event switching |
| `server.py` | FastAPI app: dashboard pages `/`, phone camera `/up`, customer page `/c`, `/login`, all `/api/...`, WebSocket; `FastText` gzip middleware; long cache for `/static/...?v=` |
| `config.py` | YAML config defaults, `deep_merge`, migrations (`config_version`) |
| `db.py` | SQLite (WAL) for photos, jobs, sales |
| `ingest.py` | hot folder watcher and photo processing |
| `ftp_server.py` | FTP for the Canon camera (port 2121, user `cam1`) |
| `layout.py` | sheet presets and automatic arrangement of any piece size |
| `imaging.py`, `designs.py` | crop, colour adjustments, designs/frames/text, sheet image |
| `pdfsheet.py` | PDF of each sheet at its real paper size |
| `printqueue.py`, `printing.py` | batching, several printers with failover, Windows/CUPS/folder printing |
| `internet.py` | Cloudflare tunnel for customers on mobile data |
| `updater.py` | one-click update from the latest GitHub Release |
| `selftest.py` | `--smoke-test` whole-app check |
| `poster.py`, `report.py` | printable QR poster, sales CSV |

Web (`web/`, plain HTML/CSS/JS, no build step): `dashboard.html`, `dashboard.js`, `style.css`,
`studio.js` (design editor; shares the page's global scope with `dashboard.js`, so never reuse a top-level name), `motion.js` (global `M`: gliders, count-up, fly photo-to-sheet / sheet-to-printer, swap, stagger, window zoom),
`upload.html` (phone camera), `customer.html` (customer QR upload). Brand files and the bundled Inter font are in `web/brand/`.
Fonts for designs in `fonts/`, design assets in `designs/assets/`.

Ports: dashboard 8080, phone live camera HTTPS 8443, customer internet link 8091.
Never commit `config.yaml` or `.stallsync_secret` (per laptop; the Cloudflare token lives in `config.yaml`).

## Dashboard rules (keep these when changing the UI)

- Menu groups: **Studio** (Live photos, Print queue, Sales), **Set up** (Sizes & sheets, Designs, Printing, Phones & cameras, Customers), **Manage** (Events, Locations, Settings).
- The stall Wi-Fi is set in **one place only** (Phones & cameras); other pages only show it.
- Apple-like look: accent colour from `:root[data-accent=...]` (coral default), theme light/dark/auto, colours through CSS variables (`--btn-bg`, `--field-bg`...) so dark mode has no specificity bugs.
- Animate only with `transform`/`opacity`; respect `prefers-reduced-motion`; don't replay entrance animations on re-rendered children (it looks like flicker).
- Every `$("#id")` used in `dashboard.js` must exist in `dashboard.html` (a test checks it).
- Keep it fast: target 60 fps, dashboard ready in under a second, hundreds of photos without lag.

## Test

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/python -m pytest -q tests
.venv/bin/python -m stallsync --smoke-test smoke.json
```

Read files in tests with `encoding="utf-8"` (Windows CI uses cp1252 otherwise).
For UI changes, run the app with demo data and check it in Playwright (Chromium is pre-installed in cloud sessions):
open every page, watch for JS errors, check light and dark, take screenshots at deviceScaleFactor 2 and send them to the user.

## Release

1. Bump `__version__` in `stallsync/__init__.py` (and add a line to **Version history** in `README.md`, plain words).
2. Commit and push to `main`.
3. GitHub Actions (`.github/workflows/build.yml`) tests on Linux and Windows, builds `DearMoments.exe` (PyInstaller, `packaging/stallsync.spec`), self-tests it including a real print to Microsoft Print to PDF, builds the Inno Setup installer (`packaging/installer.iss`) and publishes release `v<version>` with `DearMoments-Setup-<version>.exe` and `StallSync-Setup-<version>.exe`.
4. Check it: `gh api "repos/nanitdr006/stallsync/actions/runs?branch=main&per_page=1"` then `gh api repos/nanitdr006/stallsync/releases/latest`.
5. Tell the user: update with one click in **Settings → Updates**, or install the new `DearMoments-Setup-<version>.exe`.

## History so far

1.0 hot folder, camera FTP, phone upload, print queue · 2.0 several printers, events, PIN, sales ·
3.0 Windows installer + one-click updates, sheet presets and custom sizes · 3.1 new name and logo, sheet preview, photo colour editing, print settings, live phone camera ·
3.2 preview for every size, full sheets wait for Print, phone frame sizes · 3.3 designs, fonts, logo in sheet gaps, customer QR upload, poster ·
3.4 original quality, PDF of every sheet, instant print, customers over mobile data · 3.5 smooth animations, grouped menu, faster loading ·
3.6 Apple-style look and transitions, accent colour, automatic light/dark · 3.7 drag-and-drop design editor (`web/studio.js`), ready-made sizes (`sizelib.py`), white space per side, placement top/middle/bottom, cutting lines per piece, mixed sheet (key `_mix`), crop zoom and move, delete recent sheets, hot folder button, Canon EOS Utility Wi-Fi guide. · 3.8 reliable printing (retries, send timeout, offline-but-sent, failed sheets wait for Retry, driver settings cached), crop zoom/pinch/turn (`rotate` on photos), hand-placed pieces (`/api/sheet/move|nudge|reset_places`, job `boxes`), reprint (job `reprint_of`, not in sales), border lines per side (`cut_border`), events edit/delete, live photos in the studio (hidden designs `ph-<tag>-<id>`), demo tour (`web/tour.js`). · 3.8.1 a tab per size in Live photos (mixed sizes too, `tabSize` in the operator's unit), border line replaces cut marks (`cut_border.keep_marks`), cut marks in the size preview. · 3.9 Locations: control a stall from far away (`remote.py`: access code, one-time tickets, `dm_remote` cookie; the public internet app serves the whole dashboard only with that cookie and never the stall's own link/code/PIN/updates; `/api/locations` on the watching laptop), bigger sheet preview. · 3.10 people tools (`portrait.py`): background blur with an ONNX person model on OpenCV dnn (built-in `models/u2netp.onnx` + face guard; better `u2net_human_seg.onnx` downloaded to `<data>/models`, SHA-256 checked; masks cached per photo/turn/crop), skin brighten, `auto` is now a 0..1 strength, `tint` preset + colour, eye check (`/api/photos/{id}/full.jpg`, `/faces`).

Ideas not built yet (only if the user asks): a native Android app for staff phones (better camera, auto-send gallery photos, finds the laptop by itself, sideloaded APK built by CI), a customer QR gallery, cloud sync when internet is available.
