# StallSync: offline live photo-to-print for magnet stalls

Photos from your **Canon camera** and **Android phones** reach the stall laptop in about 1–3 seconds,
are cropped, laid out on a plain white sheet (A4, A3, 4×6… any size) automatically, and printed. **No internet or mobile signal is
needed.** Everything runs on a small Wi-Fi network you bring with you.

```
 Canon (USB cable) ──► hot folder ─┐
 Canon (Wi-Fi FTP) ──► FTP server ─┤                          ┌─► Printer
 Android (web page / Syncthing) ───┴─► StallSync on laptop ───┤
                                       crop + auto layout     └─► Dashboard (live)
```

---

## 1. What you need

| Item | Notes |
|---|---|
| Windows 10/11 laptop | i5 or better, SSD, 8–16 GB RAM |
| Travel Wi-Fi router | Any router that runs from a USB power bank. **No SIM needed.** Set a password. |
| Photo printer | Dye-sub (DNP, HiTi, Mitsubishi, Canon Selphy…). Install its Windows driver. |
| Canon camera | USB cable (best) and/or a model with Wi-Fi **FTP transfer** |
| Android phones | Chrome (upload page) or Syncthing (fully automatic) |

## 2. Install (one time, at home with internet)

1. Open **https://github.com/nanitdr006/stallsync/releases/latest** and download **`StallSync-Setup-x.y.z.exe`**.
2. Double-click it. Windows may say "Windows protected your PC": click **More info → Run anyway** (the app is not code-signed).
3. Click **Next** until it finishes. The installer:
   - installs the program in `C:\Program Files\StallSync`,
   - keeps your photos, events and settings in **`C:\StallSync`** (an update never touches this folder),
   - allows phones and cameras through the Windows firewall (no `allow_firewall.bat` needed),
   - adds a **StallSync** icon on the desktop and in the Start menu.
4. Open **StallSync**. Its dashboard opens in its own window, and a camera icon appears next to the clock (right-click it for *Open dashboard*, *Open StallSync folder*, *Quit*).

**Python is no longer needed.** If you used the Python version from Phase 1 or 2 in `C:\StallSync`, just run the installer: it uses the same `C:\StallSync` folder, so your `config.yaml`, events and photos are picked up and upgraded automatically (a backup is saved as `config.yaml.bak`). You can then delete the old `.venv` folder and `.bat` files there.

### Updating: one click

When the laptop has internet, StallSync checks for a new version by itself. If there is one, a green **NEW** badge appears on **Settings** and a banner says so.
Go to **Settings → Updates → Update now**. StallSync downloads the new installer, closes, installs it (Windows asks "Allow changes?": click **Yes**) and opens again in about a minute. Nothing else to download or copy.

## 3. Set up the stall network (one time)

1. Power the travel router and name the Wi-Fi, for example `STALL-NET`, with a password.
2. Connect the laptop to it. A **LAN cable** to the router is the most stable option.
3. In the router admin page, **reserve a fixed IP for the laptop** (for example `192.168.8.10`). Cameras and phones then always find it.
4. In Windows, set this Wi-Fi to **Private network**: Settings → Network → STALL-NET → Network profile → Private.
5. In StallSync **Settings**, enter the Wi-Fi name and password. The dashboard then shows a "scan to join Wi-Fi" QR code.

## 4. Connect the Canon camera

### Option A: USB tethering (fastest, most reliable, about 1 second)
1. Install **Canon EOS Utility** (free from Canon's website for your model).
2. Connect the camera by USB and start EOS Utility. Choose **Remote Shooting**.
3. Open **Preferences → Destination Folder** and set it to `C:\StallSync\hotfolder`.
4. In **Preferences → Linked Software**, choose **None**, so Digital Photo Professional doesn't open after every shot.
5. On the camera, set Image quality to **JPEG L or M**. RAW+JPEG also works: StallSync ignores the RAW files.

Every photo you shoot now appears on the dashboard and prints. (digiCamControl also works: set its session folder to the hot folder.)

### Option B: camera Wi-Fi FTP (no cable)
Many newer Canon bodies (for example the R5, R5 Mark II, R6 Mark II, R3 and R1) have built-in **FTP transfer**. Check your camera's manual. Menu names differ by model:
1. Camera menu → **Network settings → Connection settings → FTP transfer**.
2. Connect to the `STALL-NET` Wi-Fi.
3. FTP server address: **the laptop's IP** (shown on the dashboard under "Camera connections"). Port **2121**.
4. Passive mode **ON**, proxy **OFF**, login **cam1**, password **1234** (change these in `config.yaml` → `sources.ftp.users`).
5. Turn **Auto transfer** ON and set the image type to **JPEG only**.

Each camera gets its own login (cam1, cam2…), so the dashboard shows which camera took each photo.

### Option C: Canon without FTP
Use Canon **Camera Connect** on an Android phone with *Auto transfer* on, then forward from the phone with Syncthing (see 5B).

## 5. Connect Android phones

### A: Upload page (no install)
1. The phone joins `STALL-NET` (scan the Wi-Fi QR code on the dashboard).
2. When Android says **"This network has no internet access"**, choose **Stay connected**. If mobile data is on, turn it off, or Android may leave the Wi-Fi.
3. Scan the **upload QR code** on the dashboard (it opens `http://<laptop-ip>:8080/up`).
4. Press **Take a photo** or **Choose from gallery**. The phone shrinks the photo and sends it in about 1–2 seconds. If the Wi-Fi drops, it keeps the photo and retries by itself.

### B: Fully automatic (every photo taken goes to the laptop)
1. Install **Syncthing** for Windows on the laptop (syncthing.net) and **Syncthing-Fork** (F-Droid or Play Store) on each phone.
2. Pair the phone with the laptop (scan the device ID QR code). This works on the local Wi-Fi without internet.
3. On the phone, share the **Camera folder (DCIM/Camera)** as **Send only**.
4. On the laptop, accept it into `C:\StallSync\hotfolder\phone_ravi` (one sub-folder per phone, so the dashboard shows the name).
5. On the phone, turn off battery optimisation for Syncthing.

From then on, every photo the phone takes lands in the hot folder and prints. Only photos taken after the event started are picked up.

## 6. Printer

1. Install the printer driver (A4/A3 inkjet or laser for magnet sheets, or a 4×6 photo printer).
2. In StallSync **Settings → Printing**, tick it (or leave the Windows default ticked).
3. **Paper size → StallSync sets it** (recommended): each sheet is sent with its own paper size (A4, A3, Letter, 4×6 or your custom size), so you don't have to change the driver. Choose *Printer's own setting* if your driver must decide.
4. **Size on paper → Actual size** prints at the exact inches, so a 2×2 magnet is exactly 2×2 in. *Shrink to fit* makes everything slightly smaller to fit the printable area.
5. **Two or more printers:** tick them all. Each sheet goes to whichever printer is free. If one runs out of paper or ink, the others keep going.
6. Print a test sheet: set mode to **Approve first**, press **Print** on one photo, then **Print sheet now**. Measure one magnet with a ruler.

## 7. Using it at the event

The dashboard has a menu on the left:

| Page | What it is for |
|---|---|
| **Live photos** | Every photo as it arrives, with totals at the top and a bar showing how full the current sheet is. Per photo: number of pieces (− 1 +), **Print**, product, **Crop**, ✕ reject. |
| **Print queue** | One card per printer (ready, printing, paused, problem; pause or resume each), the sheet being filled, and recent sheets with a preview of exactly what was printed. Failed sheets: **Retry** or **Cancel**. |
| **Products & sheets** | Your magnet and print sizes (see below). |
| **Sales** | Amount for this event, pieces, sheets, a chart of pieces per hour, and breakdowns per product, phone/camera and printer. **Download CSV** opens in Excel. |
| **Events** | Start a new event (photos, sheets and sales start from zero) or open an earlier one to reprint. |
| **Phones & cameras** | QR codes for phones, connected devices, the Canon FTP details and **camera logins** (add one per camera; they work at once), and the USB hot folder. |
| **Settings** | Event, printing, photo colour, phones, PIN, light/dark theme, sounds, **Updates**. |

Top bar: event name, **Auto print / Approve first**, the product **new photos** are made as, printer status (click a printer to pause or resume it), **Print sheet now** and **Pause**.

**Dashboard PIN:** if customers can join your Wi-Fi, set a PIN in Settings. Phones can still open the upload page (`/up`) without it.

**Event folder contents** (`C:\StallSync\events\<event>`): `originals/` (untouched camera files), `processed/` (one magnet each), `sheets/` (what was printed), `stallsync.db`.

## 8. Products & sheets (sizes)

Every product is one magnet or print size, printed as the plain photo on a **white sheet** (no colours, frames or text unless you switch them on).

- **Piece size:** click a quick size (2×2, 2.5×2.5, 2×3, 2.5×3.5, 3×3, 3.5×3.5, 3×4, 4×6) or type any width and height. Switch units between **inch, mm and cm** at the top.
- **Paper:** A3, A3+, A4, A5, A6, Letter, Legal, Tabloid, 4×6, 5×7, 6×8, 8×10, 8×12 (each shown with inches and mm), or **Custom size**.
- **Auto arrange:** StallSync tries the sheet upright and sideways, and the pieces turned, and uses whatever fits the most. The big number on the right shows how many fit, with a live picture of the sheet. For example, on A4 with 0.2 in margins and 0.1 in gaps:

  | Magnet | Per A4 sheet | Per A3 sheet |
  |---|---|---|
  | 2 × 2 in | 15 | 35 |
  | 2.5 × 2.5 in | 12 | 24 |
  | 2 × 3 in | 10 | 25 |
  | 2.5 × 3.5 in | 9 | 18 |

- **Margin, gap, cut marks**, a small sheet number at the bottom, *Turn sheet* (best fit, portrait, landscape), or a **fixed grid** (columns × rows).
- **Photo options:** crop (faces kept in the middle, centre, or whole photo), a thin **white border** around each piece, print quality (DPI), turning the piece for landscape photos, and an optional PNG frame or text if you ever want them.
- **Price** per piece, used by Sales.
- **New product**, **Duplicate**, **Delete**, **Save**, or **Save & use for new photos**.

Other settings: colour style (natural, indoor, outdoor, warm, vivid, black and white) with brightness, contrast and colour sliders. Press **Apply to photos not printed yet** after changing them.

## 9. Why it is fast

- Nothing is polled: each photo is handled the moment it lands (folder events, FTP callback, upload).
- Phones shrink photos to 2400 px before sending. A 2×3 magnet only needs 600×900 px.
- Large camera JPEGs are decoded at reduced size (JPEG draft mode) when the print doesn't need full resolution.
- 3 photos are processed in parallel, and frames stay in memory.
- In tests, hot folder → finished sheet takes about **0.7 s plus the batch wait**.

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| Phone can't open the page | Is the phone on STALL-NET? Did you choose "Stay connected"? Is mobile data off? Was StallSync installed with the installer (it opens the firewall)? |
| Camera FTP fails | Check the IP and port 2121, passive mode ON, and the login on **Phones & cameras**. |
| Photo appears twice | It can't: identical files are detected and ignored. |
| Printer chip is orange "Save-only" | `print.backend` is `folder` in `C:\StallSync\config.yaml`. Set it to `auto`. |
| Magnets are slightly too small or big | Settings → Printing → Size on paper → **Actual size**, and Paper size → **StallSync sets it**. |
| Print is cut at the edges | Increase the sheet **margin** on Products & sheets (most printers can't print the last 0.15–0.2 in). |
| "StallSync is already running" | It is in the tray next to the clock. Right-click the camera icon → Open dashboard. |
| Update says "No internet connection" | Connect the laptop to the internet (phone hotspot is fine), then **Check for updates** again. |
| Old photos printed when starting | Only photos newer than the start of the event are picked up. Start a new event (Events) for each function. |
| A printer chip stays red but the printer works | Some drivers report "offline" wrongly. Untick **Check the printer is ready before each sheet** in Settings, then click the chip to resume. |
| Forgot the dashboard PIN | Open `C:\StallSync\config.yaml`, set `dashboard_pin: ""`, and restart StallSync. |
| Sales amount is 0 | Set the **Price** of each product on Products & sheets. |
| Something else | Send `C:\StallSync\stallsync.log`. |

## For developers

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/python -m pytest -q tests          # 32 tests: layout, migration, hot folder, FTP, upload, printers, events, API, updater
.venv/bin/python -m stallsync                 # run from source (data next to the code; backend "folder" without a printer)
.venv/bin/python -m stallsync --smoke-test r.json   # whole-app self-test (on Windows also prints to Microsoft Print to PDF)
```

**Releasing a new version:** bump `__version__` in `stallsync/__init__.py` and push to `main`. If that version has no release yet, the build publishes it (pushing a `v*` tag works too).

GitHub Actions (`.github/workflows/build.yml`) runs the tests on Linux and Windows, builds `StallSync.exe` with PyInstaller
(`packaging/stallsync.spec`), self-tests it, builds the installer with Inno Setup (`packaging/installer.iss`), installs it silently
as a check, and publishes `StallSync-Setup-<version>.exe` as a GitHub Release. Every installed StallSync then offers it under
Settings → Updates. To build locally on Windows: `packaging\build.ps1` (needs Inno Setup 6).

Code layout: `stallsync/layout.py` (sheet presets and auto arrange), `imaging.py` (crop, sheet), `ingest.py` (hot folder and processing),
`ftp_server.py`, `printqueue.py` (batching, several printers, retry), `printing.py` (Windows / CUPS / folder, paper size),
`server.py` (API and WebSocket), `updater.py`, `main.py` (tray app), `web/` (dashboard and phone page).

## Version history

- **3.0:** Windows installer (no Python needed) and **one-click updates**; plain white sheets; sheet presets A3/A4/Letter/4×6… with inches and mm, and custom sizes; automatic arrangement of any piece size; full product editor with live sheet preview; new dashboard with pages, light/dark theme, sales chart, camera logins; runs in the tray.
- **2.0 (Phase 2):** several printers with automatic failover, product per photo, Events (start or switch events from the dashboard), dashboard PIN, Sales box and CSV report.
- **1.0 (Phase 1):** hot folder, camera FTP, phone upload page, crop/frame/text, sheet layout, print queue, live dashboard.

**Next phase (3):** a native Android auto-upload app, a customer QR gallery (customers pick their own photos), a drag-and-drop frame designer, and cloud sync when internet is available.
