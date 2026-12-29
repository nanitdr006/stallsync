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

from .layout import compute_layout, place_cells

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
    "tint": (1.03, 1.06, 0.0, 1.05, 0),  # one colour of your choice (the "tint" key)
}
ADJUST_KEYS = ("preset", "auto", "brightness", "contrast", "saturation", "sharpness", "warmth", "blur", "skin", "tint")
DEFAULT_TINT = "#c9a45c"


def clean_adjust(adj: dict | None) -> dict | None:
    """Keep only known keys with values in a safe range (None = use the event's default look)."""
    if adj is None:
        return None
    lim = {"brightness": (0.3, 2.0), "contrast": (0.3, 2.0), "saturation": (0.0, 2.5),
           "sharpness": (0.0, 3.0), "warmth": (-60, 60)}
    out = {"preset": adj.get("preset") if adj.get("preset") in PRESETS else "none", "auto": _num(adj.get("auto"), 0, 1)}
    for k, (lo, hi) in lim.items():
        try:
            v = float(adj.get(k, 0 if k == "warmth" else 1.0))
        except (TypeError, ValueError):
            v = 0 if k == "warmth" else 1.0
        out[k] = min(hi, max(lo, v))
    out["blur"] = round(_num(adj.get("blur"), 0, 100))  # background blur (people stay sharp)
    out["skin"] = round(_num(adj.get("skin"), 0, 100))  # skin brighten
    tint = str(adj.get("tint") or "")
    out["tint"] = tint.lower() if len(tint) == 7 and tint[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in tint[1:]) else DEFAULT_TINT
    return out


def _num(v, lo: float, hi: float) -> float:
    """Auto fix was on/off before 3.10: True is full strength."""
    if v is True:
        return hi
    try:
        return min(hi, max(lo, float(v or 0)))
    except (TypeError, ValueError):
        return lo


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


def find_faces(src) -> list:
    """Faces in the photo, biggest first, as [x, y, w, h] parts of the (turned upright) photo."""
    if not HAVE_CV2:
        return []
    im = open_oriented(src, need_px=1600)
    small = im.copy()
    small.thumbnail((1280, 1280))
    cascade = cv2.CascadeClassifier(_CASCADE_PATH)
    gray = cv2.equalizeHist(np.asarray(small.convert("L")))
    found = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(28, 28))
    sw, sh = small.size
    faces = sorted(([float(x) / sw, float(y) / sh, float(w) / sw, float(h) / sh] for x, y, w, h in found), key=lambda f: -f[2] * f[3])
    return [[round(v, 4) for v in f] for f in faces[:12]]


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


def clean_rotate(deg) -> float:
    """A turn in degrees (clockwise), in -180..180."""
    try:
        d = float(deg or 0)
    except (TypeError, ValueError):
        return 0.0
    if d != d:  # NaN
        return 0.0
    d = ((d + 180) % 360) - 180
    return round(d, 2)


def rotate_image(im: Image.Image, deg: float) -> Image.Image:
    """The photo turned clockwise; the corners a slight turn uncovers are white."""
    d = clean_rotate(deg)
    if abs(d) < 0.01:
        return im
    quarter = round(d / 90)
    if abs(d - quarter * 90) < 0.01:  # exact quarter turns: lossless and fast
        return {1: im.transpose(Image.ROTATE_270), -1: im.transpose(Image.ROTATE_90),
                2: im.transpose(Image.ROTATE_180), -2: im.transpose(Image.ROTATE_180)}.get(quarter, im)
    return im.rotate(-d, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))


def turned_safe_box(W: int, H: int, iw: int, ih: int, deg: float, ratio: float) -> tuple[int, int, int, int]:
    """Biggest centred box of this shape inside a photo (iw x ih) turned by deg, in the turned
    picture (W x H): no white corners."""
    import math

    a = math.radians(abs(clean_rotate(deg)) % 180)
    c, s = abs(math.cos(a)), abs(math.sin(a))
    # a w x h box turned back must fit in the photo: w*c + h*s <= iw and w*s + h*c <= ih, h = w / ratio
    w = min(iw / max(1e-6, c + s / ratio), ih / max(1e-6, s + c / ratio))
    h = w / ratio
    x, y = (W - w) / 2, (H - h) / 2
    return int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h))


def fit_photo(im: Image.Image, size: tuple[int, int], mode: str, manual: list | None, bg: str,
              turned: tuple[int, int, float] | None = None) -> Image.Image:
    """turned: (width, height, degrees) of the photo before a slight turn, so an automatic crop
    stays inside the photo."""
    tw, th = size
    ratio = tw / th
    if not manual and turned and mode != "fit":
        box = turned_safe_box(im.width, im.height, turned[0], turned[1], turned[2], ratio)
        return im.crop(box).resize(size, Image.LANCZOS)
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
def auto_fix(im: Image.Image) -> Image.Image:
    """Full-strength auto fix: neutral colours (gray world, half way), full tonal range, a touch more colour."""
    im = im.convert("RGB")
    try:
        from PIL import ImageStat

        means = ImageStat.Stat(im).mean
        gray = sum(means) / 3
        gains = [1 + 0.5 * (gray / max(1.0, m) - 1) for m in means]
        if max(abs(g - 1) for g in gains) > 0.01:
            im = Image.merge("RGB", [ch.point(lambda v, g=g: min(255, int(v * g))) for ch, g in zip(im.split(), gains)])
    except Exception:  # noqa: BLE001
        pass
    im = ImageOps.autocontrast(im, cutoff=0.7, preserve_tone=True)
    return ImageEnhance.Color(im).enhance(1.1)


def adjust(im: Image.Image, adj: dict, key=None) -> Image.Image:
    """key: names the photo and its crop, so the people mask for background blur is found again."""
    preset = adj.get("preset", "none")
    b, c, s, sh, warm = PRESETS.get(preset, PRESETS["none"])
    if adj.get("blur") or adj.get("skin"):
        from . import portrait

        if adj.get("blur"):
            im = portrait.blur_background(im, adj["blur"], key)
        if adj.get("skin"):
            im = portrait.brighten_skin(im, adj["skin"])
    auto = _num(adj.get("auto"), 0, 1)
    if auto > 0.005:
        fixed = auto_fix(im)
        im = fixed if auto > 0.995 else Image.blend(im.convert("RGB"), fixed, auto)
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
    elif preset == "tint":
        r0, g0, b0 = ImageColor.getrgb(adj.get("tint") or DEFAULT_TINT)
        im = ImageOps.colorize(im.convert("L"), black=(int(r0 * .12), int(g0 * .12), int(b0 * .12)), white=(255, 252, 247), mid=(r0, g0, b0))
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


def render_text(text_cfg: dict, event: dict, values: dict | None = None) -> str:
    date = event.get("date_text") or _dt.date.today().strftime("%d %b %Y")
    name = str((values or {}).get("name") or "")
    try:
        return str(text_cfg.get("content", "")).format(event=event.get("name", ""), date=date, name=name)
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
def fingerprint_of(im: Image.Image) -> str:
    from . import portrait

    return portrait.fingerprint(im)


def _mask_key(src, rotate, manual_crop, product: dict, photo: Image.Image) -> tuple:
    """The same photo, turn and crop at any print size: the people mask is worked out only once."""
    try:
        mt = os.path.getmtime(src)
    except OSError:
        mt = 0
    crop = tuple(round(float(v), 4) for v in manual_crop) if manual_crop else product.get("crop", "center")
    return (str(src), mt, rotate, crop, round(photo.width / max(1, photo.height), 3))


def process_photo(src: Path, product: dict, adj: dict, event: dict, base_dir: Path,
                  manual_crop: list | None = None, design: dict | None = None,
                  values: dict | None = None, rotate: float = 0) -> Image.Image:
    """Return the finished print-ready image for one piece (magnet / photo).
    rotate: the photo is turned first (clockwise degrees); manual_crop is a part of the turned photo."""
    pw, ph = (inches_to_px(v, product["dpi"]) for v in product["size_in"])
    # fast reduced JPEG decoding only when the photo has far more pixels than the print needs;
    # a zoomed-in crop asks for as many more pixels as it zooms, so no detail is lost
    need = 2 * max(pw, ph)
    if manual_crop:
        need = int(need / max(0.02, min(float(manual_crop[2]), float(manual_crop[3]))))
    im = open_oriented(src, need_px=need)
    rotate = clean_rotate(rotate)
    turned = None
    if rotate:
        before = im.size
        im = rotate_image(im, rotate)
        if abs(rotate / 90 - round(rotate / 90)) > 1e-3:
            turned = (before[0], before[1], rotate)

    if design:  # a design draws the frame, texts and decorations around the photo
        from . import designs

        if product.get("match_orientation") and pw != ph and (im.width > im.height) != (pw > ph):
            pw, ph = ph, pw
        x0, y0, x1, y1 = designs.photo_box_px(design, (pw, ph))
        photo = fit_photo(im, (x1 - x0, y1 - y0), product.get("crop", "center"), manual_crop, product.get("fit_background"), turned)
        photo = adjust(photo, adj, _mask_key(src, rotate, manual_crop, product, photo))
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
    box = photo_window(product, pw, ph)
    size = (max(1, box[2] - box[0]), max(1, box[3] - box[1]))

    photo = fit_photo(im, size, product.get("crop", "center"), manual_crop, product.get("fit_background"), turned)
    photo = adjust(photo, adj, _mask_key(src, rotate, manual_crop, product, photo))
    canvas.paste(photo, box[:2])

    if template_rel:
        t = load_template(Path(base_dir) / template_rel if not os.path.isabs(template_rel) else Path(template_rel), (pw, ph))
        if t is not None:
            canvas.paste(t, (0, 0), t)
        else:
            log.warning("template not found: %s", template_rel)

    text_cfg = product.get("text") or {}
    if text_cfg.get("enabled"):
        area = text_cfg.get("area", [0, 0.9, 1, 0.1])
        bottom = frame_sides(product)[2]
        if text_cfg.get("in_frame", True) and bottom > 0:  # words go in the white space under the photo
            fb = inches_to_px(bottom, int(product["dpi"]))
            area = [0.04, (ph - fb) / ph, 0.92, fb / ph]
        draw_text(canvas, render_text(text_cfg, event, values), area,
                  float(text_cfg.get("size_pt", 10)), int(product["dpi"]), text_cfg.get("color", "#ffffff"))
    return canvas


def frame_sides(product: dict) -> list[float]:
    """White space (inches) above, right of, below and left of the photo: [top, right, bottom, left]."""
    try:
        t, r, b, l = (max(0.0, float(v or 0)) for v in (product.get("frame_in") or [0, 0, 0, 0]))
    except (TypeError, ValueError):
        return [0.0, 0.0, 0.0, 0.0]
    return [t, r, b, l]


def photo_window(product: dict, pw: int, ph: int) -> list[int]:
    """Where the photo goes on a piece of pw x ph pixels: [x0, y0, x1, y1].

    photo_area (fractions), then the even white border, then the white space per side
    (polaroid style: more space below the photo than above)."""
    dpi = int(product["dpi"])
    ax, ay, aw, ah = product.get("photo_area") or [0, 0, 1, 1]
    box = [int(round(ax * pw)), int(round(ay * ph)), int(round((ax + aw) * pw)), int(round((ay + ah) * ph))]
    b = inches_to_px(product.get("border_in", 0) or 0, dpi)
    if b and box[2] - box[0] > 2 * b and box[3] - box[1] > 2 * b:  # white border around the photo
        box = [box[0] + b, box[1] + b, box[2] - b, box[3] - b]
    t, r, bt, l = (inches_to_px(v, dpi) for v in frame_sides(product))
    if (t or r or bt or l) and box[2] - box[0] > l + r + 4 and box[3] - box[1] > t + bt + 4:
        box = [box[0] + l, box[1] + t, box[2] - r, box[3] - bt]
    return box


def photo_aspect(product: dict, landscape: bool = False) -> float:
    """Width/height of the photo window of a product without a design."""
    pw, ph = (float(v) for v in product["size_in"])
    if landscape and product.get("match_orientation") and pw < ph:
        pw, ph = ph, pw
    x0, y0, x1, y1 = photo_window({**product, "dpi": 600}, int(round(pw * 600)), int(round(ph * 600)))
    return (x1 - x0) / max(1, (y1 - y0))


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


CUT_STYLES = ("edge", "corners", "outline", "dashed")


def cut_style(sheet_cfg: dict) -> str:
    """How cutting lines are drawn ('' = none)."""
    if not sheet_cfg.get("cut_marks"):
        return ""
    st = sheet_cfg.get("cut_style") or "edge"
    return st if st in CUT_STYLES else "edge"


def _dashed(d: ImageDraw.ImageDraw, a, b, fill, width: int, dash: int) -> None:
    (x0, y0), (x1, y1) = a, b
    length = max(abs(x1 - x0), abs(y1 - y0))
    if length <= 0:
        return
    n = 0
    while n < length:
        e = min(length, n + dash)
        f0, f1 = n / length, e / length
        d.line([(x0 + (x1 - x0) * f0, y0 + (y1 - y0) * f0), (x0 + (x1 - x0) * f1, y0 + (y1 - y0) * f1)], fill=fill, width=width)
        n += dash * 2


def draw_cut_lines(sheet: Image.Image, boxes: list[tuple[int, int, int, int]], style: str, dpi: int) -> None:
    """Cutting guides. edge = short marks in the sheet margin (one per row/column),
    corners = marks at the corners of every piece, outline / dashed = a thin line round every piece.
    Lines sit just outside each piece, so cutting on them leaves the piece clean."""
    if not style or not boxes:
        return
    d = ImageDraw.Draw(sheet)
    sw, sh = sheet.size
    grey = (150, 150, 150)
    thin = max(1, round(dpi / 300))  # about 0.1 mm
    if style == "edge":
        tick = max(12, dpi // 10)
        left = min(b[0] for b in boxes)
        top = min(b[1] for b in boxes)
        right = max(b[2] for b in boxes)
        bottom = max(b[3] for b in boxes)
        xs = sorted({b[0] for b in boxes} | {b[2] for b in boxes})
        ys = sorted({b[1] for b in boxes} | {b[3] for b in boxes})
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
        return
    if style == "corners":
        arm = max(8, int(dpi * 0.1))  # 2.5 mm
        off = max(1, int(dpi * 0.012))
        for x0, y0, x1, y1 in boxes:
            for cx, cy, sx, sy in ((x0, y0, -1, -1), (x1, y0, 1, -1), (x0, y1, -1, 1), (x1, y1, 1, 1)):
                # one arm along each edge, starting just outside the corner
                d.line([(cx + sx * off, cy), (cx + sx * (off + arm), cy)], fill=grey, width=thin + 1)
                d.line([(cx, cy + sy * off), (cx, cy + sy * (off + arm))], fill=grey, width=thin + 1)
        return
    dash = max(6, int(dpi * 0.04))
    for x0, y0, x1, y1 in boxes:
        a, b = x0 - thin, y0 - thin
        c, e = x1 + thin - 1, y1 + thin - 1
        if style == "dashed":
            for p, q in (((a, b), (c, b)), ((c, b), (c, e)), ((c, e), (a, e)), ((a, e), (a, b))):
                _dashed(d, p, q, grey, thin, dash)
        else:
            d.rectangle([a, b, c, e], outline=(170, 170, 170), width=thin)


def marks_off(spec: dict | None) -> bool:
    """A piece whose border line is on gets no other cutting marks, unless "keep_marks" is ticked."""
    return border_active(spec) and not (spec or {}).get("keep_marks")


def border_active(spec: dict | None) -> bool:
    return bool(spec and spec.get("enabled") and any((spec.get("sides") or [True] * 4)[:4]))


def draw_border_lines(sheet: Image.Image, boxes: list, specs: list, dpi: int, turned: list | None = None) -> None:
    """A line round each piece to cut on. specs[i] is the piece's "cut_border" setting; its sides and
    distances are for the piece as it looks (top, right, bottom, left), so a piece turned on the
    sheet (turned[i]) gets them turned too."""
    d = ImageDraw.Draw(sheet)
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        spec = specs[i] if i < len(specs) else None
        if not border_active(spec):
            continue
        sides = [bool(v) for v in (list(spec.get("sides") or [True] * 4) + [True] * 4)[:4]]
        offs = [float(v or 0) for v in (list(spec.get("offset_in") or [0] * 4) + [0] * 4)[:4]]
        if turned and i < len(turned) and turned[i]:  # turned 90° left on the sheet: the piece's right is on top
            sides = [sides[1], sides[2], sides[3], sides[0]]
            offs = [offs[1], offs[2], offs[3], offs[0]]
        try:
            color = ImageColor.getrgb(spec.get("color") or "#7a7a7a")
        except ValueError:
            color = (122, 122, 122)
        w = max(1, round(float(spec.get("width_mm", 0.25)) / 25.4 * dpi))
        style = spec.get("style", "solid")
        t, r, b, l = (round(v * dpi) for v in offs)
        # the line's inside edge is at the distance from the piece
        top_y, bot_y = y0 - t - w, y1 + b
        left_x, right_x = x0 - l - w, x1 + r
        ends_x = (left_x, right_x + w)
        ends_y = (top_y, bot_y + w)
        lines = []
        if sides[0]:
            lines.append(((ends_x[0], top_y + w // 2), (ends_x[1], top_y + w // 2)))
        if sides[2]:
            lines.append(((ends_x[0], bot_y + w // 2), (ends_x[1], bot_y + w // 2)))
        if sides[3]:
            lines.append(((left_x + w // 2, ends_y[0]), (left_x + w // 2, ends_y[1])))
        if sides[1]:
            lines.append(((right_x + w // 2, ends_y[0]), (right_x + w // 2, ends_y[1])))
        for p, q in lines:
            if style == "solid":
                d.line([p, q], fill=color, width=w)
            else:
                dash = max(2 * w, int(dpi * 0.06)) if style == "dashed" else max(w, 2)
                _dashed(d, p, q, color, w, dash)


def _paste_piece(sheet: Image.Image, piece: Path, box: tuple[int, int, int, int]) -> None:
    x, y, x1, y1 = box
    cw, ch = x1 - x, y1 - y
    im = Image.open(piece)
    im.load()
    if (im.width > im.height) != (cw > ch) and cw != ch and im.width != im.height:
        im = im.rotate(90, expand=True)
    if im.size != (cw, ch):
        im = ImageOps.fit(im, (cw, ch), Image.LANCZOS)
    sheet.paste(im.convert("RGB"), (x, y))


def _sheet_label(sheet: Image.Image, label: str, boxes, dpi: int, cut: str) -> None:
    sw, sh = sheet.size
    px = lambda v: inches_to_px(v, dpi)  # noqa: E731
    bottom = max(b[3] for b in boxes)
    left = min(b[0] for b in boxes)
    if sh - bottom < px(0.12):
        return
    d = ImageDraw.Draw(sheet)
    size = max(10, int(dpi * 0.075))
    font = get_font(size)
    y = bottom + (sh - bottom - size) // 2 + (px(0.04) if cut else 0)
    y = min(y, sh - size - 4)
    d.text((left + px(0.25) if cut else left, y), label, font=font, fill=(140, 140, 140))


def piece_boxes(product: dict, n: int) -> tuple[dict, list[list[float]]]:
    """Layout of the product and the box [x, y, w, h] (inches) of each of the first n pieces."""
    lay = compute_layout(product)
    w, h = lay["piece_in"]
    cells = place_cells(lay, n, (product.get("sheet") or {}).get("align", "top"))
    return lay, [[x, y, w, h] for x, y in cells]


def compose_sheet(pieces: list[Path | None], product: dict, label: str = "", gap_logo: dict | None = None,
                  boxes_in: list | None = None) -> Image.Image:
    """Arrange finished pieces on one sheet (white background). `None` leaves a slot empty.
    gap_logo: {"image": PIL image, "size": 0.8, "margins": bool} puts a logo between pieces.
    boxes_in: where each piece goes ([x, y, w, h] inches) when they were placed by hand."""
    dpi = int(product["dpi"])
    lay, auto_boxes = piece_boxes(product, len(pieces))
    if boxes_in and len(boxes_in) >= len(pieces):
        boxes_in = [list(b) for b in boxes_in[:len(pieces)]]
    else:
        boxes_in = auto_boxes
    px = lambda v: inches_to_px(v, dpi)  # noqa: E731
    sw, sh = px(lay["sheet_in"][0]), px(lay["sheet_in"][1])
    cw, ch = px(lay["piece_in"][0]), px(lay["piece_in"][1])
    sheet = Image.new("RGB", (sw, sh), (255, 255, 255))
    cells = [(px(x), px(y)) for x, y, _, _ in boxes_in]
    for (x, y), piece in zip(cells, pieces):
        if piece is not None:
            _paste_piece(sheet, piece, (x, y, x + cw, y + ch))
    if not cells:
        return sheet
    if gap_logo and gap_logo.get("image") is not None:
        filled = [c for c, p in zip(cells, pieces) if p is not None]
        draw_gap_logos(sheet, filled if len(filled) > 1 else cells, cw, ch, gap_logo["image"],
                       gap_logo.get("size", 0.8), bool(gap_logo.get("margins")), px(0.12))
    boxes = [(x, y, x + cw, y + ch) for x, y in cells]
    cut = "" if marks_off(product.get("cut_border")) else cut_style(product["sheet"])
    draw_cut_lines(sheet, boxes, cut, dpi)
    if border_active(product.get("cut_border")):
        pw_in, ph_in = (float(v) for v in product["size_in"])
        turn = bool(lay.get("rotated")) and abs(pw_in - ph_in) > 1e-6
        draw_border_lines(sheet, boxes, [product["cut_border"]] * len(boxes), dpi, [turn] * len(boxes))
    if label and product["sheet"].get("label"):
        _sheet_label(sheet, label, boxes, dpi, cut)
    return sheet


def compose_mixed(items: list[tuple[Path | None, list[float]]], spec: dict, dpi: int, label: str = "",
                  borders: list | None = None) -> Image.Image:
    """A sheet with pieces of different sizes. items: (finished piece, [x, y, w, h] inches).
    borders: per piece, (its size's "cut_border" setting, turned on the sheet?)."""
    from .layout import mixed_sheet_in

    W, H = mixed_sheet_in(spec)
    px = lambda v: inches_to_px(v, dpi)  # noqa: E731
    sheet = Image.new("RGB", (px(W), px(H)), (255, 255, 255))
    boxes = []
    for piece, (x, y, w, h) in items:
        box = (px(x), px(y), px(x) + px(w), px(y) + px(h))
        boxes.append(box)
        if piece is not None:
            _paste_piece(sheet, piece, box)
    if not boxes:
        return sheet
    cut = cut_style(spec)
    # pieces with their own border line need no marks: the line is where to cut
    marked = [b for i, b in enumerate(boxes) if not (borders and i < len(borders) and marks_off(borders[i][0]))]
    draw_cut_lines(sheet, marked, cut if marked else "", dpi)
    if borders and any(border_active(b[0]) for b in borders):
        draw_border_lines(sheet, boxes, [b[0] for b in borders], dpi, [b[1] for b in borders])
    if label and spec.get("label"):
        _sheet_label(sheet, label, boxes, dpi, cut)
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
