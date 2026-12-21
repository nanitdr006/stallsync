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

DEFAULTS: dict = {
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
        "open_browser": True,
        "dashboard_pin": "",  # empty = no PIN. Phones can always use the upload page.
    },
    "report": {"currency": "₹"},
    "sources": {
        "hot_folders": ["hotfolder"],
        "recursive": True,
        "ftp": {
            "enabled": True,
            "port": 2121,
            "passive_ports": [60000, 60050],
            "users": {"cam1": "1234"},
        },
        "upload": {"enabled": True, "max_side": 2400, "jpeg_quality": 90},
        "extensions": [".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"],
    },
    "active_product": "magnet_2x3",
    "products": {
        "magnet_2x3": {
            "label": "Magnet 2x3 in (4 per 4x6 sheet)",
            "price": 0,
            "size_in": [2, 3],
            "dpi": 300,
            "crop": "face_center",
            "match_orientation": False,
            "fit_background": "#ffffff",
            "template": "templates/sample_frame_2x3.png",
            "template_landscape": "",
            "photo_area": [0.06, 0.05, 0.88, 0.78],
            "text": {
                "enabled": True,
                "content": "{event}",
                "area": [0.0, 0.84, 1.0, 0.14],
                "size_pt": 9,
                "color": "#ffffff",
            },
            "sheet": {"size_in": [4, 6], "layout": [2, 2], "gap_in": 0.0, "cut_marks": True},
        },
        "magnet_2_5x3_5": {
            "label": "Magnet 2.5x3.5 in (2 per 6x4 sheet)",
            "price": 0,
            "size_in": [2.5, 3.5],
            "dpi": 300,
            "crop": "face_center",
            "match_orientation": False,
            "fit_background": "#ffffff",
            "template": "",
            "template_landscape": "",
            "photo_area": [0, 0, 1, 1],
            "text": {"enabled": False, "content": "{event} | {date}", "area": [0, 0.9, 1, 0.1],
                     "size_pt": 9, "color": "#ffffff"},
            "sheet": {"size_in": [6, 4], "layout": [2, 1], "gap_in": 0.3, "cut_marks": True},
        },
        "photo_4x6": {
            "label": "Photo 4x6 in (1 per sheet)",
            "price": 0,
            "size_in": [4, 6],
            "dpi": 300,
            "crop": "face_center",
            "match_orientation": True,
            "fit_background": "#ffffff",
            "template": "",
            "template_landscape": "",
            "photo_area": [0, 0, 1, 1],
            "text": {"enabled": False, "content": "{event} | {date}", "area": [0, 0.92, 1, 0.08],
                     "size_pt": 12, "color": "#ffffff"},
            "sheet": {"size_in": [4, 6], "layout": [1, 1], "gap_in": 0.0, "cut_marks": False},
        },
    },
    "adjust": {
        "preset": "none",  # none | indoor | outdoor | warm | vivid | bw
        "brightness": 1.0,
        "contrast": 1.0,
        "saturation": 1.0,
        "sharpness": 1.0,
    },
    "print": {
        "mode": "auto",  # auto = print as soon as ready, approve = operator clicks Print
        "backend": "auto",  # auto | windows | cups | folder (folder = save sheets only, no printing)
        "printers": [""],  # one or more printers; "" = system default printer
        "check_status": True,  # ask Windows if the printer is ready before each sheet
        "copies": 1,  # magnets per photo in auto mode
        "batch_wait_sec": 15,  # wait this long to fill a sheet, then print what we have
        "scale": "fill",  # fill = edge to edge (borderless), fit = keep inside printable area
    },
    "processing": {"workers": 3},
}

CROP_MODES = ("center", "face_center", "fit")
PRESETS = ("none", "indoor", "outdoor", "warm", "vivid", "bw")


def app_dir() -> Path:
    """Folder that holds config.yaml, web/, templates/ (works for the PyInstaller exe too)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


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


def product_problems(p: dict) -> list[str]:
    """Return human readable problems with a product definition (empty = OK)."""
    problems = []
    try:
        pw, ph = (float(x) for x in p["size_in"])
        sw, sh = (float(x) for x in p["sheet"]["size_in"])
        cols, rows = (int(x) for x in p["sheet"]["layout"])
        gap = float(p["sheet"].get("gap_in", 0))
    except Exception as e:  # noqa: BLE001
        return [f"size_in / sheet settings are missing or wrong ({e})"]
    if cols < 1 or rows < 1:
        problems.append("sheet.layout must be at least [1, 1]")
    need_w = cols * pw + (cols - 1) * gap
    need_h = rows * ph + (rows - 1) * gap
    if need_w > sw + 1e-6 or need_h > sh + 1e-6:
        problems.append(
            f"{cols}x{rows} pieces of {pw}x{ph} in need {need_w:.2f}x{need_h:.2f} in, "
            f"but the sheet is only {sw}x{sh} in"
        )
    if p.get("crop", "center") not in CROP_MODES:
        problems.append(f"crop must be one of {', '.join(CROP_MODES)}")
    return problems


class Config:
    def __init__(self, path: str | os.PathLike | None = None):
        self.path = Path(path) if path else app_dir() / "config.yaml"
        self.lock = threading.RLock()
        self.data: dict = {}
        self.load()

    # ---- load / save -------------------------------------------------
    def load(self) -> None:
        raw = {}
        if self.path.exists():
            with open(self.path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
        # Phase 1 configs had a single "printer"; Phase 2 has a list "printers"
        pr = raw.get("print") or {}
        if "printer" in pr:
            if "printers" not in pr:
                pr["printers"] = [pr.get("printer") or ""]
            del pr["printer"]
        with self.lock:
            merged = deep_merge(DEFAULTS, raw)
            # each product gets the default product keys it is missing
            base_product = DEFAULTS["products"]["photo_4x6"]
            merged["products"] = {
                pid: deep_merge(base_product, prod) for pid, prod in merged["products"].items()
            }
            self.data = merged
            self.validate()

    def validate(self) -> None:
        d = self.data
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

    def save(self) -> None:
        with self.lock:
            tmp = self.path.with_suffix(".yaml.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("# StallSync settings. Edited by the dashboard Settings page too.\n")
                f.write("# See README.md for what every option means.\n")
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
                    new["products"][pid] = deep_merge(old["products"].get(pid, {}), prod)
            self.data = new
            try:
                self.validate()
            except ConfigError:
                self.data = old
                raise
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
