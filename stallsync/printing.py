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


class FolderBackend:
    """Does not print. Sheets are already saved in the event's sheets/ folder."""

    name = "folder"

    def list_printers(self) -> list[str]:
        return []

    def default_printer(self) -> str:
        return ""

    def status(self, printer: str) -> tuple[bool, str]:
        return True, "Save-only mode (no printer)"

    def print_image(self, path: Path, printer: str, title: str, scale: str, paper: dict | None = None,
                    output: str | None = None) -> None:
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

    def print_image(self, path: Path, printer: str, title: str, scale: str, paper: dict | None = None,
                    output: str | None = None) -> None:
        cmd = ["lp", "-t", title]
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
    """Prints with the Windows printer driver. Set paper size (e.g. 4x6) once in the
    printer's Printing Preferences; StallSync scales the sheet to that paper."""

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
            return False, f"{name}: {e}"
        st = info.get("Status", 0)
        words = [w for f, w in self._FLAGS.items() if st & f]
        jobs = info.get("cJobs", 0)
        ok = not (st & self._BLOCKING)
        text = f"{name}: " + (", ".join(words) if words else "Ready") + (f" ({jobs} in Windows queue)" if jobs else "")
        return ok, text

    @staticmethod
    def _devmode(name: str, paper: dict | None):
        """The printer's own settings, with the paper set to our sheet size when we know it."""
        import win32print

        h = win32print.OpenPrinter(name)
        try:
            dm = win32print.GetPrinter(h, 2)["pDevMode"]
            if dm is None or not paper:
                return dm
            DM_ORIENTATION, DM_PAPERSIZE, DM_PAPERLENGTH, DM_PAPERWIDTH = 0x1, 0x2, 0x4, 0x8
            dm.Orientation = 1  # portrait; the sheet image is turned to match the paper
            if paper.get("code"):
                dm.PaperSize = int(paper["code"])
                dm.Fields = (dm.Fields | DM_PAPERSIZE | DM_ORIENTATION) & ~(DM_PAPERLENGTH | DM_PAPERWIDTH)
            else:  # custom size in tenths of a millimetre; many photo printers accept it
                dm.PaperSize = 256  # DMPAPER_USER
                dm.PaperWidth = int(round(paper["w_in"] * 254))
                dm.PaperLength = int(round(paper["h_in"] * 254))
                dm.Fields = dm.Fields | DM_PAPERSIZE | DM_PAPERWIDTH | DM_PAPERLENGTH | DM_ORIENTATION
            # let the driver check and complete the settings
            win32print.DocumentProperties(0, h, name, dm, dm, 2 | 8)  # DM_OUT_BUFFER | DM_IN_BUFFER
            return dm
        finally:
            win32print.ClosePrinter(h)

    def print_image(self, path: Path, printer: str, title: str, scale: str, paper: dict | None = None,
                    output: str | None = None) -> None:
        import win32con
        import win32gui
        import win32ui
        from PIL import ImageWin

        name = printer or self.default_printer()
        if not name:
            raise PrinterError("No printer selected and no Windows default printer")
        img = Image.open(path)
        img.load()
        hdc = None
        try:
            try:
                dm = self._devmode(name, paper)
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
            if output:
                hdc.StartDoc(title, output)
            else:
                hdc.StartDoc(title)
            hdc.StartPage()
            ImageWin.Dib(img.convert("RGB")).draw(hdc.GetHandleOutput(), (x, y, x + w, y + h))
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
