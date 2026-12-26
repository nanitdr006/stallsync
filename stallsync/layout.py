"""Sheet sizes and automatic arrangement of pieces (magnets / photos) on a sheet.

Everything is in inches. compute_layout() is the single source of truth used by
printing, validation and the live preview in the dashboard.
"""
from __future__ import annotations

import math

MM_PER_IN = 25.4

# name -> (width_in, height_in, windows_paper_code or None, short description)
SHEET_PRESETS: dict[str, tuple[float, float, int | None, str]] = {
    "A3": (11.69, 16.54, 8, "297 × 420 mm"),
    "A3+ (13x19)": (13.0, 19.0, None, "330 × 483 mm"),
    "A4": (8.27, 11.69, 9, "210 × 297 mm"),
    "A5": (5.83, 8.27, 11, "148 × 210 mm"),
    "A6": (4.13, 5.83, 70, "105 × 148 mm"),
    "Letter": (8.5, 11.0, 1, "216 × 279 mm"),
    "Legal": (8.5, 14.0, 5, "216 × 356 mm"),
    "Tabloid (11x17)": (11.0, 17.0, 3, "279 × 432 mm"),
    "4x6": (4.0, 6.0, None, "102 × 152 mm (10 × 15 cm)"),
    "5x7": (5.0, 7.0, None, "127 × 178 mm (13 × 18 cm)"),
    "6x8": (6.0, 8.0, None, "152 × 203 mm (15 × 20 cm)"),
    "8x10": (8.0, 10.0, None, "203 × 254 mm (20 × 25 cm)"),
    "8x12": (8.0, 12.0, None, "203 × 305 mm (20 × 30 cm)"),
}
CUSTOM = "Custom"


def preset_list() -> list[dict]:
    return [{"name": k, "w": v[0], "h": v[1], "mm": v[3]} for k, v in SHEET_PRESETS.items()]


def sheet_size(sheet: dict) -> tuple[float, float]:
    """Sheet width/height in inches (portrait as written in the preset)."""
    preset = sheet.get("preset") or CUSTOM
    if preset in SHEET_PRESETS:
        w, h, _, _ = SHEET_PRESETS[preset]
        return w, h
    w, h = (float(v) for v in sheet.get("size_in") or (4, 6))
    return w, h


def paper_code(sheet: dict) -> int | None:
    preset = sheet.get("preset") or CUSTOM
    return SHEET_PRESETS[preset][2] if preset in SHEET_PRESETS else None


def _fit(avail: float, piece: float, gap: float) -> int:
    if piece <= 0 or avail + 1e-9 < piece:
        return 0
    return int(math.floor((avail + gap) / (piece + gap) + 1e-9))


def compute_layout(product: dict) -> dict:
    """Best grid of pieces on the sheet.

    sheet.layout "auto": try both sheet orientations (unless fixed) and both piece
    rotations (unless rotate is off) and keep the arrangement with the most pieces.
    sheet.layout [cols, rows]: use that grid (rotating if needed to make it fit).
    """
    sheet = product.get("sheet") or {}
    pw, ph = (float(v) for v in product["size_in"])
    sw, sh = sheet_size(sheet)
    margin = max(0.0, float(sheet.get("margin_in", 0) or 0))
    gap = max(0.0, float(sheet.get("gap_in", 0) or 0))
    orient = sheet.get("orientation", "auto")
    portrait, landscape = (min(sw, sh), max(sw, sh)), (max(sw, sh), min(sw, sh))
    if orient == "portrait":
        sheets = [portrait]
    elif orient == "landscape":
        sheets = [landscape]
    else:
        sheets = [(sw, sh)] + ([(sh, sw)] if sw != sh else [])
    pieces = [(pw, ph, False)]
    if sheet.get("rotate", True) and pw != ph:
        pieces.append((ph, pw, True))

    manual = sheet.get("layout", "auto")
    manual = None if manual in (None, "auto", "") else [int(v) for v in manual]

    best = None
    for (W, H) in sheets:
        aw, ah = W - 2 * margin, H - 2 * margin
        for (w, h, rot) in pieces:
            if manual:
                cols, rows = manual
                need_w = cols * w + (cols - 1) * gap
                need_h = rows * h + (rows - 1) * gap
                if cols < 1 or rows < 1 or need_w > aw + 1e-6 or need_h > ah + 1e-6:
                    continue
            else:
                cols, rows = _fit(aw, w, gap), _fit(ah, h, gap)
            count = cols * rows
            # most pieces wins; then unrotated pieces; then the sheet as written
            score = (count, not rot, (W, H) == sheets[0])
            if best is None or score > best[0]:
                best = (score, W, H, w, h, rot, cols, rows)
            if manual:
                break  # first orientation that fits is what the operator asked for
        if manual and best:
            break

    if not best or best[0][0] == 0:
        W, H = sheets[0]
        return {"count": 0, "cols": 0, "rows": 0, "sheet_in": [W, H], "piece_in": [pw, ph], "rotated": False,
                "margin_in": margin, "gap_in": gap, "cells": [], "used_in": [0, 0]}
    _, W, H, w, h, rot, cols, rows = best
    total_w = cols * w + (cols - 1) * gap
    total_h = rows * h + (rows - 1) * gap
    ox = (W - total_w) / 2
    oy = (H - total_h) / 2
    cells = [[ox + c * (w + gap), oy + r * (h + gap)] for r in range(rows) for c in range(cols)]
    return {"count": cols * rows, "cols": cols, "rows": rows, "sheet_in": [W, H], "piece_in": [w, h],
            "rotated": rot, "margin_in": margin, "gap_in": gap, "cells": cells,
            "used_in": [total_w, total_h]}


def layout_problems(product: dict) -> list[str]:
    try:
        lay = compute_layout(product)
    except Exception as e:  # noqa: BLE001
        return [f"size or sheet settings are missing or wrong ({e})"]
    if lay["count"] == 0:
        pw, ph = product["size_in"]
        W, H = sheet_size(product.get("sheet") or {})
        m = product.get("sheet", {}).get("margin_in", 0)
        manual = product.get("sheet", {}).get("layout", "auto")
        if manual not in (None, "auto", ""):
            return [f"{manual[0]} × {manual[1]} pieces of {pw} × {ph} in do not fit on a {W} × {H} in sheet "
                    f"with {m} in margins. Use Auto layout or fewer pieces."]
        return [f"A {pw} × {ph} in piece does not fit on a {W} × {H} in sheet with {m} in margins."]
    return []


# ---------------------------------------------------------------------------
# where the pieces of a part-full sheet go
# ---------------------------------------------------------------------------
ALIGNS = ("top", "middle", "bottom")


def place_cells(lay: dict, n: int, align: str = "top") -> list[list[float]]:
    """Top-left corner (inches) of each of the first n pieces on a sheet.

    top    = fill the grid row by row from the top (as before)
    middle = the rows in use sit in the middle of the sheet, a short last row is centred
    bottom = the rows in use sit at the bottom of the sheet
    A full sheet looks the same with every choice."""
    cells = lay.get("cells") or []
    n = max(0, min(int(n), len(cells)))
    if align not in ("middle", "bottom") or n == 0 or n >= len(cells):
        return [list(c) for c in cells[:n]]
    cols, rows = int(lay["cols"]), int(lay["rows"])
    w, h = lay["piece_in"]
    gap = float(lay.get("gap_in", 0))
    used_rows = -(-n // cols)
    xs = sorted({c[0] for c in cells})
    ys = sorted({c[1] for c in cells})
    if align == "bottom":
        row_y = ys[rows - used_rows:]
    else:
        block = used_rows * h + (used_rows - 1) * gap
        top = (lay["sheet_in"][1] - block) / 2
        row_y = [top + r * (h + gap) for r in range(used_rows)]
    out = []
    for r in range(used_rows):
        in_row = min(cols, n - r * cols)
        if align == "middle" and in_row < cols:  # a short row sits in the middle too
            width = in_row * w + (in_row - 1) * gap
            left = (lay["sheet_in"][0] - width) / 2
            xr = [left + c * (w + gap) for c in range(in_row)]
        else:
            xr = xs[:in_row]
        out += [[xr[c], row_y[r]] for c in range(in_row)]
    return out


# ---------------------------------------------------------------------------
# mixed sheets: pieces of different sizes on one sheet
# ---------------------------------------------------------------------------
def mixed_sheet_in(spec: dict) -> tuple[float, float]:
    """Width/height of the mixed sheet, turned as its orientation says."""
    w, h = sheet_size(spec)
    if spec.get("orientation") == "landscape":
        return max(w, h), min(w, h)
    return min(w, h), max(w, h)


class _MaxRects:
    """Free-rectangle packer (best short side fit). Pieces placed earlier never move."""

    def __init__(self, w: float, h: float):
        self.free = [(0.0, 0.0, w, h)]

    def find(self, w: float, h: float):
        best = None
        for fx, fy, fw, fh in self.free:
            if w <= fw + 1e-6 and h <= fh + 1e-6:
                score = (min(fw - w, fh - h), max(fw - w, fh - h), fy, fx)
                if best is None or score < best[0]:
                    best = (score, fx, fy)
        return None if best is None else (best[1], best[2])

    def place(self, x: float, y: float, w: float, h: float) -> None:
        out = []
        for fx, fy, fw, fh in self.free:
            if x >= fx + fw - 1e-9 or x + w <= fx + 1e-9 or y >= fy + fh - 1e-9 or y + h <= fy + 1e-9:
                out.append((fx, fy, fw, fh))
                continue
            if x > fx + 1e-9:
                out.append((fx, fy, x - fx, fh))
            if x + w < fx + fw - 1e-9:
                out.append((x + w, fy, fx + fw - x - w, fh))
            if y > fy + 1e-9:
                out.append((fx, fy, fw, y - fy))
            if y + h < fy + fh - 1e-9:
                out.append((fx, y + h, fw, fy + fh - y - h))
        # drop rectangles that sit inside another one
        keep = []
        for i, a in enumerate(out):
            inside = False
            for j, b in enumerate(out):
                if i != j and a[0] >= b[0] - 1e-9 and a[1] >= b[1] - 1e-9 and a[0] + a[2] <= b[0] + b[2] + 1e-9 \
                        and a[1] + a[3] <= b[1] + b[3] + 1e-9 and (a != b or i > j):
                    inside = True
                    break
            if not inside:
                keep.append(a)
        self.free = keep


def pack_mixed(spec: dict, sizes: list[tuple[float, float]]) -> list[list[dict]]:
    """Put pieces of any sizes on as few sheets as needed, in the order given.

    Each piece goes on the first sheet with room for it, so a new photo never moves
    pieces that are already placed. Returns, per sheet, a list of
    {"i": index into sizes, "box": [x, y, w, h] (inches, on the sheet), "rotated": bool}."""
    W, H = mixed_sheet_in(spec)
    margin = max(0.0, float(spec.get("margin_in", 0) or 0))
    gap = max(0.0, float(spec.get("gap_in", 0) or 0))
    rotate = spec.get("rotate", True) is not False
    aw, ah = W - 2 * margin + gap, H - 2 * margin + gap  # every piece takes its gap on the right/bottom
    bins: list[_MaxRects] = []
    sheets: list[list[dict]] = []
    for i, (pw, ph) in enumerate(sizes):
        pw, ph = float(pw), float(ph)
        options = [(pw, ph, False)] + ([(ph, pw, True)] if rotate and abs(pw - ph) > 1e-6 else [])
        if not any(w + gap <= aw + 1e-6 and h + gap <= ah + 1e-6 for w, h, _ in options):
            continue  # bigger than the sheet: cannot be printed on it
        done = False
        for b, placed in zip(bins + [None], sheets + [None]):
            if b is None:
                b = _MaxRects(aw, ah)
                placed = []
                bins.append(b)
                sheets.append(placed)
            best = None
            for w, h, rot in options:
                spot = b.find(w + gap, h + gap)
                if spot and (best is None or (spot[1], spot[0], rot) < (best[1], best[0], best[4])):
                    best = (spot[0], spot[1], w, h, rot)
            if best:
                x, y, w, h, rot = best
                b.place(x, y, w + gap, h + gap)
                placed.append({"i": i, "box": [margin + x, margin + y, w, h], "rotated": rot})
                done = True
                break
        if not done:  # cannot happen (an empty sheet always fits it), but never loop forever
            break
    return sheets


def align_placed(spec: dict, placed: list[dict], align: str = "top") -> list[dict]:
    """Shift the pieces of one mixed sheet as a block: centred across, and top/middle/bottom."""
    if not placed:
        return placed
    W, H = mixed_sheet_in(spec)
    margin = max(0.0, float(spec.get("margin_in", 0) or 0))
    x0 = min(p["box"][0] for p in placed)
    y0 = min(p["box"][1] for p in placed)
    x1 = max(p["box"][0] + p["box"][2] for p in placed)
    y1 = max(p["box"][1] + p["box"][3] for p in placed)
    dx = (W - (x1 - x0)) / 2 - x0
    if align == "middle":
        dy = (H - (y1 - y0)) / 2 - y0
    elif align == "bottom":
        dy = (H - margin - y1)
    else:
        dy = 0.0
    return [{**p, "box": [p["box"][0] + dx, p["box"][1] + dy, p["box"][2], p["box"][3]]} for p in placed]
