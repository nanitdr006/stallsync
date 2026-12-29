<p align="center"><img src="web/brand/logo.png" alt="Dear Moments: every moment deserves to be kept" width="420"></p>

# Dear Moments: offline live photo-to-print for magnet stalls

Photos from your **Canon camera** and **Android phones** reach the stall laptop in about 1–3 seconds,
are cropped, laid out on a plain white sheet (A4, A3, 4×6… any size) automatically, and printed. **No internet or mobile signal is
needed.** Everything runs on a small Wi-Fi network you bring with you.

```
 Canon (USB cable) ──► hot folder ─┐
 Canon (Wi-Fi FTP) ──► FTP server ─┤                          ┌─► Printer
 Android (web page / Syncthing) ───┴─► Dear Moments on laptop ───┤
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

1. Open **https://github.com/nanitdr006/stallsync/releases/latest** and download **`DearMoments-Setup-x.y.z.exe`**.
2. Double-click it. Windows may say "Windows protected your PC": click **More info → Run anyway** (the app is not code-signed).
3. Click **Next** until it finishes. The installer:
   - installs the program in `C:\Program Files\Dear Moments`,
   - keeps your photos, events and settings in **`C:\DearMoments`** (an update never touches this folder),
   - allows phones and cameras through the Windows firewall (no `allow_firewall.bat` needed),
   - adds a **Dear Moments** icon on the desktop and in the Start menu.
4. Open **Dear Moments**. Its dashboard opens in its own window, and a camera icon appears next to the clock (right-click it for *Open dashboard*, *Open Dear Moments folder*, *Quit*).

**Coming from StallSync?** Dear Moments is the same app with a new name. Press **Update now** in StallSync 3.0, or run the new installer: it updates the app in place and keeps using your **`C:\StallSync`** folder (new laptops use `C:\DearMoments`). Below, read `C:\DearMoments` as `C:\StallSync` on such a laptop.

**Python is no longer needed.** If you used the Python version from Phase 1 or 2 in `C:\StallSync`, just run the installer: it uses the same folder, so your `config.yaml`, events and photos are picked up and upgraded automatically (a backup is saved as `config.yaml.bak`). You can then delete the old `.venv` folder and `.bat` files there.

### Updating: one click

When the laptop has internet, Dear Moments checks for a new version by itself. If there is one, a green **NEW** badge appears on **Settings** and a banner says so.
Go to **Settings → Updates → Update now**. Dear Moments downloads the new installer, closes, installs it (Windows asks "Allow changes?": click **Yes**) and opens again in about a minute. Nothing else to download or copy.

## 3. Set up the stall network (one time)

1. Power the travel router and name the Wi-Fi, for example `STALL-NET`, with a password.
2. Connect the laptop to it. A **LAN cable** to the router is the most stable option.
3. In the router admin page, **reserve a fixed IP for the laptop** (for example `192.168.8.10`). Cameras and phones then always find it.
4. In Windows, set this Wi-Fi to **Private network**: Settings → Network → STALL-NET → Network profile → Private.
5. In Dear Moments **Settings**, enter the Wi-Fi name and password. The dashboard then shows a "scan to join Wi-Fi" QR code.

## 4. Connect the Canon camera

### Option A: USB tethering (fastest, most reliable, about 1 second)
1. Install **Canon EOS Utility** (free from Canon's website for your model).
2. Connect the camera by USB and start EOS Utility. Choose **Remote Shooting**.
3. Open **Preferences → Destination Folder** and set it to `C:\DearMoments\hotfolder`.
4. In **Preferences → Linked Software**, choose **None**, so Digital Photo Professional doesn't open after every shot.
5. On the camera, set Image quality to **JPEG L or M**. RAW+JPEG also works: Dear Moments ignores the RAW files.

Every photo you shoot now appears on the dashboard and prints. (digiCamControl also works: set its session folder to the hot folder.)

### Option B: camera Wi-Fi FTP (no cable)
Many newer Canon bodies (for example the R5, R5 Mark II, R6 Mark II, R3 and R1) have built-in **FTP transfer**. Check your camera's manual. Menu names differ by model:
1. Camera menu → **Network settings → Connection settings → FTP transfer**.
2. Connect to the `STALL-NET` Wi-Fi.
3. FTP server address: **the laptop's IP** (shown on the dashboard under "Camera connections"). Port **2121**.
4. Passive mode **ON**, proxy **OFF**, login **cam1**, password **1234** (change these in `config.yaml` → `sources.ftp.users`).
5. Turn **Auto transfer** ON and set the image type to **JPEG only**.

Each camera gets its own login (cam1, cam2…), so the dashboard shows which camera took each photo.

### Option C: Canon over Wi-Fi without FTP (EOS R100, R50, R10, R8, R7, M50, 200D, 90D…)
These cameras have no FTP, but **EOS Utility over Wi-Fi** sends every shot straight into the hot folder. No internet is needed at the stall: the camera and laptop only talk to each other through your own router. The same steps are in the app under **Phones & cameras → Canon over Wi-Fi with EOS Utility**.

1. **Router and laptop (one time).** Use your own travel router (the stall Wi-Fi), not the venue's Wi-Fi. Connect the laptop to it with a **LAN cable** if you can. The R100 uses **2.4 GHz only**: keep 2.4 GHz switched on in the router, on a fixed channel (1, 6 or 11) with 20 MHz width. In Windows, set the stall Wi-Fi to **Private network**. Install **Canon EOS Utility** at home (it needs internet only once, to download).
2. **Pair the camera (one time).** Camera: **Wireless settings → Wi-Fi settings → Wi-Fi: Enable**. Then **Wi-Fi/Bluetooth connection → Remote control (EOS Utility) → Add a device**, pick the stall Wi-Fi, type its password, IP address **Auto**. On the laptop open EOS Utility → **Pairing over Wi-Fi/LAN**, pick the camera, then press **OK** on the camera.
3. **Send photos to Dear Moments.** In EOS Utility click **Remote Shooting**. **Preferences → Destination Folder**: choose the hot folder (the **📂 Hot folder** button in the app opens it, and **Copy the folder path** gives you the path). **Preferences → Linked Software: None**. On the camera: image quality **JPEG M** (arrives faster), **Auto power off: Disable**, Bluetooth off. Every photo now appears in **Live photos** in 2–4 seconds.
4. **So it never drops.** Router within 3–5 m of you and up high; laptop charging with Sleep set to **Never**; keep EOS Utility open; carry spare camera batteries (Wi-Fi uses more); phone hotspot off and *Connect automatically* unticked on other Wi-Fi networks. If it drops: close EOS Utility, turn the camera off and on, open EOS Utility, **Remote Shooting**.

You can also use Canon **Camera Connect** on an Android phone with *Auto transfer* on and forward from the phone with Syncthing (see 5B).

### The hot folder
Any photo put into the hot folder prints like the others: from EOS Utility, digiCamControl, a card reader, or simply **copy and paste**. Press **📂 Hot folder** on Live photos (or on Phones & cameras) to open it in Windows Explorer.

## 5. Connect Android phones

### A: Upload page (no install)
1. The phone joins `STALL-NET` (scan the Wi-Fi QR code on the dashboard).
2. When Android says **"This network has no internet access"**, choose **Stay connected**. If mobile data is on, turn it off, or Android may leave the Wi-Fi.
3. Scan the **upload QR code** on the dashboard (it opens `http://<laptop-ip>:8080/up`).
4. Press **Open full camera** (below), **Phone camera (quick)** or **Choose from gallery**. The phone shrinks the photo and sends it in about 1–2 seconds. If the Wi-Fi drops, it keeps the photo and retries by itself.

### The live camera (best for staff phones)
**Open full camera** opens a full-screen camera inside the page: pinch or tap **1× 2× 3×** to zoom, **flash / torch**, front/back
switch, **3 s / 10 s timer**, grid, brightness (☀), tap to focus, and a **frame in the shape of the magnet** so you see the crop
before you shoot. Tap the **size button** (▢ 2×2) to pick the frame: any of your stall sizes (the photo then also prints at
that size, whatever size the laptop has selected), **No frame**, or a **custom size** in inches, cm or mm. Every shot is sent at once (counter in the corner) and the screen stays on. A Bluetooth selfie remote works as the shutter.

Phones only allow a web page to use the camera over HTTPS, so the camera page runs on `https://<laptop-ip>:8443`, with a
certificate the laptop makes for itself (no internet needed). **The first time on each phone** the browser says *"Your connection
is not private"*: tap **Advanced → Proceed** (Chrome) or **Show details → visit this website** (iPhone). That is expected and safe
on your own stall Wi-Fi. Do this on your staff phones before the event; the **Phones & cameras** page has a separate
**Live camera** QR code. Customers can keep using **Phone camera (quick)** or the gallery, which need no warning.

Why not the phone's own camera app with all its modes? A web page cannot open it in full mode: the browser only offers the
simple "quick" camera. To use portrait or night mode, take photos in the camera app, then send them with **Choose from gallery**
(select many at once), or use option B below.

### B: Fully automatic (every photo taken goes to the laptop)
1. Install **Syncthing** for Windows on the laptop (syncthing.net) and **Syncthing-Fork** (F-Droid or Play Store) on each phone.
2. Pair the phone with the laptop (scan the device ID QR code). This works on the local Wi-Fi without internet.
3. On the phone, share the **Camera folder (DCIM/Camera)** as **Send only**.
4. On the laptop, accept it into `C:\DearMoments\hotfolder\phone_ravi` (one sub-folder per phone, so the dashboard shows the name).
5. On the phone, turn off battery optimisation for Syncthing.

From then on, every photo the phone takes lands in the hot folder and prints. Only photos taken after the event started are picked up.

## 6. Printer

1. Install the printer driver (A4/A3 inkjet or laser for magnet sheets, or a 4×6 photo printer).
2. Open **Printing** and switch the printer on (or leave the Windows default on).
3. **Paper size → Dear Moments sets it** (recommended): each sheet is sent with its own paper size (A4, A3, Letter, 4×6 or your custom size), so you don't have to change the driver. Choose *Printer's own setting* if your driver must decide.
4. **Size on paper → Actual size** prints at the exact inches, so a 2×2 magnet is exactly 2×2 in. *Shrink to fit* makes everything slightly smaller to fit the printable area.
5. **Two or more printers:** tick them all. Each sheet goes to whichever printer is free. If one runs out of paper or ink, the others keep going.
6. Per printer: **Quality** (best/normal/draft), **Colour** or black & white, **Paper type** (glossy, matte… from the driver) and **Paper tray**. **Printer preferences…** opens the driver's own window for everything else.
7. **Exact size:** press **Print test sheet**. It prints a box where every piece goes and a red 100 mm line. If the line measures 99 mm, set *Size* to 101 %; if the boxes are off-centre, use *Shift left/right* and *Shift up/down* (mm). Saved per printer.
8. Also on the page: **copies of each sheet**, **mirror image** (sublimation/transfer paper), and the **sheet timer** (below).

## 7. Using it at the event

The dashboard has a menu on the left in three groups:

| Group | Page | What it is for |
|---|---|---|
| **Studio** (during the event) | **Live photos** | Every photo as it arrives, totals at the top, and on the right the sheets being filled, exactly as they will print, with a tab per size. Drag a piece on a sheet to put it anywhere (a grid helps you line it up), or use the arrows; ✕ on a piece takes it off. Per photo: pieces (− 1 +), **Print**, size, **Edit** (colour, design, crop and turn), **✦** design studio, ✕ reject. |
| | **Print queue** | One card per printer (ready, printing, paused, problem; pause or resume each), the sheets filling now and recent sheets with a preview and **⬇ PDF**. **⟳ Reprint** prints any sheet again. Failed sheets: **Retry** or **Cancel**. |
| | **Sales** | Amount for this event, pieces, sheets, a chart of pieces per hour, and breakdowns per size, phone/camera and printer. **Download CSV** opens in Excel. |
| **Set up** (before the event) | **Sizes & sheets** | Your magnet and print sizes, paper, price and design (see below). |
| | **Designs** | Ready designs, your own designs and fonts, and your live photos to edit in the design studio. |
| | **Printing** | Printers, when to print (full sheets, timer), paper, quality, paper type, tray, test sheet and fine-tuning, copies, mirror, logo between photos. |
| | **Phones & cameras** | The **stall Wi-Fi** (name and password for the "join Wi-Fi" QR codes, set here only), QR codes for staff phones, connected devices, the Canon FTP details and **camera logins**, and the USB hot folder. |
| | **Customers** | The customer QR page on your Wi-Fi and the link that works on mobile data, with the poster. |
| **Manage** | **Events** | Start a new event (photos, sheets and sales start from zero), open an earlier one to reprint, **✎ edit** an event's name and date, or **🗑 delete** an old one. |
| | **Demo tour** | A short guided tour of every page (also the round **i** button at the top right). |
| | **Settings** | Event details, default photo look, phone uploads, PIN, appearance (light, dark or automatic) and accent colour, sounds, **Updates**. |

The dashboard looks and moves like a Mac app: a quiet light-grey sidebar, a toolbar that turns to frosted glass when you scroll, Mac-style buttons, switches and segmented controls, notifications that slide in at the top right, and windows that zoom open from the spot you clicked (close them with the red button at the top left, or **Esc**). Pick your **accent colour** (Dear Moments coral, blue, purple, pink, orange, green, teal or graphite) and **Light**, **Dark** or **Automatic** (follows Windows) under **Settings → Security & appearance**.

It also moves smoothly: the menu and tabs have a sliding highlight, new photos spring in, a photo flies onto the sheet when you press **Print**, and a sheet flies to the printer when you print it. Numbers count up, cards tilt a little under the mouse and windows spring open. If Windows is set to show fewer animations (Settings → Accessibility → Visual effects → *Animation effects* off), Dear Moments turns them off too.

Top bar: event name, **Auto print / Approve first**, the product **new photos** are made as, printer status (click a printer to pause or resume it), **Print all sheets** and **Pause**.

### Busy time: fast workflow
- **Sheets wait for you:** a full sheet does **not** print by itself. Photos that do not fit start the next sheet, and every waiting sheet is shown with its own preview, **Print** and **Clear** buttons (on Live photos, with a tab per size, and on Print queue). Click a piece on a preview to take that photo off. To print full sheets automatically, switch on **Print full sheets by themselves** (under the sheets, or on Printing).
- **Sheet timer on/off:** *on* also prints a part-full sheet after N seconds; *off* (the default) waits for you, so no paper is wasted at rush hour.
- **Select many photos:** tick the ✓ on photos (or click photos once one is ticked, Shift-click for a range, **Select waiting** for all), then use the bar at the bottom: pieces, **Add to sheet**, **🎨 Colour**, print as another product, **Reject**.
- **Colour:** **Edit** on a photo opens filters (Natural, Vivid, Warm, Cool, Indoor, Outdoor, Soft, B&W, Sepia, **Tint** in any colour you pick), **Auto fix** (slide for how much), brightness, contrast, colour, warmth and sharpness, with a live preview of the finished magnet (hold *compare* to see the original). Apply it to one photo, the selected photos, or **🎨 Colour for all** photos not printed yet, and tick *Also use this look for new photos* to make it the default. **Save & add to sheet** does both in one click.
- **Keyboard:** arrows move, **Space** select, **P** add to sheet, **1–9** pieces, **E** edit, **X** reject, **A** select all waiting, **F** print the sheets of the size shown, **Esc** clear, **?** shows the list.

**Dashboard PIN:** if customers can join your Wi-Fi, set a PIN in Settings. Phones can still open the upload page (`/up`) without it.

**Event folder contents** (`C:\DearMoments\events\<event>`): `originals/` (untouched camera files), `processed/` (one magnet each), `sheets/` (every sheet as printed, as a `.jpg` and a `.pdf` of the real paper size), `stallsync.db`.

## 8. Designs, fonts and your logo

Open **Designs** in the dashboard. A design is the frame, words and decorations printed around the photo. **One design fits every size**: the same design works on 2×2, 2.5×3.5, 2×3 or 4×6 and keeps its shape.

- **13 ready designs:** love doodles with a name, *Together is my favorite place to be* (maroon with gold confetti), *Together forever* wave, *Little joy* cloud and rainbow, wood polaroid with your text, red polaroid with a heart, classic white, black polaroid, happy birthday, wedding gold (Mr & Mrs + date), best friends, made with love (paper), heart window.
- **Design for each size:** at the top of the page, choose a design for each size. New photos of that size get it, and photos not printed yet change too. Choose *No design* for the plain photo.
- **One photo, its own design:** on a photo press **Edit → 🖼 Design**. Pick a design, type the **name** (for `{name}`) and any words. **Select several photos → 🖼 Design** gives them all the same design.
- **Make or change a design (drag and drop):** press **✎ Edit** on a design, or **+ New design**. The editor works like a design app, and the middle shows exactly what prints, on any size and with any of your photos:
  - **Click** the photo, words or a picture to choose it. **Drag** to move it (pink guide lines snap it to the middle and edges; hold Alt to stop snapping), pull a **corner** to resize it, pull **⟳** to turn it. Arrow keys nudge it (Shift for bigger steps), **Delete** removes it, **Ctrl+D** copies it, **Ctrl+Z / Ctrl+Y** undo and redo. Zoom with **− / +**.
  - On the left: **Templates** (start from any design), **Text** (ready text styles: heading, name in script, hand writing, event & date, big bold and more), **Elements** (shapes: circle, star, triangle, diamond, ribbon banner, speech bubble, badge, arch, filled or outline; love doodles: heart, key, love letter, cupid arrow, lock, flower…; hearts, sparkles, rainbow, cloud, wave, swirl, underline, box / border; confetti and doodles spread round the photo), **Uploads** (your logos and stickers), **Background** (colour swatches, two colours, wood, paper, a picture, a frame picture on top) and **Layers** (bring forward, send backward, delete; anything can go *behind the photo*).
  - On the right: the settings of what you chose: font, colour, size, letter spacing, turn, capitals, shadow, line up left/centre/right/top/middle/bottom, photo shape (rectangle, circle, heart), round corners, border and shadow. Write `{name}`, `{event}` or `{date}`, and put a word between `*stars*` to give it a second font and colour. Tick *Can be changed for each photo* so staff and customers can type their own words.
  - Bundled designs are never changed: saving one makes your own copy. **Save as a copy** makes variations. Closing with unsaved changes asks first.
- **Upload a PNG frame:** a PNG with a see-through window (from Canva or Photoshop). Dear Moments finds the window and puts the photo there; add words on top if you like.
- **Fonts:** 20 fonts are included (script, handwriting, bold and elegant styles, all free to use: see `web/fonts/LICENSES.txt`). **Add a font** takes any `.ttf` or `.otf` file you have the right to use.
- **Logo between photos:** on **Printing → Logo between photos**, switch it on to print your logo in every white gap between two photos on the sheet (for example the 2×2 sheets). Upload your own logo (a PNG with a see-through background) or use the Dear Moments heart, choose the size, the sizes that get it, and *also in the blank edge*. The logo needs room: set **Gap between photos** to 0.3–0.4 in with *Set for ticked sizes* (0.1 in gives a tiny logo). The sheet previews show it.

## 9. Customers send photos from their own phone

On the **Customers** page you get a QR code (and a Wi-Fi QR once the stall Wi-Fi name is set on **Phones & cameras**). Customers scan it, then on their phone:

1. type their name, choose a size and a design (and the words, for designs with editable text),
2. pick photos from their **gallery** and how many magnets of each, with a 👀 preview in the design,
3. press **Send**. They get order numbers to show at the counter.

The photos arrive in **Live photos** in a second, marked **👤 name ×copies**, with their design and words, ready for you to approve and print. In Auto print mode they still wait for you unless you tick *Print their photos without my OK*. Choose which sizes they see, the title and the message after sending. **⬇ Poster (A4)** and **🖨 Print poster** give a ready poster with both QR codes and your prices for the stall table. The customer page needs no PIN and only lets customers send photos; switch it **off** whenever you like.

### Customers on their own mobile data (no need to join your Wi-Fi)

Below the customer QR, switch on **📶 From anywhere**. Dear Moments then gives a secure **https** link and QR that works on **mobile data or any Wi-Fi**, and the photos still come straight to the laptop.

- **The laptop needs internet for this.** Connect a phone to the laptop by USB cable and switch on **USB tethering** on the phone (or use venue Wi-Fi). The stall Wi-Fi stays as it is for your cameras and staff phones.
- **Only the customer page is on the internet**: your dashboard, settings, other photos and the PIN-protected pages are not reachable from it. Each phone has a limit on how many photos it can send at once.
- **Free quick link** (no account): the address changes each time Dear Moments starts, so press **⬇ Poster with this link** or **🖨 Print it** at each event. The first time, Dear Moments downloads Cloudflare's free link program (cloudflared, about 50 MB), so do that once at home with internet.
- **My own Cloudflare link** (free Cloudflare account and your own domain): the same address at every event, so a printed poster keeps working. In Cloudflare Zero Trust → Networks → Tunnels, create a tunnel, add a public hostname (e.g. `photos.yourdomain.com`) with service `http://localhost:8091`, and paste the tunnel token and the address into Dear Moments.
- Photos travel over the internet, so on a weak signal big originals take longer. The stall Wi-Fi QR keeps working at the same time for customers who join your Wi-Fi.

## 10. Sizes & sheets

Every product is one magnet or print size, printed as the plain photo on a **white sheet** (no colours, frames or text unless you switch them on).

- **Piece size:** click a quick size (2×2, 2.5×2.5, 2×3, 2.5×3.5, 3×3, 3.5×3.5, 3×4, 4×6) or type any width and height. Switch units between **inch, mm and cm** at the top.
- **Paper:** A3, A3+, A4, A5, A6, Letter, Legal, Tabloid, 4×6, 5×7, 6×8, 8×10, 8×12 (each shown with inches and mm), or **Custom size**.
- **Auto arrange:** Dear Moments tries the sheet upright and sideways, and the pieces turned, and uses whatever fits the most. The big number on the right shows how many fit, with a live picture of the sheet. For example, on A4 with 0.2 in margins and 0.1 in gaps:

  | Magnet | Per A4 sheet | Per A3 sheet |
  |---|---|---|
  | 2 × 2 in | 15 | 35 |
  | 2.5 × 2.5 in | 12 | 24 |
  | 2 × 3 in | 10 | 25 |
  | 2.5 × 3.5 in | 9 | 18 |

- **Ready-made sizes:** **+ New size** opens a library like a design app: magnets (2×2 to 3×4), **polaroid-style** magnets and instant-photo sizes (classic, mini, square, wide), **visiting cards** (3.5×2 in, 10 on A4) and business cards (85×55 mm), gift tags, postcards, greeting cards, invitations, **passport and ID photos** (35×45 mm, 2×2 in, stamp, visa), photo prints (4×6, 5×7, wallet, square, A5, A4), photo strips, bookmarks, badges, keychains and coasters. Search or pick a group, then change anything before you save.
- **White space round the photo:** set the white space at the top, bottom, left and right of every piece. **Polaroid style** gives a thin border above and a wide strip below (for example 0.14 in above and 0.58 in below on 2.5×3). Words printed on each piece go in that bottom strip. Quick buttons: None, Even border, Polaroid style, Strip below only.
- **Where photos sit on a sheet that is not full:** **Top**, **Middle** or **Bottom**. With 3 or 4 photos, *Middle* prints them in the middle of the page with white space above and below. Change it on the size, or right on the sheet card in Live photos / Print queue. *Part-full sheet* in the preview shows it.
- **Cutting lines for each piece:** marks in the sheet margin, marks at every corner, a thin line round each piece or a dashed line round each piece, drawn at the exact size of each piece.
- **Mixed sheet: different sizes on the same sheet.** Press **▦ Mixed sheet**, tick the sizes that share one sheet (for example 2×2, 2×3 and 2.5×3.5 magnets), choose the paper, margin, gap, where the photos sit and the cutting lines. Their photos then fill one shared sheet (shown as **Mixed** in the sheet tabs), packed tightly and never moving a piece already placed. Sales still count each piece as its own size.
- **Margin, gap**, a small sheet number at the bottom, *Turn sheet* (best fit, portrait, landscape), or a **fixed grid** (columns × rows).
- **Photo options:** crop (faces kept in the middle, centre, or whole photo), a thin **white border** around each piece, print quality (DPI), turning the piece for landscape photos, and an optional PNG frame or text if you ever want them.
- **Price** per piece, used by Sales.
- **New size**, **Duplicate**, **Delete**, **Save**, or **Save & use for new photos**.

Other settings: colour style (natural, indoor, outdoor, warm, vivid, black and white) with brightness, contrast and colour sliders. Press **Apply to photos not printed yet** after changing them.

### Crop: zoom, turn and move the photo
On a photo press **Edit → ✂ Crop**. The frame stays still and you move the **photo** under it: drag to move it, **pinch** or scroll to zoom in and out, and **turn two fingers** (or use the turn slider, ⟲ ⟳, the **[ ]** keys or Shift + scroll) to rotate it. **Straight** puts the turn back to 0°. The arrow buttons move it a little at a time, **Centre** puts it in the middle and **Auto crop** keeps faces in the picture. The photo always fills the frame, so no white corners print.

### Place photos anywhere on the sheet
On **Live photos**, drag any piece on the waiting sheet to where you want it. A grid appears while you drag, and the piece snaps to the grid, the paper's centre and edges and to the other pieces (hold **Alt** to move freely). The **← ↑ ↓ →** arrows under the sheet move the picked piece (or all of them when none is picked) by 0.1 in, or 0.5 in with Shift. **Reset** puts them back in the automatic layout. If two pieces touch, a warning shows before you print.

### Border line to cut on
On **Sizes & sheets → Border line to cut on**, tick *Print a border line round each piece*, choose the sides (top, bottom, left, right), the **distance from the edge** of each side in inches (0 = on the edge, more = out in the gap, a minus number = in on the photo), the **thickness** in mm, solid, dashed or dotted, and the colour. The preview shows it at once. Cut along the line after printing.

### Edit a live photo with every tool
Press **✦** on a photo (or **S**, or open **Designs → Your live photos**). The design studio opens with that photo: crop, zoom, turn and move it, change its colour and look, add words, stickers, shapes and a background, with undo. **✓ Done** saves it to the photo; **✓ Done & add to sheet** also puts it on the sheet in Live photos.

### Make people look their best
In **Edit** (and in the design studio) under **People**:
- **Skin brighten** gently lifts faces and skin, without washing out the rest.
- **Background blur** blurs what is behind the people, like a professional camera with a wide-open lens. An AI model on the laptop finds the people: no internet needed, and faces always stay sharp.
  - The built-in model is small and good. For cleaner edges round hair and hats, open **Settings → Background blur → Download the better model** once at home on Wi-Fi (170 MB). After that it works offline too.
  - Blur takes about half a second to a second per photo the first time; after that it is instant.
- **Tint** (in the filters) turns the photo into one colour of your choice (gold, rose, blue…): pick a swatch or any colour.
- **Auto fix** is now a slider: 100% is the full fix, 40–60% is often nicer.

### Eye check: catch closed eyes before you print
Press **👁** on a photo (or **Z**, or **👁 Check eyes** in Edit). The photo opens at full size and zooms straight to the first face; **Face 1, Face 2…** jump to each face (**F** steps through them). Scroll or pinch to zoom, drag to move, **0** whole photo, **1** real size, **← →** next photo. **Print** or **✕ Don't print** right there.

### Recent sheets
On **Print queue → Recent sheets**, **🗑** deletes a printed or cancelled sheet from the list (its picture and PDF are removed to free space), and **Delete printed sheets** clears them all. Sales still count them.

### Other stalls: watch and print from far away (Locations)
When your team runs a second stall somewhere else, you can watch it live from your own laptop (or phone) and print on **that stall's printer**, over the internet.

**At the team's stall (one time per event):**
1. The stall laptop needs internet: a phone hotspot or USB tethering is fine. The stall itself keeps working without it.
2. Open **Manage → Locations** and switch on **Allow watching and printing on this stall from another place**. Give the stall a name (for example *Stall 2 · Wedding hall*).
3. When it says **Online**, press **Copy invite** and send it to yourself (WhatsApp is fine). The invite is the stall's link with its 12-letter **access code**.

**On your laptop:**
1. **Manage → Locations → Add a stall**: paste the invite and press **Add stall**.
2. The stall's card shows if it is online, its photos, waiting photos, sheets printed, its printers and its newest photos (it refreshes every 10 seconds).
3. **Open stall ↗** opens that stall's own dashboard in a new window. A blue note at the bottom says which stall you are controlling. Everything works as at the stall: **Print** puts photos on its sheets and **Print now** prints on its printer.

You can also open the stall's link (…/remote) on any phone or laptop and type the code.

**Good to know:**
- Without the code, the link only shows the customer page. Wrong codes are slowed down and blocked after 8 tries.
- **New code** at the stall logs every far-away window out at once. Switching it off closes it completely.
- From far away you can't change the stall's PIN, its internet link, its code or install updates: that stays at the stall.
- The free link gets a **new address each time it starts** (for example after a restart). The code stays the same: send the new invite and press ✎ on the stall's card to paste it. For an address that never changes, set up your own Cloudflare link on **Customers**.

## 11. Why it is fast

- Nothing is polled: each photo is handled the moment it lands (folder events, FTP callback, upload).
- Phones send the original photo straight over the stall Wi-Fi; nothing is re-compressed on the way.
- The dashboard opens in about a third of a second: its files are compressed, and after the first time they load from the browser's own memory (nothing is downloaded again until the next update). Logos are small WebP pictures, photos load only when they scroll into view, and the animations use only the graphics card (smooth 60 frames per second).
- Large camera JPEGs are decoded at reduced size (JPEG draft mode) when the print doesn't need full resolution.
- 3 photos are processed in parallel, and frames stay in memory.
- In tests, hot folder → finished sheet takes about **0.7 s plus the batch wait**.

## 12. Troubleshooting

| Problem | Fix |
|---|---|
| Phone can't open the page | Is the phone on STALL-NET? Did you choose "Stay connected"? Is mobile data off? Was Dear Moments installed with the installer (it opens the firewall)? |
| Camera FTP fails | Check the IP and port 2121, passive mode ON, and the login on **Phones & cameras**. |
| Photo appears twice | It can't: identical files are detected and ignored. |
| Printer chip is orange "Save-only" | `print.backend` is `folder` in `C:\DearMoments\config.yaml`. Set it to `auto`. |
| Magnets are slightly too small or big | Printing → Size on paper → **Actual size**, Paper size → **Dear Moments sets it**; then **Print test sheet** and fine-tune *Size* %. |
| Phone: "Open full camera" shows "connection is not private" | Expected the first time: **Advanced → Proceed**. If the camera stays black, allow the camera for the page in the browser's site settings. |
| Print is cut at the edges | Increase the sheet **margin** on Sizes & sheets (most printers can't print the last 0.15–0.2 in). |
| "Dear Moments is already running" | It is in the tray next to the clock. Right-click the camera icon → Open dashboard. |
| Update says "No internet connection" | Connect the laptop to the internet (phone hotspot is fine), then **Check for updates** again. |
| Old photos printed when starting | Only photos newer than the start of the event are picked up. Start a new event (Events) for each function. |
| A printer chip stays red but the printer works | Some drivers report "offline" wrongly. Untick **Check the printer is ready before each sheet** in Settings, then click the chip to resume. |
| Forgot the dashboard PIN | Open `C:\DearMoments\config.yaml`, set `dashboard_pin: ""`, and restart Dear Moments. |
| Sales amount is 0 | Set the **Price** of each size on Sizes & sheets. |
| Printer starts a while after **Print** | Dear Moments hands the sheet to Windows at once (the dashboard says "Sheet N sent … in 0.x s"). If the printer still waits, open the printer's **Printer properties → Advanced** and choose **Start printing immediately**, and turn off any "print after the last page is spooled" option. |
| Mobile-data link says "no internet" | The laptop itself needs internet: connect a phone by USB cable and switch on USB tethering, then press **↻ Reconnect**. |
| A sheet was not printed | It now waits on **Print queue → Recent sheets** marked *Problem*: switch the printer on and press **Retry**. A sleeping printer that Windows calls "offline" still gets the sheet, and a small hiccup is tried again by itself (3 times). |
| I don't want the small corner marks round each photo | **Sizes & sheets** → your size → **Cutting lines → None**. If the size prints on the **mixed sheet**, the marks are set in **Mixed sheet** (the link under Cutting lines takes you there). With a **border line** on, the marks are off by themselves. |
| The photo is smaller than the box round it | That is the **White space round the photo** of the size: choose **None** there to make the photo fill the piece. |
| Locations says the stall is not online | The stall laptop needs internet, and Dear Moments must be open there. If the stall restarted, its free link has a new address: ask for the new invite and paste it with ✎. |
| Background blur also blurs part of a person | Download the better model in **Settings → Background blur** (once, at home on Wi-Fi), or lower the blur. |
| Something else | Send `C:\DearMoments\stallsync.log`. |

## For developers

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/python -m pytest -q tests          # 32 tests: layout, migration, hot folder, FTP, upload, printers, events, API, updater
.venv/bin/python -m stallsync                 # run from source (data next to the code; backend "folder" without a printer)
.venv/bin/python -m stallsync --smoke-test r.json   # whole-app self-test (on Windows also prints to Microsoft Print to PDF)
```

**Releasing a new version:** bump `__version__` in `stallsync/__init__.py` and push to `main`. If that version has no release yet, the build publishes it (pushing a `v*` tag works too).

GitHub Actions (`.github/workflows/build.yml`) runs the tests on Linux and Windows, builds `DearMoments.exe` with PyInstaller
(`packaging/stallsync.spec`), self-tests it, builds the installer with Inno Setup (`packaging/installer.iss`), installs it silently
as a check, and publishes `DearMoments-Setup-<version>.exe` as a GitHub Release. Every installed Dear Moments then offers it under
Settings → Updates. To build locally on Windows: `packaging\build.ps1` (needs Inno Setup 6).

Code layout: `stallsync/layout.py` (sheet presets and auto arrange), `imaging.py` (crop, sheet), `ingest.py` (hot folder and processing),
`ftp_server.py`, `printqueue.py` (batching, several printers, retry), `printing.py` (Windows / CUPS / folder, paper size),
`server.py` (API and WebSocket), `updater.py`, `main.py` (tray app), `web/` (dashboard and phone page).

## Version history

- **3.10:** **Background blur** (offline AI, faces always sharp; better model as a one-time download), **skin brighten**, **eye check** (full-size photo, jump to each face), **Auto fix** strength slider, **Tint** in any colour.
- **3.9:** **Locations**: watch your other stalls live over the internet and print on their printers (switch on *control from far away* at the stall, send its invite, open it from your laptop); a slightly **bigger sheet preview** on Live photos; live updates over the internet link now always need the stall's access code.
- **3.8.1:** every size has its **own tab** under the sheets in Live photos, also a size that prints on the mixed sheet (its tab says *mixed*), and sizes show in cm or mm when you work in them; the **border line replaces the corner marks** on a piece (tick *Also print the cutting marks* to have both); the Sizes & sheets preview shows the cutting marks as they print, and says where a mixed-sheet size's marks are set.
- **3.8:** **printing is faster and never silently stops** (a sleeping "offline" printer still gets the sheet, small errors are tried again by itself, a stuck driver can't block later sheets, printer settings are kept ready, and a sheet that really failed waits for **Retry** instead of pausing your printer); crop with **zoom, pinch and turn** of the photo itself; **drag photos anywhere on the sheet** with a grid, and arrows on four sides; **⟳ Reprint** any recent sheet (not counted twice in sales); a **border line to cut on** round each piece, per side, with your own distance, thickness, style and colour; edit **live photos in the design studio** (crop, turn, colour, words, stickers) and send them back to Live photos; **edit or delete events**; a **demo tour** behind the **i** button.

- **3.7:** a **drag-and-drop design editor** like a design app (move, resize and turn anything with snap guides, undo/redo, layers, templates, text styles, new shapes and love doodles, uploads, backgrounds); **ready-made sizes** (polaroid style, instant photo, visiting and business cards, passport photos, photo prints, strips, bookmarks and more); **white space per side** of each piece (polaroid style: more space below, words in the strip); photos on a part-full sheet can sit at the **top, middle or bottom**; **cutting lines for each piece** (corner marks, thin or dashed outline, margin marks); a **mixed sheet** that prints different sizes together; crop with **zoom and move left/right/up/down** and a live print preview; **delete recent sheets**; a **📂 Hot folder** button; step-by-step **Canon Wi-Fi with EOS Utility** guide (R100 and other cameras without FTP). Everything works offline.

- **3.6:** Apple-style look: calm greys, a clean sidebar with the selected page in your accent colour, a frosted-glass toolbar, Mac-style buttons, switches and segmented controls, notification banners at the top right, windows that zoom open from where you click with red/yellow/green window buttons, pages that slide in from the direction you are going, and a soft app-opening animation; choose an **accent colour** and **Automatic** light/dark (follows Windows); a clear bundled font (Inter, works offline); fixed the totals and printer cards replaying their entrance animation on every update.

- **3.5:** smooth, springy animations across the whole dashboard (sliding menu and tab highlight, photos spring in, a photo flies onto the sheet and a sheet flies to the printer, numbers count up, cards tilt and light up under the mouse, windows and messages spring in and out, a short logo intro); clearer menu in three groups (Studio, Set up, Manage) with simple page names: **Sizes & sheets**, **Printing** and a new **Customers** page; the stall Wi-Fi is set in one place (Phones & cameras); faster loading (compressed files kept by the browser, 5× smaller logos, also on the customer page over mobile data) and a faster photo list with hundreds of photos.

- **3.4:** full original quality: phones and customers send the original photo (no shrinking), pieces and sheets are saved at top JPEG quality and Windows prints with photo-quality scaling; every sheet is also saved as a **PDF** of its real paper size (same pixels) with a **⬇ PDF** download on Recent sheets and on each waiting sheet; **Print** goes to the printer at once (straight from memory; the PDF is made afterwards); customers can send photos over their own **mobile data** through a secure internet link (Cloudflare), showing only the customer page; fixed live updates being missed while the phone camera server was on.
- **3.3:** designs: 13 ready designs (love doodles with a name, Together maroon, Together forever wave, Little joy, wood and red polaroids and more), a design editor (words with `{name}` and accent fonts, photo window and shape, backgrounds, doodles, confetti, hearts, waves, clouds, rainbows, stickers), PNG frame upload, a design per size, per photo or for many photos; 20 bundled fonts plus font upload; your logo in the white gaps between photos (optional, per size); a customer QR page where customers send photos from their gallery with their name, size, design and number of magnets; a printable A4 poster with the QR codes.
- **3.2:** sheet preview for every size (tab per size; follows the size you just added); full sheets wait for **Print** and extra photos go to the next sheet, each with its own preview and Print button; sheet previews with remove/print/clear on the Print queue page; phone camera: choose the frame size (any stall size, which also sets the print size, or a custom size in in/cm/mm) and the keyboard no longer pops up after a shot.

- **3.1.1:** fix: after updating, the app window could keep the old 3.0 screen files and stop working ("Connecting…", repeated errors); clearer logo placement; tidier toolbar on smaller laptop screens.
- **3.1 (Dear Moments):** new name and logo; live **sheet preview** (click a piece to take it off); **sheet timer on/off**; colour editing per photo or for many photos (filters, auto fix, warmth, live preview); select many photos and act on all; keyboard shortcuts; separate **Print settings** page (quality, colour, paper type, tray, test sheet, size/position calibration, sheet copies, mirror, printer preferences); **live camera** for phones (zoom, flash, timer, magnet frame).
- **3.0:** Windows installer (no Python needed) and **one-click updates**; plain white sheets; sheet presets A3/A4/Letter/4×6… with inches and mm, and custom sizes; automatic arrangement of any piece size; full product editor with live sheet preview; new dashboard with pages, light/dark theme, sales chart, camera logins; runs in the tray.
- **2.0 (Phase 2):** several printers with automatic failover, product per photo, Events (start or switch events from the dashboard), dashboard PIN, Sales box and CSV report.
- **1.0 (Phase 1):** hot folder, camera FTP, phone upload page, crop/frame/text, sheet layout, print queue, live dashboard.

**Next phase (3):** a native Android auto-upload app, a customer QR gallery (customers pick their own photos), a drag-and-drop frame designer, and cloud sync when internet is available.
