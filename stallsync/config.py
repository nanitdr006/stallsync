"""Loading, validating and saving config.yaml.

The YAML file is the single source of truth. The dashboard's Settings page
edits the same file, so whatever you change in the browser is saved for the
next start too.
"""
from __future__ import annotations

import copy
import os
import sys
import threading
from pathlib import Path

import yaml

# Every product (piece size) gets these keys; config.yaml only needs what differs.
PRODUCT_BASE: dict = {
    "label": "Product",
    "price": 0,
    "size_in": [2, 2],  # width x height of ONE piece (magnet / photo), inches
    "dpi": 300,
    "crop": "face_center",  # face_center | center | fit
    "match_orientation": False,  # landscape photos become landscape pieces
    "fit_background": "#ffffff",
    "border_in": 0.0,  # white border inside each piece (hides small cutting errors)
    "design": "",  # design drawn around every photo of this size ('' = none); a photo can have its own
    "template": "",  # optional PNG frame with a transparent window (older, simpler than a design)
    "template_landscape": "",
    "photo_area": [0, 0, 1, 1],
    # white space around the photo, inches: [top, right, bottom, left] (polaroid style: more below)
    "frame_in": [0, 0, 0, 0],
    # a line round each piece to cut on: each side on/off and its distance from the piece edge
    # (inches, + = out in the gap, - = in on the piece), [top, right, bottom, left] of the piece
    "cut_border": {"enabled": False, "sides": [True, True, True, True], "offset_in": [0, 0, 0, 0],
                   "width_mm": 0.25, "color": "#7a7a7a", "style": "solid",
                   "keep_marks": False},  # False = the border line replaces the cutting marks on the piece
    "mix": False,  # True = printed on the shared mixed sheet together with other sizes
    "kind": "",  # what the size is for (magnet, instant photo, visiting card...), for the size library
    "text": {"enabled": False, "content": "{event} | {date}", "area": [0, 0.9, 1, 0.1],
             "size_pt": 9, "color": "#ffffff", "in_frame": True},
    "sheet": {
        "preset": "A4",  # A4, A3, A5, A6, Letter, Legal, 4x6, 5x7, ... or Custom
        "size_in": [8.27, 11.69],  # used when preset is Custom
        "orientation": "auto",  # auto | portrait | landscape
        "margin_in": 0.2,  # blank edge of the sheet (most A4 printers cannot print the last ~5 mm)
        "gap_in": 0.1,  # space between pieces, for cutting
        "layout": "auto",  # auto = as many as fit, or [columns, rows]
        "rotate": True,  # allow turning pieces 90 degrees if more fit
        "cut_marks": True,
        "cut_style": "edge",  # edge = marks in the margin, corners = at each piece, outline / dashed = round each piece
        "align": "top",  # where a part-full sheet's pieces go: top | middle | bottom
        "label": True,  # small "sheet 12 · photos #34 #35" line in the bottom margin
    },
}

# one shared sheet for every size marked "mix": different sizes printed together
MIXED_SHEET_BASE: dict = {
    "preset": "A4",
    "size_in": [8.27, 11.69],
    "orientation": "portrait",  # portrait | landscape
    "margin_in": 0.2,
    "gap_in": 0.12,
    "rotate": True,
    "align": "top",
    "cut_marks": True,
    "cut_style": "corners",
    "label": True,
}


def _product(**kw) -> dict:
    p = copy.deepcopy(PRODUCT_BASE)
    sheet = kw.pop("sheet", {})
    p.update(kw)
    p["sheet"].update(sheet)
    return p


DEFAULT_PRODUCTS: dict = {
    "magnet_2x2_a4": _product(label="Magnet 2x2 in on A4", size_in=[2, 2]),
    "magnet_2_5x3_5_a4": _product(label="Magnet 2.5x3.5 in on A4", size_in=[2.5, 3.5]),
    "magnet_2x3_a4": _product(label="Magnet 2x3 in on A4", size_in=[2, 3]),
    "magnet_2x3_4x6": _product(label="Magnet 2x3 in on 4x6 (photo printer)", size_in=[2, 3],
                               sheet={"preset": "4x6", "size_in": [4, 6], "orientation": "portrait",
                                      "margin_in": 0.0, "gap_in": 0.0, "label": False}),
    "photo_4x6": _product(label="Photo 4x6 in", size_in=[4, 6], match_orientation=True,
                          sheet={"preset": "4x6", "size_in": [4, 6], "margin_in": 0.0, "gap_in": 0.0,
                                 "cut_marks": False, "label": False}),
}

DEFAULTS: dict = {
    "config_version": 4,
    "event": {
        "name": "My Event",
        "folder": "events/my_event",
        "date_text": "",  # empty = today's date
    },
    "network": {
        # Optional: shown as a "join Wi-Fi" QR code on the dashboard
        "wifi_ssid": "",
        "wifi_password": "",
    },
    "server": {
        "port": 8080,
        "https_port": 8443,  # live camera for phones (0 = off)
        "open_browser": True,
        "dashboard_pin": "",  # empty = no PIN. Phones can always use the upload page.
    },
    "report": {"currency": "₹"},
    "update": {"repo": "nanitdr006/stallsync", "auto_check": True},
    "ui": {"theme": "light", "sound": True, "accent": "coral"},
    "sources": {
        "hot_folders": ["hotfolder"],
        "recursive": True,
        "ftp": {
            "enabled": True,
            "port": 2121,
            "passive_ports": [60000, 60050],
            "users": {"cam1": "1234"},
        },
        "upload": {"enabled": True, "max_side": 0, "jpeg_quality": 95},  # 0 = phones send the original file
        "extensions": [".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"],
    },
    "active_product": "magnet_2_5x3_5_a4",
    "products": DEFAULT_PRODUCTS,
    "mixed_sheet": MIXED_SHEET_BASE,
    "adjust": {  # colour look for new photos (each photo can also have its own)
        "preset": "none",  # none | vivid | warm | cool | indoor | outdoor | soft | bw | sepia
        "auto": False,  # auto-fix dull or dark photos (auto contrast)
        "brightness": 1.0,
        "contrast": 1.0,
        "saturation": 1.0,
        "sharpness": 1.0,
        "warmth": 0,  # -40 (cooler, blue) .. 40 (warmer, orange)
    },
    "print": {
        "mode": "auto",  # auto = print as soon as ready, approve = operator clicks Print
        "backend": "auto",  # auto | windows | cups | folder (folder = save sheets only, no printing)
        "printers": [""],  # one or more printers; "" = system default printer
        "check_status": True,  # ask Windows if the printer is ready before each sheet
        "send_tries": 3,  # tries to hand a sheet to the driver before it counts as failed
        "send_timeout_sec": 90,  # a driver that does not answer in this time fails the sheet
        "paper": "auto",  # auto = tell the printer the sheet size (A4, A3...), driver = use the driver's setting
        "copies": 1,  # pieces per photo in auto mode
        "batch_wait_sec": 15,  # wait this long to fill a sheet, then print what we have
        "batch_timer": False,  # True = a part-full sheet prints by itself after batch_wait_sec
        "auto_print_full": False,  # True = a full sheet prints by itself; False = it waits for Print
        "mirror": False,  # print mirror image (sublimation / transfer paper)
        "sheet_copies": 1,  # print every sheet this many times
        # per printer: quality (driver|high|normal|draft), color (driver|color|mono), media / bin
        # (driver codes from Print settings), offset_x_mm, offset_y_mm, scale_x_pct, scale_y_pct
        "printer_options": {},
        "scale": "fill",  # fill = actual size (recommended), fit = shrink into the printable area
        # your logo printed in the white gaps between neighbouring pieces on a sheet
        "gap_logo": {
            "enabled": False,
            "image": "b:mark.png",  # b: = bundled Dear Moments logo, a:<file> = a picture you uploaded
            "size": 0.8,  # share of the gap the logo may fill (0.3 .. 1)
            "margins": False,  # also in the blank edge around the pieces
            "products": [],  # sizes that get it ([] = every size)
        },
    },
    # this stall can be watched and controlled from another place over its internet link
    "remote": {"enabled": False, "code": "", "name": ""},
    # other stalls you watch from this laptop: [{"id", "name", "url", "code"}]
    "locations": [],
    # QR page for customers: they pick photos from their gallery, a size, a design and their name
    "customer": {
        "enabled": True,
        "title": "Send your photos",
        "message": "Show your order number at the counter to pay and collect your magnets.",
        "ask_name": True,
        "products": [],  # sizes customers may choose ([] = every size)
        "designs": [],  # designs customers may choose ([] = every design marked for customers)
        "allow_no_design": True,
        "max_photos": 20,
        "max_copies": 10,
        "auto_print": False,  # False = customer photos wait in Waiting until you press Print
        # customers on their own mobile data: a public https link to the customer page only
        # (needs internet on this laptop, e.g. a phone on USB tethering). See stallsync/internet.py
        "internet": {"enabled": False, "mode": "quick", "token": "", "url": "", "port": 8091},
    },
    "processing": {"workers": 3},
}

CROP_MODES = ("center", "face_center", "fit")
PRESETS = ("none", "vivid", "warm", "cool", "indoor", "outdoor", "soft", "bw", "sepia")


def app_dir() -> Path:
    """Folder of the program itself (the .exe folder, or the source checkout)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Folder with config.yaml, events/, templates/ and the hot folder.

    The installed app keeps its data in C:\\DearMoments (C:\\StallSync on laptops that
    had StallSync before; or STALLSYNC_HOME), apart from
    the program files, so updates never touch your photos or settings. Running from
    source, the data lives next to the code."""
    env = os.environ.get("STALLSYNC_HOME")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        if sys.platform == "win32":
            root = os.environ.get("SystemDrive", "C:")
        else:
            root = str(Path.home())
        old = Path(root + "/StallSync")  # installs from before the Dear Moments name keep their folder
        return old if old.is_dir() else Path(root + "/DearMoments")
    return app_dir()


def resource_dir() -> Path:
    """Folder with bundled read-only files (web/)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return app_dir()


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "products" and k != "users":
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


class ConfigError(ValueError):
    pass


def normalize_product(p: dict) -> dict:
    """Fill missing keys and keep the sheet size in step with its preset."""
    from .layout import SHEET_PRESETS

    out = deep_merge(PRODUCT_BASE, p)
    given = (p or {}).get("sheet") or {}
    out["sheet"] = deep_merge(PRODUCT_BASE["sheet"], given)
    sh = out["sheet"]
    if "preset" not in given and "size_in" in given:  # a size without a preset name
        size = sorted(float(v) for v in given["size_in"])
        sh["preset"] = next((k for k, (w, h, _, _) in SHEET_PRESETS.items() if sorted([w, h]) == size), "Custom")
    if sh.get("preset") in SHEET_PRESETS:
        w, h, _, _ = SHEET_PRESETS[sh["preset"]]
        sh["size_in"] = [w, h]
    elif not sh.get("preset"):
        sh["preset"] = "Custom"
    lay = sh.get("layout")
    if isinstance(lay, (list, tuple)) and len(lay) == 2:
        sh["layout"] = [int(lay[0]), int(lay[1])]
    else:
        sh["layout"] = "auto"
    return out


def normalize_mixed(m: dict) -> dict:
    """The mixed sheet with every key, its size in step with its paper name."""
    from .layout import SHEET_PRESETS

    out = deep_merge(MIXED_SHEET_BASE, m or {})
    if out.get("preset") in SHEET_PRESETS:
        w, h, _, _ = SHEET_PRESETS[out["preset"]]
        out["size_in"] = [w, h]
    else:
        out["preset"] = "Custom"
    if out.get("orientation") not in ("portrait", "landscape"):
        out["orientation"] = "portrait"
    if out.get("align") not in ("top", "middle", "bottom"):
        out["align"] = "top"
    return out


def product_problems(p: dict) -> list[str]:
    """Return human readable problems with a product definition (empty = OK)."""
    from .layout import layout_problems

    problems = []
    try:
        pw, ph = (float(x) for x in p["size_in"])
        dpi = int(p.get("dpi", 300))
        border = float(p.get("border_in", 0) or 0)
        sw, sh = (float(x) for x in (p.get("sheet") or {}).get("size_in") or (1, 1))
        margin = float((p.get("sheet") or {}).get("margin_in", 0) or 0)
        gap = float((p.get("sheet") or {}).get("gap_in", 0) or 0)
    except Exception as e:  # noqa: BLE001
        return [f"size or sheet settings are missing or wrong ({e})"]
    if pw <= 0 or ph <= 0 or pw > 40 or ph > 40:
        problems.append("piece width and height must be between 0 and 40 inches")
    if sw <= 0 or sh <= 0 or sw > 60 or sh > 60:
        problems.append("sheet width and height must be between 0 and 60 inches")
    if not 72 <= dpi <= 1200:
        problems.append("dpi must be between 72 and 1200")
    if border < 0 or border * 2 >= min(pw, ph):
        problems.append("the white border is too wide for this piece")
    if margin < 0 or gap < 0:
        problems.append("margin and gap cannot be negative")
    try:
        ft, fr, fb, fl = (float(v or 0) for v in (p.get("frame_in") or [0, 0, 0, 0]))
    except (TypeError, ValueError):
        ft = fr = fb = fl = -1
    if min(ft, fr, fb, fl) < 0:
        problems.append("the white space round the photo cannot be negative")
    elif ft + fb + 2 * border >= ph - 0.1 or fl + fr + 2 * border >= pw - 0.1:
        problems.append("the white space round the photo leaves no room for the photo")
    cb = p.get("cut_border") or {}
    if cb.get("enabled"):
        try:
            offs = [float(v or 0) for v in (cb.get("offset_in") or [0, 0, 0, 0])]
            width = float(cb.get("width_mm", 0.25))
        except (TypeError, ValueError):
            offs, width = [99], -1
        if len(offs) != 4 or min(offs) < -0.5 or max(offs) > 1:
            problems.append("border line distances must be between -0.5 and 1 inch (about -12 to 25 mm)")
        if not 0.05 <= width <= 3:
            problems.append("border line thickness must be between 0.05 and 3 mm")
        if cb.get("style", "solid") not in ("solid", "dashed", "dotted"):
            problems.append("border line style must be solid, dashed or dotted")
    if (p.get("sheet") or {}).get("align", "top") not in ("top", "middle", "bottom"):
        problems.append("sheet align must be top, middle or bottom")
    if p.get("crop", "center") not in CROP_MODES:
        problems.append(f"crop must be one of {', '.join(CROP_MODES)}")
    if not problems:
        problems += layout_problems(p)
    return problems


def migrate(raw: dict) -> bool:
    """Upgrade an older config.yaml in place. Returns True if something changed."""
    from .layout import SHEET_PRESETS

    changed = False
    pr = raw.get("print") or {}
    if "printer" in pr:  # Phase 1 had one "printer"; Phase 2+ has a list
        if "printers" not in pr:
            pr["printers"] = [pr.get("printer") or ""]
        del pr["printer"]
        changed = True
    if int(raw.get("config_version", 1) or 1) < 3:
        prods = raw.get("products")
        if isinstance(prods, dict):
            for p in prods.values():
                if not isinstance(p, dict):
                    continue
                # plain white sheets: drop the sample navy/gold frame and its text
                if "sample_frame" in str(p.get("template") or ""):
                    p["template"] = ""
                    p["photo_area"] = [0, 0, 1, 1]
                    p.setdefault("text", {})["enabled"] = False
                sh = p.setdefault("sheet", {})
                if "preset" not in sh:
                    size = [float(v) for v in (sh.get("size_in") or [4, 6])]
                    name = "Custom"
                    for k, (w, h, _, _) in SHEET_PRESETS.items():
                        if sorted(size) == sorted([w, h]):
                            name = k
                            break
                    sh["preset"] = name
                    sh["orientation"] = "portrait" if size[0] <= size[1] else "landscape"
                    sh.setdefault("margin_in", 0.0)
                    sh.setdefault("rotate", False)  # keep the exact layout the operator chose
                    sh.setdefault("label", False)
            for k, v in DEFAULT_PRODUCTS.items():  # the new A4 products
                prods.setdefault(k, copy.deepcopy(v))
        raw["config_version"] = 3
        changed = True
    if int(raw.get("config_version", 1) or 1) < 4:
        # 3.4: phones and customers send their original photos; earlier versions shrank them to 2400 px
        up = ((raw.get("sources") or {}).get("upload") or {})
        if int(up.get("max_side", 0) or 0) == 2400:
            up["max_side"] = 0
        raw["config_version"] = 4
        changed = True
    return changed


class Config:
    def __init__(self, path: str | os.PathLike | None = None):
        self.path = Path(path) if path else data_dir() / "config.yaml"
        self.lock = threading.RLock()
        self.data: dict = {}
        self.load()

    # ---- load / save -------------------------------------------------
    def load(self) -> None:
        raw = {}
        if self.path.exists():
            with open(self.path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
        existed = self.path.exists()
        changed = migrate(raw) if existed else False
        with self.lock:
            merged = deep_merge(DEFAULTS, raw)
            merged["products"] = {pid: normalize_product(prod) for pid, prod in merged["products"].items()}
            merged["mixed_sheet"] = normalize_mixed(merged.get("mixed_sheet") or {})
            self.data = merged
            self.validate()
        if changed:
            try:  # keep the old file, then write the upgraded one
                import shutil

                shutil.copy2(self.path, self.path.with_name(self.path.name + ".bak"))
            except OSError:
                pass
            self.save()
        elif not existed:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.save()

    def validate(self) -> None:
        d = self.data
        if not d["products"]:
            raise ConfigError("there must be at least one product")
        if d["active_product"] not in d["products"]:
            raise ConfigError(f"active_product '{d['active_product']}' is not in products")
        printers = d["print"].get("printers")
        if not isinstance(printers, list):
            d["print"]["printers"] = [str(printers or "")]
        # unique names, keep order; at least one entry ("" = default printer)
        seen = []
        for n in d["print"]["printers"]:
            n = str(n or "").strip()
            if n not in seen:
                seen.append(n)
        d["print"]["printers"] = seen or [""]
        if d["print"]["mode"] not in ("auto", "approve"):
            raise ConfigError("print.mode must be 'auto' or 'approve'")
        for pid, p in d["products"].items():
            probs = product_problems(p)
            if probs:
                raise ConfigError(f"product '{pid}': " + "; ".join(probs))
        mixed = d.get("mixed_sheet") or {}
        if any(p.get("mix") for p in d["products"].values()):
            from .layout import pack_mixed

            for pid, p in d["products"].items():
                if p.get("mix") and not pack_mixed(mixed, [tuple(p["size_in"])]):
                    raise ConfigError(f"{p.get('label', pid)} does not fit on the mixed sheet "
                                      f"({mixed.get('preset')}, {mixed.get('margin_in')} in margins)")

    def save(self) -> None:
        with self.lock:
            tmp = self.path.with_suffix(".yaml.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("# Dear Moments settings. The dashboard edits this file too.\n")
                f.write("# Every option is explained in config.example.yaml and README.md.\n")
                yaml.safe_dump(self.data, f, sort_keys=False, allow_unicode=True)
            os.replace(tmp, self.path)

    def update(self, changes: dict) -> None:
        """Merge changes (same shape as config), validate, save. Rolls back on error."""
        with self.lock:
            old = copy.deepcopy(self.data)
            new = deep_merge(self.data, changes)
            if "products" in changes:  # products merge per product, not wholesale
                new["products"] = copy.deepcopy(old["products"])
                for pid, prod in changes["products"].items():
                    merged = deep_merge(old["products"].get(pid, {}), prod)
                    if "sheet" in (prod or {}):
                        merged["sheet"] = deep_merge(old["products"].get(pid, {}).get("sheet", {}), prod["sheet"])
                    new["products"][pid] = normalize_product(merged)
            if "mixed_sheet" in changes:
                new["mixed_sheet"] = normalize_mixed(new.get("mixed_sheet") or {})
            self.data = new
            try:
                self.validate()
            except ConfigError:
                self.data = old
                raise
            self.save()

    def set_product(self, pid: str, product: dict) -> None:
        """Create or fully replace one product."""
        product = {k: v for k, v in product.items() if k != "id"}
        with self.lock:
            old = copy.deepcopy(self.data)
            self.data["products"][pid] = normalize_product(product)
            try:
                self.validate()
            except ConfigError:
                self.data = old
                raise
            self.save()

    def delete_product(self, pid: str) -> None:
        with self.lock:
            if pid not in self.data["products"]:
                raise ConfigError("no such product")
            if len(self.data["products"]) == 1:
                raise ConfigError("the last product cannot be deleted")
            if pid == self.data["active_product"]:
                raise ConfigError("choose another product first: this one is in use for new photos")
            del self.data["products"][pid]
            self.save()

    # ---- helpers -----------------------------------------------------
    def get(self, dotted: str, default=None):
        cur = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def product(self, pid: str | None = None) -> dict:
        with self.lock:
            pid = pid or self.data["active_product"]
            p = copy.deepcopy(self.data["products"][pid])
            p["id"] = pid
            return p

    def resolve(self, rel: str) -> Path:
        """Resolve a path from the config relative to the folder of config.yaml."""
        p = Path(os.path.expandvars(os.path.expanduser(rel)))
        return p if p.is_absolute() else self.path.resolve().parent / p

    def event_dir(self) -> Path:
        return self.resolve(self.data["event"]["folder"])

    def snapshot(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.data)
