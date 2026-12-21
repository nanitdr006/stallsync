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
