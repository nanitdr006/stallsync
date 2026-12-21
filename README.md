# StallSync: offline live photo-to-print for magnet stalls

Photos from your **Canon camera** and **Android phones** reach the stall laptop in about 1–3 seconds,
are cropped, framed and laid out on a sheet automatically, and printed. **No internet or mobile signal is
needed.** Everything runs on a small Wi-Fi network you bring with you.

```
 Canon (USB cable) ──► hot folder ─┐
 Canon (Wi-Fi FTP) ──► FTP server ─┤                          ┌─► Printer
 Android (web page / Syncthing) ───┴─► StallSync on laptop ───┤
                                       crop + frame + layout  └─► Dashboard (live)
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

1. Install **Python 3.11 or newer** from python.org and tick **"Add python.exe to PATH"**.
2. Copy this `stallsync` folder to the laptop (for example `C:\StallSync`).
3. Double-click **`install.bat`** and wait for "Done".
4. Right-click **`allow_firewall.bat`** and choose **Run as administrator**. Without this, Windows blocks phones and cameras.
5. Double-click **`start.bat`**. The dashboard opens in the browser.

Optional: `build_exe.bat` makes `dist\StallSync\StallSync.exe`, so other laptops don't need Python.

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

1. Install the printer driver. In **Windows → Printers → (your printer) → Printing preferences**, set paper to **4x6 / 6x4** and borderless if available.
2. In StallSync **Settings → Printers**, tick it (or leave the Windows default ticked).
3. **Two or more printers:** tick them all. Each sheet goes to whichever printer is free, so 2 printers print about twice as many sheets. If one runs out of paper or ribbon, the others keep going.
4. Print a test sheet: set mode to **Approve**, press **Print** on one photo, then **Print sheet now**.
5. **Scale**: *Fill* prints edge to edge. If the sides are cut off, choose *Fit*.

## 7. Using it at the event

| Control | What it does |
|---|---|
| **Auto print / Approve** | Auto prints every photo as soon as it's ready. Approve waits for you to press **Print** (waiting photos glow orange and beep). |
| Product dropdown (top) | What **new** photos are made as: Magnet 2×3 (4 per sheet), 2.5×3.5 (2 per sheet), Photo 4×6. Add your own in `config.yaml`. |
| Size dropdown on a photo (2×3 ▾) | Print **this** photo as another product, for example a 4×6 print for one customer. |
| **2×3 2/4 · 12s** | Pieces waiting to fill a sheet, one counter per product. After *batch wait* seconds the sheet prints anyway. **Print sheet now** prints them all at once. |
| − 1 + / Print | How many magnets of that photo |
| **Crop** | Drag and zoom the crop, then **Save & print** |
| ✕ | Reject (never printed). **Undo** brings it back. |
| Printer chips | One per printer. Green = ready, red = problem (paper or ribbon out, offline). **Click a chip to pause or resume that printer** (for example to change the ribbon). If a printer fails, only that printer pauses and its sheet goes back to the queue: another printer prints it, or the same one after you fix it and click its chip to resume. Nothing is lost. |
| **Pause** | Stops all printers. |
| Recent sheets | Click a thumbnail to see exactly what was printed. |
| **Sales** box | Pieces printed and the amount, per product. **Download report (CSV)** opens in Excel: one row per photo plus a total. Set prices in Settings → Product. |
| **Lock** | Shown when a dashboard PIN is set. Locks this browser until the PIN is typed again. |

**New event:** click the **event name** at the top left → **Events** → type a name → **Start new event**. Photos, sheets and sales start from zero. Every earlier event is listed there too: click **Open** to go back to one, for example to reprint. Each event keeps its own folder under `events/`. Switch only when no one is shooting.

**Dashboard PIN:** if customers can join your Wi-Fi, set a PIN in Settings → Event. Then the dashboard, photos and settings need the PIN, but phones can still open the upload page (`/up`) without it.

**Event folder contents:** `originals/` (untouched camera files), `processed/` (one magnet each), `sheets/` (what was printed), `stallsync.db`, `stallsync.log`.

## 8. Customising

Everything is in **Settings** on the dashboard or in `config.yaml`. `config.example.yaml` explains every option.

- **Frames:** PNG with a transparent window. Upload it in Settings and set the *photo area*. See `templates/HOW_TO_MAKE_A_FRAME.txt`.
- **Text:** event name and date on each magnet (font size, colour, position).
- **Colour:** presets (indoor, outdoor, warm, vivid, black and white) plus brightness, contrast and saturation.
- **Crop:** auto with faces kept in frame, centre, or whole photo with a border.
- **Sizes and layout:** any magnet size, any sheet, columns × rows, gap, cut marks. Settings warns you if pieces don't fit on the sheet.
- After changing a frame or colour, press **Apply to waiting photos** to re-make photos that aren't printed yet.

## 9. Why it is fast

- Nothing is polled: each photo is handled the moment it lands (folder events, FTP callback, upload).
- Phones shrink photos to 2400 px before sending. A 2×3 magnet only needs 600×900 px.
- Large camera JPEGs are decoded at reduced size (JPEG draft mode) when the print doesn't need full resolution.
- 3 photos are processed in parallel, and frames stay in memory.
- In tests, hot folder → finished sheet takes about **0.7 s plus the batch wait**.

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| Phone can't open the page | Is the phone on STALL-NET? Did you choose "Stay connected"? Is mobile data off? Did you run `allow_firewall.bat` as admin? Is the Windows network set to Private? |
| Camera FTP fails | Check the IP and port 2121, passive mode ON, login cam1/1234, and that `allow_firewall.bat` was run. |
| Photo appears twice | It can't: identical files are detected and ignored. |
| Printer chip is orange "Save-only mode" | pywin32 is missing (run `install.bat` again) or `print.backend` is `folder`. |
| Print is cut at the edges | Settings → Scale → *Fit*, or set borderless in the printer preferences. |
| Old photos printed when starting | Only photos newer than the start of the event are picked up. Start a new event (Events) for each function. |
| A printer chip stays red but the printer works | Some drivers report "offline" wrongly. Untick **Check the printer is ready before each sheet** in Settings, then click the chip to resume. |
| Forgot the dashboard PIN | Open `config.yaml`, set `dashboard_pin: ""`, and restart StallSync. |
| Sales amount is 0 | Set **Price per piece** in Settings → Product, for each product. |

## For developers

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/python -m pytest -q tests    # 12 end-to-end tests: hot folder, FTP, phone upload, crop, printer failover, events, PIN, report
.venv/bin/python -m stallsync           # run (backend "folder" on Linux/macOS without a printer)
```

Code layout: `stallsync/ingest.py` (hot folder and processing), `ftp_server.py`, `imaging.py` (crop, frame, text, sheet),
`printqueue.py` (batching, pause, retry), `printing.py` (Windows / CUPS / folder), `server.py` (API and WebSocket),
`web/` (dashboard and phone page).

## Version history

- **2.0 (Phase 2):** several printers with automatic failover, product per photo, Events (start or switch events from the dashboard), dashboard PIN, Sales box and CSV report.
- **1.0 (Phase 1):** hot folder, camera FTP, phone upload page, crop/frame/text, sheet layout, print queue, live dashboard.

**Next phase (3):** a native Android auto-upload app, a customer QR gallery (customers pick their own photos), a drag-and-drop frame designer, and cloud sync when internet is available.
