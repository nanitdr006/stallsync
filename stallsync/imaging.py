"""Image pipeline: rotate -> crop -> colour -> frame -> text, and sheet layout."""
from __future__ import annotations

import datetime as _dt
import functools
import logging
import os
import threading
import time
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageEnhance, ImageFont, ImageOps

from .layout import compute_layout

log = logging.getLogger("stallsync.imaging")

try:  # HEIC from some Android phones
    from pillow_heif import register_heif_opener  # type: ignore

    register_heif_opener()
except Exception:  # noqa: BLE001
    pass

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    _CASCADE_PATH = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
    HAVE_CV2 = os.path.exists(_CASCADE_PATH)
except Exception:  # noqa: BLE001
    HAVE_CV2 = False

_local = threading.local()

PRESETS = {
    # brightness, contrast, saturation, sharpness, warmth
    "none": (1.0, 1.0, 1.0, 1.0, 0),
    "vivid": (1.02, 1.12, 1.3, 1.2, 0),
    "warm": (1.03, 1.03, 1.05, 1.05, 14),
    "cool": (1.02, 1.04, 1.0, 1.05, -12),
    "indoor": (1.12, 1.05, 1.08, 1.1, 6),
    "outdoor": (1.0, 1.08, 1.12, 1.15, 0),
    "soft": (1.05, 0.9, 0.95, 0.9, 4),
    "bw": (1.03, 1.15, 0.0, 1.1, 0),
    "sepia": (1.04, 1.05, 0.0, 1.05, 0),
}
ADJUST_KEYS = ("preset", "auto", "brightness", "contrast", "saturation", "sharpness", "warmth")


def clean_adjust(adj: dict | None) -> dict | None:
    """Keep only known keys with values in a safe range (None = use the event's default look)."""
    if adj is None:
        return None
    lim = {"brightness": (0.3, 2.0), "contrast": (0.3, 2.0), "saturation": (0.0, 2.5),
           "sharpness": (0.0, 3.0), "warmth": (-60, 60)}
    out = {"preset": adj.get("preset") if adj.get("preset") in PRESETS else "none", "auto": bool(adj.get("auto"))}
    for k, (lo, hi) in lim.items():
        try:
            v = float(adj.get(k, 0 if k == "warmth" else 1.0))
        except (TypeError, ValueError):
            v = 0 if k == "warmth" else 1.0
        out[k] = min(hi, max(lo, v))
    return out


def inches_to_px(inches: float, dpi: int) -> int:
    return int(round(float(inches) * dpi))


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------
def open_oriented(path: str | Path, need_px: int | None = None) -> Image.Image:
    """Open an image fast (JPEG draft decoding) and apply EXIF rotation."""
    im = Image.open(path)
    if need_px and im.format == "JPEG":
        # decode at 1/2, 1/4 or 1/8 scale when the print does not need full resolution
        im.draft("RGB", (need_px, need_px))
    im = ImageOps.exif_transpose(im)
    if im.mode != "RGB":
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
    return im


# ---------------------------------------------------------------------------
# cropping
# ---------------------------------------------------------------------------
def _face_center(im: Image.Image) -> tuple[float, float] | None:
    if not HAVE_CV2:
        return None
    cascade = getattr(_local, "cascade", None)
    if cascade is None:
        cascade = cv2.CascadeClassifier(_CASCADE_PATH)
        _local.cascade = cascade
    small = im.copy()
    small.thumbnail((640, 640))
    gray = np.asarray(small.convert("L"))
    faces = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(24, 24))
    if len(faces) == 0:
        return None
    x0 = min(f[0] for f in faces)
    y0 = min(f[1] for f in faces)
    x1 = max(f[0] + f[2] for f in faces)
    y1 = max(f[1] + f[3] for f in faces)
    sw, sh = small.size
    # put the faces slightly above centre (looks natural for portraits)
    return ((x0 + x1) / 2 / sw, ((y0 + y1) / 2) / sh + 0.08)


def crop_box(img_w: int, img_h: int, ratio: float, center: tuple[float, float] = (0.5, 0.5)) -> tuple[int, int, int, int]:
    """Largest box with width/height == ratio, centred near `center` (0..1), kept inside the image."""
    if img_w / img_h > ratio:
        ch = img_h
        cw = int(round(ch * ratio))
    else:
        cw = img_w
        ch = int(round(cw / ratio))
    cx = int(center[0] * img_w - cw / 2)
    cy = int(center[1] * img_h - ch / 2)
    cx = max(0, min(cx, img_w - cw))
    cy = max(0, min(cy, img_h - ch))
    return cx, cy, cx + cw, cy + ch


def fit_photo(im: Image.Image, size: tuple[int, int], mode: str, manual: list | None, bg: str) -> Image.Image:
    tw, th = size
    ratio = tw / th
    if manual:
        x, y, w, h = manual
        W, H = im.size
        box = (int(x * W), int(y * H), int((x + w) * W), int((y + h) * H))
        return im.crop(box).resize(size, Image.LANCZOS)
    if mode == "fit":
        canvas = Image.new("RGB", size, ImageColor.getrgb(bg or "#ffffff"))
        tmp = im.copy()
        tmp.thumbnail(size, Image.LANCZOS)
        canvas.paste(tmp, ((tw - tmp.width) // 2, (th - tmp.height) // 2))
        return canvas
    center = (0.5, 0.5)
    if mode == "face_center":
        center = _face_center(im) or (0.5, 0.45)
    box = crop_box(im.width, im.height, ratio, center)
    return im.crop(box).resize(size, Image.LANCZOS)


# ---------------------------------------------------------------------------
# colour
# ---------------------------------------------------------------------------
def adjust(im: Image.Image, adj: dict) -> Image.Image:
    preset = adj.get("preset", "none")
    b, c, s, sh, warm = PRESETS.get(preset, PRESETS["none"])
    if adj.get("auto"):
        im = ImageOps.autocontrast(im, cutoff=0.7, preserve_tone=True)
    warm += float(adj.get("warmth", 0) or 0)
    b *= float(adj.get("brightness", 1.0))
    c *= float(adj.get("contrast", 1.0))
    s *= float(adj.get("saturation", 1.0))
    sh *= float(adj.get("sharpness", 1.0))
    if abs(b - 1) > 1e-3:
        im = ImageEnhance.Brightness(im).enhance(b)
    if abs(c - 1) > 1e-3:
        im = ImageEnhance.Contrast(im).enhance(c)
    if abs(s - 1) > 1e-3:
        im = ImageEnhance.Color(im).enhance(s)
    if abs(sh - 1) > 1e-3:
        im = ImageEnhance.Sharpness(im).enhance(sh)
    if preset == "sepia":
        im = ImageOps.colorize(im.convert("L"), black=(38, 22, 12), white=(255, 240, 214), mid=(162, 124, 88))
    warm = int(round(warm))
    if warm:
        r, g, bl = im.split()
        r = r.point(lambda v: min(255, v + warm) if warm > 0 else max(0, v + warm // 2))
        bl = bl.point(lambda v: max(0, v - warm) if warm > 0 else min(255, v - warm))
        im = Image.merge("RGB", (r, g, bl))
    return im


# ---------------------------------------------------------------------------
# frame + text
# ---------------------------------------------------------------------------
@functools.lru_cache(maxsize=16)
def _load_template(path: str, mtime: float, size: tuple[int, int]) -> Image.Image:
    t = Image.open(path).convert("RGBA")
    if t.size != size:
        t = t.resize(size, Image.LANCZOS)
    return t


def load_template(path: Path, size: tuple[int, int]) -> Image.Image | None:
    if not path or not path.is_file():
        return None
    return _load_template(str(path), path.stat().st_mtime, size)


@functools.lru_cache(maxsize=16)
def get_font(px: int) -> ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    for c in candidates:
        if os.path.exists(c):
            return ImageFont.truetype(c, px)
    return ImageFont.load_default(px)


def render_text(text_cfg: dict, event: dict) -> str:
    date = event.get("date_text") or _dt.date.today().strftime("%d %b %Y")
    try:
        return str(text_cfg.get("content", "")).format(event=event.get("name", ""), date=date)
    except (KeyError, IndexError, ValueError):
        return str(text_cfg.get("content", ""))


def draw_text(canvas: Image.Image, text: str, area: list, size_pt: float, dpi: int, color: str) -> None:
    if not text:
        return
    W, H = canvas.size
    ax, ay, aw, ah = area
    box = (int(ax * W), int(ay * H), int((ax + aw) * W), int((ay + ah) * H))
    px = max(8, int(size_pt / 72 * dpi))
    d = ImageDraw.Draw(canvas)
    font = get_font(px)
    # shrink until it fits the area width
    while px > 8:
        l, t, r, b = d.textbbox((0, 0), text, font=font)
        if r - l <= box[2] - box[0] - 8:
            break
        px = int(px * 0.9)
        font = get_font(px)
    l, t, r, b = d.textbbox((0, 0), text, font=font)
    x = box[0] + (box[2] - box[0] - (r - l)) / 2 - l
    y = box[1] + (box[3] - box[1] - (b - t)) / 2 - t
    d.text((x, y), text, font=font, fill=ImageColor.getrgb(color or "#ffffff"))


# ---------------------------------------------------------------------------
# main entry
# ---------------------------------------------------------------------------
def process_photo(src: Path, product: dict, adj: dict, event: dict, base_dir: Path,
                  manual_crop: list | None = None, design: dict | None = None,
                  values: dict | None = None) -> Image.Image:
    """Return the finished print-ready image for one piece (magnet / photo)."""
    pw, ph = (inches_to_px(v, product["dpi"]) for v in product["size_in"])
    # fast reduced JPEG decoding only when the photo has far more pixels than the print needs;
    # a manual crop (zoom) decodes the full photo so no detail is lost
    im = open_oriented(src, need_px=None if manual_crop else 2 * max(pw, ph))

    if design:  # a design draws the frame, texts and decorations around the photo
        from . import designs

        if product.get("match_orientation") and pw != ph and (im.width > im.height) != (pw > ph):
            pw, ph = ph, pw
        x0, y0, x1, y1 = designs.photo_box_px(design, (pw, ph))
        photo = fit_photo(im, (x1 - x0, y1 - y0), product.get("crop", "center"), manual_crop, product.get("fit_background"))
        photo = adjust(photo, adj)
        vals = {"event": event.get("name", ""), "date": event.get("date_text") or ""}
        vals.update(values or {})
        return designs.render(design, photo, (pw, ph), vals)

    # orientation: only swap when it is safe for the frame design
    landscape_photo = im.width > im.height
    landscape_product = pw > ph
    template_rel = product.get("template") or ""
    if product.get("match_orientation") and pw != ph and landscape_photo != landscape_product:
        if not template_rel or product.get("template_landscape"):
            pw, ph = ph, pw
            if template_rel:
                template_rel = product["template_landscape"]

    canvas = Image.new("RGB", (pw, ph), ImageColor.getrgb(product.get("fit_background") or "#ffffff"))
    area = product.get("photo_area") or [0, 0, 1, 1]
    ax, ay, aw, ah = area
    box = [int(round(ax * pw)), int(round(ay * ph)), int(round((ax + aw) * pw)), int(round((ay + ah) * ph))]
    b = inches_to_px(product.get("border_in", 0) or 0, int(product["dpi"]))
    if b and box[2] - box[0] > 2 * b and box[3] - box[1] > 2 * b:  # white border around the photo
        box = [box[0] + b, box[1] + b, box[2] - b, box[3] - b]
    size = (max(1, box[2] - box[0]), max(1, box[3] - box[1]))

    photo = fit_photo(im, size, product.get("crop", "center"), manual_crop, product.get("fit_background"))
    photo = adjust(photo, adj)
    canvas.paste(photo, box[:2])

    if template_rel:
        t = load_template(Path(base_dir) / template_rel if not os.path.isabs(template_rel) else Path(template_rel), (pw, ph))
        if t is not None:
            canvas.paste(t, (0, 0), t)
        else:
            log.warning("template not found: %s", template_rel)

    text_cfg = product.get("text") or {}
    if text_cfg.get("enabled"):
        draw_text(canvas, render_text(text_cfg, event), text_cfg.get("area", [0, 0.9, 1, 0.1]),
                  float(text_cfg.get("size_pt", 10)), int(product["dpi"]), text_cfg.get("color", "#ffffff"))
    return canvas


PRINT_JPEG_QUALITY = 100  # pieces and sheets keep every detail of the photo (no visible JPEG loss)


def save_outputs(img: Image.Image, processed: Path, thumb: Path, dpi: int) -> None:
    processed.parent.mkdir(parents=True, exist_ok=True)
    thumb.parent.mkdir(parents=True, exist_ok=True)
    tag = f"{os.getpid()}-{threading.get_ident()}"  # each run its own temporary file
    tmp = processed.with_name(f"{processed.stem}.{tag}.tmp.jpg")
    img.save(tmp, "JPEG", quality=PRINT_JPEG_QUALITY, dpi=(dpi, dpi), subsampling=0)
    replace_file(tmp, processed)
    t = img.copy()
    t.thumbnail((480, 480))
    ttmp = thumb.with_name(f"{thumb.stem}.{tag}.tmp.jpg")
    t.save(ttmp, "JPEG", quality=82)
    replace_file(ttmp, thumb)


def replace_file(src: Path, dest: Path, tries: int = 25) -> None:
    """os.replace that waits while Windows still has dest open (being shown or printed)."""
    for i in range(tries):
        try:
            os.replace(src, dest)
            return
        except PermissionError:
            if i == tries - 1:
                try:
                    src.unlink()
                except OSError:
                    pass
                raise
            time.sleep(0.04 * (i + 1))


def make_preview(src: Path, dest: Path, max_side: int = 1400) -> None:
    """Rotated, smaller copy of the original for the crop editor."""
    im = open_oriented(src, need_px=max_side)
    im.thumbnail((max_side, max_side), Image.LANCZOS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, "JPEG", quality=85)


# ---------------------------------------------------------------------------
# sheet layout
# ---------------------------------------------------------------------------
def sheet_slots(product: dict) -> int:
    return compute_layout(product)["count"]


def _gap_logo_boxes(cells, cw, ch, sw, sh, margins: bool, edge: int):
    """Rectangles of white space between neighbouring pieces (and the outer margin if asked)."""
    xs = sorted({x for x, _ in cells})
    ys = sorted({y for _, y in cells})
    have = set(cells)
    boxes = []
    for (x, y) in cells:
        nx = next((v for v in xs if v > x), None)  # neighbour to the right
        if nx is not None and (nx, y) in have and nx - (x + cw) > 2:
            boxes.append((x + cw, y, nx, y + ch))
        ny = next((v for v in ys if v > y), None)  # neighbour below
        if ny is not None and (x, ny) in have and ny - (y + ch) > 2:
            boxes.append((x, y + ch, x + cw, ny))
    if margins and cells:
        left, top = min(xs), min(ys)
        right, bottom = max(xs) + cw, max(ys) + ch
        for x in xs:
            if top - edge > 4:
                boxes.append((x, edge, x + cw, top))
            if sh - edge - bottom > 4:
                boxes.append((x, bottom, x + cw, sh - edge))
        for y in ys:
            if left - edge > 4:
                boxes.append((edge, y, left, y + ch))
            if sw - edge - right > 4:
                boxes.append((right, y, sw - edge, y + ch))
    return boxes


def draw_gap_logos(sheet: Image.Image, cells, cw, ch, logo: Image.Image, share: float = 0.8,
                   margins: bool = False, edge: int = 0) -> int:
    """Put the logo in every white gap between two pieces. Returns how many were drawn."""
    logo = logo.convert("RGBA")
    bbox = logo.getchannel("A").getbbox()
    if bbox:
        logo = logo.crop(bbox)
    share = max(0.2, min(1.0, float(share or 0.8)))
    n = 0
    for x0, y0, x1, y1 in _gap_logo_boxes(cells, cw, ch, *sheet.size, margins, edge):
        bw, bh = x1 - x0, y1 - y0
        best = None
        for rot in (False, True):  # turn the logo if it fits bigger in a tall, narrow gap
            lw, lh = (logo.height, logo.width) if rot else logo.size
            s = min(bw * share / lw, bh * share / lh, min(bw, bh) * 3 / max(lw, lh))
            if best is None or s > best[0]:
                best = (s, rot)
        s, rot = best
        im = logo.rotate(90, expand=True) if rot else logo
        w, h = int(im.width * s), int(im.height * s)
        if w < 6 or h < 6:
            continue
        im = im.resize((w, h), Image.LANCZOS)
        sheet.paste(im, (x0 + (bw - w) // 2, y0 + (bh - h) // 2), im)
        n += 1
    return n


def compose_sheet(pieces: list[Path | None], product: dict, label: str = "", gap_logo: dict | None = None) -> Image.Image:
    """Arrange finished pieces on one sheet (white background). `None` leaves a slot empty.
    gap_logo: {"image": PIL image, "size": 0.8, "margins": bool} puts a logo between pieces."""
    dpi = int(product["dpi"])
    lay = compute_layout(product)
    px = lambda v: inches_to_px(v, dpi)  # noqa: E731
    sw, sh = px(lay["sheet_in"][0]), px(lay["sheet_in"][1])
    cw, ch = px(lay["piece_in"][0]), px(lay["piece_in"][1])
    sheet = Image.new("RGB", (sw, sh), (255, 255, 255))
    cells = [(px(x), px(y)) for x, y in lay["cells"]]
    for (x, y), piece in zip(cells, pieces):
        if piece is None:
            continue
        im = Image.open(piece)
        im.load()
        if (im.width > im.height) != (cw > ch) and cw != ch:
            im = im.rotate(90, expand=True)
        if im.size != (cw, ch):
            im = ImageOps.fit(im, (cw, ch), Image.LANCZOS)
        sheet.paste(im.convert("RGB"), (x, y))
    if not cells:
        return sheet
    if gap_logo and gap_logo.get("image") is not None:
        filled = [c for c, p in zip(cells, pieces) if p is not None]
        draw_gap_logos(sheet, filled if len(filled) > 1 else cells, cw, ch, gap_logo["image"],
                       gap_logo.get("size", 0.8), bool(gap_logo.get("margins")), px(0.12))
    d = ImageDraw.Draw(sheet)
    left = min(x for x, _ in cells)
    top = min(y for _, y in cells)
    right = max(x for x, _ in cells) + cw
    bottom = max(y for _, y in cells) + ch
    if product["sheet"].get("cut_marks"):
        grey = (150, 150, 150)
        tick = max(12, dpi // 10)
        xs = sorted({x for x, _ in cells} | {x + cw for x, _ in cells})
        ys = sorted({y for _, y in cells} | {y + ch for _, y in cells})
        # marks sit in the margin around the block of pieces (or on the edge when there is none)
        t_top, t_bot = (max(2, top - tick), top - 2) if top >= 6 else (0, tick)
        b_top, b_bot = (bottom + 2, min(sh - 2, bottom + tick)) if sh - bottom >= 6 else (sh - tick, sh)
        l_l, l_r = (max(2, left - tick), left - 2) if left >= 6 else (0, tick)
        r_l, r_r = (right + 2, min(sw - 2, right + tick)) if sw - right >= 6 else (sw - tick, sw)
        for x in xs:
            d.line([(x, t_top), (x, t_bot)], fill=grey, width=2)
            d.line([(x, b_top), (x, b_bot)], fill=grey, width=2)
        for y in ys:
            d.line([(l_l, y), (l_r, y)], fill=grey, width=2)
            d.line([(r_l, y), (r_r, y)], fill=grey, width=2)
    if label and product["sheet"].get("label") and sh - bottom >= px(0.12):
        size = max(10, int(dpi * 0.075))
        font = get_font(size)
        y = bottom + (sh - bottom - size) // 2 + (px(0.04) if product["sheet"].get("cut_marks") else 0)
        y = min(y, sh - size - 4)
        d.text((left + px(0.25) if product["sheet"].get("cut_marks") else left, y), label,
               font=font, fill=(140, 140, 140))
    return sheet


def calibration_sheet(product: dict) -> Image.Image:
    """Test sheet: an outline where each piece goes, plus 100 mm rulers to check the print size."""
    dpi = int(product["dpi"])
    lay = compute_layout(product)
    px = lambda v: inches_to_px(v, dpi)  # noqa: E731
    sw, sh = px(lay["sheet_in"][0]), px(lay["sheet_in"][1])
    cw, ch = px(lay["piece_in"][0]), px(lay["piece_in"][1])
    sheet = Image.new("RGB", (sw, sh), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    font = get_font(max(12, dpi // 9))
    for i, (x, y) in enumerate(lay["cells"]):
        x, y = px(x), px(y)
        d.rectangle([x, y, x + cw - 1, y + ch - 1], outline=(120, 120, 120), width=max(2, dpi // 150))
        cx, cy, t = x + cw // 2, y + ch // 2, max(8, dpi // 12)
        d.line([(cx - t, cy), (cx + t, cy)], fill=(160, 160, 160), width=2)
        d.line([(cx, cy - t), (cx, cy + t)], fill=(160, 160, 160), width=2)
        d.text((x + dpi // 20, y + dpi // 25), str(i + 1), font=font, fill=(150, 150, 150))
    mm = 100 if min(sw, sh) > px(110 / 25.4) else 50
    length = px(mm / 25.4)
    red = (230, 60, 50)
    x0, y0 = (sw - length) // 2, sh // 2
    d.line([(x0, y0), (x0 + length, y0)], fill=red, width=max(3, dpi // 100))
    for k in range(0, mm + 1, 10):
        xx = x0 + px(k / 25.4)
        d.line([(xx, y0 - dpi // 12), (xx, y0 + dpi // 12)], fill=red, width=2)
    d.text((x0, y0 + dpi // 10), f"{mm} mm: measure this line", font=font, fill=red)
    vx, vy = sw // 2, (sh - length) // 2
    d.line([(vx, vy), (vx, vy + length)], fill=red, width=max(3, dpi // 100))
    for k in range(0, mm + 1, 10):
        yy = vy + px(k / 25.4)
        d.line([(vx - dpi // 12, yy), (vx + dpi // 12, yy)], fill=red, width=2)
    w_in, h_in = lay["piece_in"]
    d.text((dpi // 10, dpi // 10), f"Dear Moments test sheet  ·  {product.get('label', '')}  ·  "
           f"{lay['count']} pieces of {w_in:g} x {h_in:g} in", font=font, fill=(90, 90, 90))
    return sheet


# ---------------------------------------------------------------------------
# sample frame so the app looks good on first start
# ---------------------------------------------------------------------------
def make_sample_frame(dest: Path, product: dict, title: str = "") -> None:
    pw, ph = (inches_to_px(v, product["dpi"]) for v in product["size_in"])
    frame = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    d = ImageDraw.Draw(frame)
    ax, ay, aw, ah = product.get("photo_area") or [0, 0, 1, 1]
    hole = (int(ax * pw), int(ay * ph), int((ax + aw) * pw), int((ay + ah) * ph))
    navy = (24, 33, 72, 255)
    gold = (212, 175, 55, 255)
    d.rectangle([0, 0, pw, ph], fill=navy)
    d.rectangle(hole, fill=(0, 0, 0, 0))
    w = max(3, pw // 120)
    d.rectangle([hole[0] - w, hole[1] - w, hole[2] + w - 1, hole[3] + w - 1], outline=gold, width=w)
    d.rectangle([w, w, pw - w - 1, ph - w - 1], outline=gold, width=max(2, w // 2))
    dest.parent.mkdir(parents=True, exist_ok=True)
    frame.save(dest, "PNG")
