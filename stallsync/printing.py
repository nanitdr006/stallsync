"""Printer backends: Windows (GDI), CUPS (macOS/Linux) and Folder (save only)."""
from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

log = logging.getLogger("stallsync.printing")


class PrinterError(RuntimeError):
    pass


QUALITY = {"high": -4, "normal": -3, "low": -2, "draft": -1}  # DEVMODE DMRES_*


def caps_empty() -> dict:
    return {"media": [], "bins": [], "can_open_preferences": False}


class FolderBackend:
    """Does not print. Sheets are already saved in the event's sheets/ folder."""

    name = "folder"

    def list_printers(self) -> list[str]:
        return []

    def default_printer(self) -> str:
        return ""

    def status(self, printer: str) -> tuple[bool, str]:
        return True, "Save-only mode (no printer)"

    def caps(self, printer: str) -> dict:
        return caps_empty()

    def print_image(self, path: Path, printer: str, title: str, scale: str, paper: dict | None = None,
                    output: str | None = None, options: dict | None = None, image=None) -> None:
        log.info("folder backend: sheet saved at %s (not printed)", path)


class CupsBackend:
    name = "cups"

    def list_printers(self) -> list[str]:
        try:
            out = subprocess.run(["lpstat", "-e"], capture_output=True, text=True, timeout=5).stdout
            return [l.strip() for l in out.splitlines() if l.strip()]
        except Exception:  # noqa: BLE001
            return []

    def default_printer(self) -> str:
        try:
            out = subprocess.run(["lpstat", "-d"], capture_output=True, text=True, timeout=5).stdout
            return out.split(":", 1)[1].strip() if ":" in out else ""
        except Exception:  # noqa: BLE001
            return ""

    def status(self, printer: str) -> tuple[bool, str]:
        p = printer or self.default_printer()
        if not p:
            return False, "No printer found"
        try:
            out = subprocess.run(["lpstat", "-p", p], capture_output=True, text=True, timeout=5).stdout
        except Exception as e:  # noqa: BLE001
            return False, str(e)
        ok = "disabled" not in out
        return ok, out.strip() or p

    def caps(self, printer: str) -> dict:
        return caps_empty()

    def print_image(self, path: Path, printer: str, title: str, scale: str, paper: dict | None = None,
                    output: str | None = None, options: dict | None = None, image=None) -> None:
        options = options or {}
        cmd = ["lp", "-t", title]
        q = {"high": "5", "normal": "4", "low": "3", "draft": "3"}.get(str(options.get("quality") or ""))
        if q:
            cmd += ["-o", f"print-quality={q}"]
        if options.get("color") == "mono":
            cmd += ["-o", "print-color-mode=monochrome"]
        if printer:
            cmd += ["-d", printer]
        if paper:
            preset = str(paper.get("preset") or "")
            media = {"A3": "A3", "A4": "A4", "A5": "A5", "A6": "A6", "Letter": "Letter", "Legal": "Legal",
                     "Tabloid (11x17)": "Tabloid"}.get(preset)
            if not media:
                media = f"Custom.{paper['w_in']:g}x{paper['h_in']:g}in"
            cmd += ["-o", f"media={media}"]
        cmd += ["-o", "fit-to-page" if scale == "fit" else "fill", str(path)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise PrinterError(r.stderr.strip() or "lp failed")


class WindowsBackend:
    """Prints with the Windows printer driver, starting from the user's Printing Preferences
    and applying the sheet's paper size and the options from Print settings."""

    name = "windows"

    # PRINTER_STATUS_* flags -> words for the dashboard
    _FLAGS = {
        0x00000001: "Paused",
        0x00000002: "Error",
        0x00000008: "Paper jam",
        0x00000010: "Paper out",
        0x00000020: "Manual feed needed",
        0x00000040: "Paper problem",
        0x00000080: "Offline",
        0x00000400: "Output bin full",
        0x00040000: "Ink/ribbon low",
        0x00080000: "Ink/ribbon out",
        0x00100000: "Door open",
        0x00400000: "Not available",
        0x00800000: "Operator intervention needed",
    }
    _BLOCKING = 0x1 | 0x2 | 0x8 | 0x10 | 0x20 | 0x40 | 0x80 | 0x400 | 0x80000 | 0x100000 | 0x400000 | 0x800000

    def __init__(self) -> None:
        import win32print  # noqa: F401  (fail early if pywin32 is missing)
        self._dm_cache: dict = {}  # driver settings per printer/paper/options: asking the driver
        # again for every sheet can take seconds with some photo printer drivers

    def devmode(self, name: str, paper: dict | None, options: dict | None):
        import json
        import time as _t

        key = json.dumps([name, paper, options], sort_keys=True, default=str)
        hit = self._dm_cache.get(key)
        if hit and _t.time() - hit[1] < 600:
            return hit[0]
        dm = self._devmode(name, paper, options)
        if len(self._dm_cache) > 40:
            self._dm_cache.clear()
        self._dm_cache[key] = (dm, _t.time())
        return dm

    def warm_up(self, name: str, paper: dict | None, options: dict | None) -> None:
        """Ask the driver once in the background so the first sheet goes out quickly."""
        try:
            self.devmode(name or self.default_printer(), paper, options)
        except Exception as e:  # noqa: BLE001
            log.info("warm-up %s: %s", name, e)

    def list_printers(self) -> list[str]:
        import win32print

        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return [p[2] for p in win32print.EnumPrinters(flags)]

    def default_printer(self) -> str:
        import win32print

        try:
            return win32print.GetDefaultPrinter()
        except Exception:  # noqa: BLE001
            return ""

    def status(self, printer: str) -> tuple[bool, str]:
        import win32print

        name = printer or self.default_printer()
        if not name:
            return False, "No printer found"
        try:
            h = win32print.OpenPrinter(name)
            try:
                info = win32print.GetPrinter(h, 2)
            finally:
                win32print.ClosePrinter(h)
        except Exception as e:  # noqa: BLE001
            return False, f"{name}: cannot open the printer ({e})"
        st = info.get("Status", 0)
        words = [w for f, w in self._FLAGS.items() if st & f]
        jobs = info.get("cJobs", 0)
        ok = not (st & self._BLOCKING)
        text = f"{name}: " + (", ".join(words) if words else "Ready") + (f" ({jobs} in Windows queue)" if jobs else "")
        return ok, text

    @staticmethod
    def _base_devmode(h):
        """The printer's settings as this Windows user set them in Printing Preferences."""
        import win32print

        for level in (9, 2):  # 9 = this user's preferences, 2 = the printer's defaults
            try:
                dm = win32print.GetPrinter(h, level)["pDevMode"]
            except Exception:  # noqa: BLE001
                dm = None
            if dm is not None:
                return dm
        return None

    @classmethod
    def _devmode(cls, name: str, paper: dict | None, options: dict | None = None):
        """Driver settings with our sheet size and the options from Print settings applied."""
        import win32print

        options = options or {}
        h = win32print.OpenPrinter(name)
        try:
            dm = cls._base_devmode(h)
            if dm is None:
                return None
            DM_ORIENTATION, DM_PAPERSIZE, DM_PAPERLENGTH, DM_PAPERWIDTH = 0x1, 0x2, 0x4, 0x8
            DM_DEFAULTSOURCE, DM_PRINTQUALITY, DM_COLOR, DM_MEDIATYPE = 0x200, 0x400, 0x800, 0x2000000
            changed = False
            if paper:
                dm.Orientation = 1  # portrait; the sheet image is turned to match the paper
                if paper.get("code"):
                    dm.PaperSize = int(paper["code"])
                    dm.Fields = (dm.Fields | DM_PAPERSIZE | DM_ORIENTATION) & ~(DM_PAPERLENGTH | DM_PAPERWIDTH)
                else:  # custom size in tenths of a millimetre; many photo printers accept it
                    dm.PaperSize = 256  # DMPAPER_USER
                    dm.PaperWidth = int(round(paper["w_in"] * 254))
                    dm.PaperLength = int(round(paper["h_in"] * 254))
                    dm.Fields = dm.Fields | DM_PAPERSIZE | DM_PAPERWIDTH | DM_PAPERLENGTH | DM_ORIENTATION
                changed = True
            q = QUALITY.get(str(options.get("quality") or ""))
            if q:
                dm.PrintQuality = q
                dm.Fields |= DM_PRINTQUALITY
                changed = True
            if options.get("color") in ("color", "mono"):
                dm.Color = 2 if options["color"] == "color" else 1
                dm.Fields |= DM_COLOR
                changed = True
            if str(options.get("media") or "").lstrip("-").isdigit():
                dm.MediaType = int(options["media"])
                dm.Fields |= DM_MEDIATYPE
                changed = True
            if str(options.get("bin") or "").lstrip("-").isdigit():
                dm.DefaultSource = int(options["bin"])
                dm.Fields |= DM_DEFAULTSOURCE
                changed = True
            if changed:  # let the driver check and complete the settings
                win32print.DocumentProperties(0, h, name, dm, dm, 2 | 8)  # DM_OUT_BUFFER | DM_IN_BUFFER
            return dm
        finally:
            win32print.ClosePrinter(h)

    def caps(self, printer: str) -> dict:
        """Paper types and trays this printer's driver offers (for Print settings)."""
        import win32print

        name = printer or self.default_printer()
        out = {"media": [], "bins": [], "can_open_preferences": True}
        if not name:
            return out
        try:
            h = win32print.OpenPrinter(name)
            try:
                port = win32print.GetPrinter(h, 2).get("pPortName") or ""
            finally:
                win32print.ClosePrinter(h)
        except Exception as e:  # noqa: BLE001
            log.warning("caps %s: %s", name, e)
            return out

        def pairs(codes_cap: int, names_cap: int) -> list[dict]:
            try:
                codes = win32print.DeviceCapabilities(name, port, codes_cap)
                names = win32print.DeviceCapabilities(name, port, names_cap)
            except Exception as e:  # noqa: BLE001
                log.info("caps %s (%s): %s", name, codes_cap, e)
                return []
            if not isinstance(codes, (list, tuple)) or not isinstance(names, (list, tuple)):
                return []
            return [{"code": int(c), "name": str(n).strip("\x00 ")} for c, n in zip(codes, names) if str(n).strip("\x00 ")]

        out["bins"] = pairs(6, 12)  # DC_BINS, DC_BINNAMES
        out["media"] = pairs(35, 34)  # DC_MEDIATYPES, DC_MEDIATYPENAMES
        return out

    def open_preferences(self, printer: str) -> None:
        """Open the driver's own Printing Preferences window on the laptop."""
        name = printer or self.default_printer()
        if not name:
            raise PrinterError("No printer selected")
        subprocess.Popen(["rundll32.exe", "printui.dll,PrintUIEntry", "/e", "/n", name])

    def print_image(self, path: Path, printer: str, title: str, scale: str, paper: dict | None = None,
                    output: str | None = None, options: dict | None = None, image=None) -> None:
        import win32con
        import win32gui
        import win32ui
        from PIL import ImageWin

        name = printer or self.default_printer()
        if not name:
            raise PrinterError("No printer selected and no Windows default printer")
        if image is not None:  # the sheet straight from memory: no reading back from disk
            img = image
        else:
            img = Image.open(path)
            img.load()
        hdc = None
        try:
            try:
                dm = self.devmode(name, paper, options)
                hdc = win32ui.CreateDCFromHandle(win32gui.CreateDC("WINSPOOL", name, dm))
            except Exception as e:  # noqa: BLE001  (driver refused the paper size: use its defaults)
                log.warning("%s: could not set paper size (%s), using the driver's paper", name, e)
                hdc = win32ui.CreateDC()
                hdc.CreatePrinterDC(name)
            pw, ph = hdc.GetDeviceCaps(win32con.HORZRES), hdc.GetDeviceCaps(win32con.VERTRES)
            fw, fh = hdc.GetDeviceCaps(win32con.PHYSICALWIDTH), hdc.GetDeviceCaps(win32con.PHYSICALHEIGHT)
            offx, offy = hdc.GetDeviceCaps(win32con.PHYSICALOFFSETX), hdc.GetDeviceCaps(win32con.PHYSICALOFFSETY)
            # rotate the sheet to match the paper orientation
            if (img.width > img.height) != (fw > fh) and img.width != img.height:
                img = img.rotate(90, expand=True)
            if scale == "fit":
                ratio = min(pw / img.width, ph / img.height)
                w, h = int(img.width * ratio), int(img.height * ratio)
                x, y = (pw - w) // 2, (ph - h) // 2
            else:  # actual size on the physical paper; the driver clips the unprintable edge
                ratio = max(fw / img.width, fh / img.height)
                w, h = int(img.width * ratio), int(img.height * ratio)
                x, y = (fw - w) // 2 - offx, (fh - h) // 2 - offy
            o = options or {}
            sx, sy = float(o.get("scale_x_pct") or 100) / 100, float(o.get("scale_y_pct") or 100) / 100
            if abs(sx - 1) > 1e-4 or abs(sy - 1) > 1e-4:  # calibration: printer prints a bit big/small
                nw, nh = int(w * sx), int(h * sy)
                x, y, w, h = x - (nw - w) // 2, y - (nh - h) // 2, nw, nh
            dx, dy = float(o.get("offset_x_mm") or 0), float(o.get("offset_y_mm") or 0)
            if dx or dy:  # calibration: printer prints a bit off-centre
                x += int(dx / 25.4 * hdc.GetDeviceCaps(88))  # LOGPIXELSX
                y += int(dy / 25.4 * hdc.GetDeviceCaps(90))  # LOGPIXELSY
            if output:
                hdc.StartDoc(title, output)
            else:
                hdc.StartDoc(title)
            hdc.StartPage()
            out_hdc = hdc.GetHandleOutput()
            try:  # photo-quality scaling to the printer's dots (Windows' default mode drops detail)
                import ctypes

                gdi = ctypes.windll.gdi32
                gdi.SetStretchBltMode(out_hdc, 4)  # HALFTONE
                gdi.SetBrushOrgEx(out_hdc, 0, 0, None)
            except Exception:  # noqa: BLE001
                pass
            ImageWin.Dib(img if img.mode == "RGB" else img.convert("RGB")).draw(out_hdc, (x, y, x + w, y + h))
            hdc.EndPage()
            hdc.EndDoc()
        except PrinterError:
            raise
        except Exception as e:  # noqa: BLE001
            raise PrinterError(f"{name}: {e}") from e
        finally:
            if hdc is not None:
                try:
                    hdc.DeleteDC()
                except Exception:  # noqa: BLE001
                    pass


def make_backend(kind: str):
    kind = (kind or "auto").lower()
    if kind == "folder":
        return FolderBackend()
    if kind in ("auto", "windows") and sys.platform == "win32":
        try:
            return WindowsBackend()
        except ImportError:
            if kind == "windows":
                raise
            log.error("pywin32 is not installed - printing disabled. Run install.bat again.")
            return FolderBackend()
    if kind in ("auto", "cups") and shutil.which("lp"):
        return CupsBackend()
    if kind != "auto":
        log.error("printer backend '%s' is not available here, using save-only mode", kind)
    return FolderBackend()
