"""Magnet designs: a frame, text and decorations drawn around the photo.

A design is plain JSON and does not depend on the piece size: positions are fractions of
the piece (0..1, x from the left, y from the top) and sizes are fractions of the piece's
shorter side, so one design prints on 2x2, 2.5x3.5, 4x6... alike.

    {"id": "...", "name": "...",
     "bg": {"color": "#fff", "color2": "", "texture": "" | "wood" | "paper", "image": "a:file.png"},
     "photo": {"box": [x, y, w, h], "radius": 0.02, "border": 0, "border_color": "#fff", "shadow": false},
     "decor": [{"type": "doodles" | "confetti" | "heart" | "wave" | "cloud" | "rainbow" | "swirl" |
                        "line" | "sparkle" | "rect" | "image", ...}],
     "texts": [{"id": "t1", "label": "Name", "content": "{name}", "placeholder": "Kaviya",
                "font": "Caveat-Bold.ttf", "size": 0.1, "color": "#222", "box": [x, y, w, h],
                "align": "center", "accent_font": "", "accent_color": "", "accent_scale": 1,
                "upper": false, "tracking": 0, "shadow": false, "editable": true}],
     "overlay": "a:frame.png"}

In a text, *words between stars* use the accent font and colour ("is my *favorite* place").
{name}, {event} and {date} are filled in for each photo; a text marked editable can be
replaced for one photo (e.g. the customer's name).
Assets: "a:<file>" = uploaded to <data>/designs/assets, "b:<file>" = bundled in web/brand.
"""
from __future__ import annotations

import copy
import datetime as _dt
import functools
import hashlib
import io
import json
import logging
import math
import random
import re
import threading
from pathlib import Path

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont

log = logging.getLogger("stallsync.designs")

_lock = threading.RLock()
_dirs: dict[str, Path] = {}

DECOR_TYPES = ("doodles", "confetti", "heart", "wave", "cloud", "rainbow", "swirl", "line", "sparkle", "rect", "image",
               "doodle", "shape")
DOODLE_KINDS = ("heart", "hearts", "envelope", "key", "arrow", "bubble", "sparkle", "star", "lock", "flower")
SHAPE_KINDS = ("circle", "star", "triangle", "diamond", "ribbon", "bubble", "burst", "arch")
FONT_EXT = (".ttf", ".otf")
ASSET_EXT = (".png", ".jpg", ".jpeg", ".webp")


# ---------------------------------------------------------------------------
# folders
# ---------------------------------------------------------------------------
def configure(data_dir: Path, resource_dir: Path) -> None:
    """Where user designs, fonts and pictures live (data) and the bundled ones (resource)."""
    data_dir, resource_dir = Path(data_dir), Path(resource_dir)
    with _lock:
        _dirs.update({
            "designs": data_dir / "designs",
            "assets": data_dir / "designs" / "assets",
            "fonts": data_dir / "fonts",
            "builtin_fonts": resource_dir / "web" / "fonts",
            "brand": resource_dir / "web" / "brand",
        })
        for k in ("designs", "assets", "fonts"):
            _dirs[k].mkdir(parents=True, exist_ok=True)
    _thumb_cache.clear()


def _dir(kind: str) -> Path:
    if kind not in _dirs:
        from .config import data_dir, resource_dir

        configure(data_dir(), resource_dir())
    return _dirs[kind]


def safe_file(name: str, exts: tuple[str, ...]) -> str:
    """A plain file name (no folders) with one of the allowed extensions, or ''."""
    name = Path(str(name or "")).name
    stem, ext = Path(name).stem, Path(name).suffix.lower()
    stem = re.sub(r"[^A-Za-z0-9._ -]+", "", stem).strip(" .")[:60]
    return f"{stem}{ext}" if stem and ext in exts else ""


# ---------------------------------------------------------------------------
# fonts
# ---------------------------------------------------------------------------
def font_list() -> list[dict]:
    out = []
    for kind, builtin in (("builtin_fonts", True), ("fonts", False)):
        d = _dir(kind)
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.suffix.lower() in FONT_EXT:
                try:
                    fam, style = ImageFont.truetype(str(p), 20).getname()
                except Exception:  # noqa: BLE001
                    continue
                name = fam if style in ("Regular", "") else f"{fam} {style}"
                out.append({"id": p.name, "name": name, "builtin": builtin})
    return out


def font_path(font_id: str) -> Path | None:
    name = Path(str(font_id or "")).name
    if not name:
        return None
    for kind in ("fonts", "builtin_fonts"):  # an uploaded font can replace a bundled one
        p = _dir(kind) / name
        if p.is_file():
            return p
    return None


@functools.lru_cache(maxsize=128)
def _font(path: str, px: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, px)


def get_font(font_id: str, px: int) -> ImageFont.ImageFont:
    px = max(6, int(px))
    p = font_path(font_id) or font_path("Poppins-SemiBold.ttf")
    if p:
        try:
            return _font(str(p), px)
        except Exception:  # noqa: BLE001
            log.warning("font %s could not be loaded", p)
    from .imaging import get_font as system_font

    return system_font(px)


def save_font(name: str, data: bytes) -> str:
    fn = safe_file(name, FONT_EXT)
    if not fn:
        raise ValueError("Choose a .ttf or .otf font file")
    try:
        ImageFont.truetype(io.BytesIO(data), 20)
    except Exception as e:  # noqa: BLE001
        raise ValueError("This is not a font file Dear Moments can read") from e
    (_dir("fonts") / fn).write_bytes(data)
    _font.cache_clear()
    _thumb_cache.clear()
    return fn


def delete_font(name: str) -> None:
    p = _dir("fonts") / Path(name).name
    if not p.is_file():
        raise ValueError("Only fonts you added can be removed")
    p.unlink()
    _font.cache_clear()
    _thumb_cache.clear()


# ---------------------------------------------------------------------------
# pictures used by designs
# ---------------------------------------------------------------------------
def asset_path(ref: str) -> Path | None:
    ref = str(ref or "")
    if ref.startswith("a:"):
        p = _dir("assets") / Path(ref[2:]).name
    elif ref.startswith("b:"):
        p = _dir("brand") / Path(ref[2:]).name
    else:
        return None
    return p if p.is_file() else None


@functools.lru_cache(maxsize=32)
def _asset(path: str, mtime: float) -> Image.Image:
    im = Image.open(path)
    im.load()
    return im.convert("RGBA")


def load_asset(ref: str) -> Image.Image | None:
    p = asset_path(ref)
    if not p:
        return None
    try:
        return _asset(str(p), p.stat().st_mtime)
    except Exception:  # noqa: BLE001
        log.warning("picture %s could not be read", ref)
        return None


def save_asset(name: str, data: bytes) -> str:
    fn = safe_file(name, ASSET_EXT)
    if not fn:
        raise ValueError("Choose a PNG or JPG picture")
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as e:  # noqa: BLE001
        raise ValueError("This picture could not be read") from e
    if max(im.size) > 6000:
        raise ValueError("The picture is too big (more than 6000 pixels)")
    h = hashlib.sha1(data).hexdigest()[:8]
    fn = f"{Path(fn).stem}-{h}{Path(fn).suffix}"
    (_dir("assets") / fn).write_bytes(data)
    return "a:" + fn


def asset_list() -> list[dict]:
    out = [{"ref": "b:mark.png", "name": "Dear Moments heart", "builtin": True},
           {"ref": "b:logo-compact.png", "name": "Dear Moments logo", "builtin": True}]
    for p in sorted(_dir("assets").iterdir()):
        if p.suffix.lower() in ASSET_EXT:
            out.append({"ref": "a:" + p.name, "name": p.stem, "builtin": False})
    return [a for a in out if asset_path(a["ref"])]


def window_from_overlay(im: Image.Image) -> list[float]:
    """Where the photo shows through a PNG frame: the see-through hole(s) not joined to the edge."""
    a = im.convert("RGBA").getchannel("A")
    w, h = a.size
    s = 240 / max(w, h)
    small = a.resize((max(2, int(w * s)), max(2, int(h * s))), Image.NEAREST)
    hole = small.point(lambda v: 255 if v < 128 else 0)  # see-through = 255
    if not hole.getbbox():
        return [0.0, 0.0, 1.0, 1.0]
    inside = hole.copy()
    sw, sh = inside.size
    for x in range(sw):  # clear see-through areas touching the edge (rounded corners, outside)
        for y in (0, sh - 1):
            if inside.getpixel((x, y)) == 255:
                ImageDraw.floodfill(inside, (x, y), 0)
    for y in range(sh):
        for x in (0, sw - 1):
            if inside.getpixel((x, y)) == 255:
                ImageDraw.floodfill(inside, (x, y), 0)
    box = inside.getbbox() or hole.getbbox()
    x0, y0, x1, y1 = box
    return [round(x0 / sw, 4), round(y0 / sh, 4), round((x1 - x0) / sw, 4), round((y1 - y0) / sh, 4)]


# ---------------------------------------------------------------------------
# design storage
# ---------------------------------------------------------------------------
def _clamp(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    if math.isnan(v):
        return default
    return max(lo, min(hi, v))


def _color(v, default="#000000"):
    try:
        ImageColor.getrgb(str(v))
        return str(v)
    except (ValueError, TypeError):
        return default


def _box(v, default):
    try:
        x, y, w, h = (float(t) for t in v)
    except (TypeError, ValueError):
        return list(default)
    x, y = max(-0.5, min(1.0, x)), max(-0.5, min(1.0, y))
    w, h = max(0.01, min(2.0, w)), max(0.01, min(2.0, h))
    return [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]


def clean_design(d: dict) -> dict:
    """A safe, complete copy of a design from the dashboard (unknown keys dropped)."""
    d = d or {}
    bg = d.get("bg") or {}
    ph = d.get("photo") or {}
    out = {
        "id": re.sub(r"[^a-z0-9_-]+", "", str(d.get("id") or "").lower())[:40],
        "name": str(d.get("name") or "My design")[:60],
        "tags": [str(t)[:20] for t in (d.get("tags") or [])][:6],
        "bg": {"color": _color(bg.get("color"), "#ffffff"), "color2": _color(bg.get("color2"), "") if bg.get("color2") else "",
               "texture": bg.get("texture") if bg.get("texture") in ("wood", "paper") else "",
               "image": str(bg.get("image") or "")[:120]},
        "photo": {"box": _box(ph.get("box"), [0.06, 0.06, 0.88, 0.74]),
                  "radius": _clamp(ph.get("radius"), 0, 0.5, 0), "border": _clamp(ph.get("border"), 0, 0.2, 0),
                  "border_color": _color(ph.get("border_color"), "#ffffff"), "shadow": bool(ph.get("shadow")),
                  "shape": ph.get("shape") if ph.get("shape") in ("rect", "circle", "heart") else "rect"},
        "decor": [],
        "texts": [],
        "overlay": str(d.get("overlay") or "")[:120],
        "customer": d.get("customer", True) is not False,  # customers may choose it on their phone
        "hidden": bool(d.get("hidden")),  # one photo's own design made in the studio: not in the lists
    }
    for item in (d.get("decor") or [])[:40]:
        if isinstance(item, dict) and item.get("type") in DECOR_TYPES:
            it = {k: v for k, v in item.items() if isinstance(v, (str, int, float, bool, list)) and k != "id"}
            for k in ("color", "color2"):
                if k in it:
                    it[k] = _color(it[k], "#000000")
            if "colors" in it:
                it["colors"] = [_color(c, "#000000") for c in (it["colors"] or [])][:8] or ["#000000"]
            for k in ("x", "y", "w", "h", "size", "width", "opacity", "top", "amp", "density", "count"):
                if k in it:
                    it[k] = _clamp(it[k], -2, 400, 0)
            if "rotate" in it:
                it["rotate"] = _clamp(it["rotate"], -180, 180, 0)
            if it["type"] == "doodle" and it.get("kind") not in DOODLE_KINDS:
                it["kind"] = "heart"
            if it["type"] == "shape" and it.get("kind") not in SHAPE_KINDS:
                it["kind"] = "circle"
            it["under"] = bool(it.get("under"))  # drawn behind the photo
            if "box" in it:
                it["box"] = _box(it["box"], [0, 0, 1, 1])
            out["decor"].append(it)
    for i, t in enumerate((d.get("texts") or [])[:8]):
        if not isinstance(t, dict):
            continue
        out["texts"].append({
            "id": re.sub(r"[^a-z0-9_]+", "", str(t.get("id") or f"t{i + 1}").lower())[:12] or f"t{i + 1}",
            "label": str(t.get("label") or f"Text {i + 1}")[:30],
            "content": str(t.get("content") or "")[:160],
            "placeholder": str(t.get("placeholder") or "")[:60],
            "font": Path(str(t.get("font") or "Poppins-SemiBold.ttf")).name,
            "size": _clamp(t.get("size"), 0.02, 0.6, 0.1),
            "color": _color(t.get("color"), "#222222"),
            "box": _box(t.get("box"), [0.05, 0.82, 0.9, 0.14]),
            "align": t.get("align") if t.get("align") in ("left", "center", "right") else "center",
            "accent_font": Path(str(t.get("accent_font") or "")).name,
            "accent_color": _color(t.get("accent_color"), "") if t.get("accent_color") else "",
            "accent_scale": _clamp(t.get("accent_scale"), 0.5, 2.5, 1),
            "upper": bool(t.get("upper")),
            "tracking": _clamp(t.get("tracking"), 0, 0.5, 0),
            "shadow": bool(t.get("shadow")),
            "editable": t.get("editable", True) is not False,
            "rotate": _clamp(t.get("rotate"), -180, 180, 0),
        })
    return out


def _user_files() -> list[Path]:
    d = _dir("designs")
    return sorted(p for p in d.glob("*.json") if p.is_file())


def list_designs() -> list[dict]:
    """Bundled designs first, then the ones made on this laptop."""
    out = []
    for b in BUILTIN:
        x = copy.deepcopy(b)
        x["builtin"] = True
        out.append(x)
    for p in _user_files():
        try:
            x = clean_design(json.loads(p.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            log.warning("design file %s could not be read", p)
            continue
        x["id"] = p.stem
        x["builtin"] = False
        out.append(x)
    return out


def get_design(design_id: str | None) -> dict | None:
    if not design_id or design_id == "none":
        return None
    for b in BUILTIN:
        if b["id"] == design_id:
            x = copy.deepcopy(b)
            x["builtin"] = True
            return x
    p = _dir("designs") / f"{Path(str(design_id)).name}.json"
    if p.is_file():
        try:
            x = clean_design(json.loads(p.read_text(encoding="utf-8")))
            x["id"], x["builtin"] = p.stem, False
            return x
        except Exception:  # noqa: BLE001
            log.warning("design %s could not be read", design_id)
    return None


def save_design(d: dict) -> dict:
    d = clean_design(d)
    builtin_ids = {b["id"] for b in BUILTIN}
    if not d["id"] or d["id"] in builtin_ids:  # editing a bundled design saves your own copy
        base = re.sub(r"[^a-z0-9]+", "-", d["name"].lower()).strip("-")[:24] or "design"
        n, did = 1, base
        while did in builtin_ids or (_dir("designs") / f"{did}.json").exists():
            n += 1
            did = f"{base}-{n}"
        d["id"] = did
    p = _dir("designs") / f"{d['id']}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    _thumb_cache.clear()
    d["builtin"] = False
    return d


def delete_design(design_id: str) -> None:
    p = _dir("designs") / f"{Path(str(design_id)).name}.json"
    if not p.is_file():
        raise ValueError("Bundled designs cannot be deleted")
    p.unlink()
    _thumb_cache.clear()


def design_from_overlay(name: str, ref: str) -> dict:
    im = load_asset(ref)
    if im is None:
        raise ValueError("picture not found")
    box = window_from_overlay(im)
    return save_design({"name": name or "My frame", "bg": {"color": "#ffffff"},
                        "photo": {"box": box}, "overlay": ref, "texts": [], "decor": []})


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------
def photo_box_px(design: dict, size: tuple[int, int]) -> tuple[int, int, int, int]:
    W, H = size
    x, y, w, h = design["photo"]["box"]
    x0, y0 = int(round(x * W)), int(round(y * H))
    x1, y1 = int(round((x + w) * W)), int(round((y + h) * H))
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, max(x0 + 1, x1)), min(H, max(y0 + 1, y1))
    return x0, y0, x1, y1


def photo_aspect(design: dict | None, piece_w: float, piece_h: float) -> float:
    """Width/height of the photo window for a piece of this size."""
    if not design:
        return piece_w / piece_h
    _, _, w, h = design["photo"]["box"]
    w, h = min(w, 1.0), min(h, 1.0)
    return (w * piece_w) / (h * piece_h)


def fill_text(t: dict, values: dict, preview: bool) -> str:
    """The words for one text item, for one photo."""
    own = (values.get("texts") or {}).get(t["id"]) if t.get("editable", True) else None
    if own is not None and str(own).strip():
        s = str(own)
    else:
        date = values.get("date") or _dt.date.today().strftime("%d %b %Y")
        try:
            s = t["content"].format(name=values.get("name") or "", event=values.get("event") or "", date=date)
        except (KeyError, IndexError, ValueError):
            s = t["content"]
        if not s.strip() and preview:
            s = t.get("placeholder") or ""
    return s.upper() if t.get("upper") else s


def _texture(kind: str, size: tuple[int, int], base: str) -> Image.Image:
    W, H = size
    r, g, b = ImageColor.getrgb(base)
    sw, sh = max(8, W // 3), max(8, H // 3)
    rnd = random.Random(7)
    im = Image.new("RGB", (sw, sh), (r, g, b))
    px = im.load()
    if kind == "wood":
        waves = [(rnd.uniform(0.6, 1.8), rnd.uniform(0, 6.3)) for _ in range(3)]
        jitter = [rnd.uniform(-1, 1) for _ in range(sw)]
        for x in range(sw):
            for y in range(sh):
                fy = y / sh
                off = sum(math.sin(fy * f * 6.28 + p + x / sw * 2) for f, p in waves) * 0.5
                v = (math.sin(x / sw * 90 + off * 4) * 0.35 + math.sin(x / sw * 23 + off * 2) * 0.45
                     + jitter[x] * 0.12)
                k = 1 - 0.06 * (v + 0.9)
                px[x, y] = (int(r * k), int(g * k), int(b * k))
    else:  # paper
        for x in range(sw):
            for y in range(sh):
                k = 1 - rnd.random() * 0.035
                px[x, y] = (int(r * k), int(g * k), int(b * k))
    return im.resize((W, H), Image.BICUBIC)


def _background(design: dict, size: tuple[int, int]) -> Image.Image:
    bg = design["bg"]
    W, H = size
    color = bg.get("color") or "#ffffff"
    if bg.get("texture"):
        im = _texture(bg["texture"], size, color)
    elif bg.get("color2"):
        top, bot = ImageColor.getrgb(color), ImageColor.getrgb(bg["color2"])
        grad = Image.new("RGB", (1, 256))
        for i in range(256):
            t = i / 255
            grad.putpixel((0, i), tuple(int(top[c] + (bot[c] - top[c]) * t) for c in range(3)))
        im = grad.resize((W, H), Image.BICUBIC)
    else:
        im = Image.new("RGB", size, ImageColor.getrgb(color))
    pic = load_asset(bg.get("image"))
    if pic is not None:
        from PIL import ImageOps

        pic = ImageOps.fit(pic, size, Image.LANCZOS)
        im.paste(pic, (0, 0), pic)
    return im.convert("RGBA")


def _heart_points(cx, cy, s, rot=0.0, n=60):
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        x, y = x / 34 * s, (y + 2) / 34 * s
        if rot:
            c, sn = math.cos(rot), math.sin(rot)
            x, y = x * c - y * sn, x * sn + y * c
        pts.append((cx + x, cy + y))
    return pts


def _rot(pts, cx, cy, s, rot):
    c, sn = math.cos(rot), math.sin(rot)
    return [(cx + (x * c - y * sn) * s, cy + (x * sn + y * c) * s) for x, y in pts]


def _star_points(cx, cy, r, n=5, inner=0.45, rot=-math.pi / 2):
    pts = []
    for i in range(n * 2):
        rr = r if i % 2 == 0 else r * inner
        a = rot + math.pi * i / n
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return pts


def _doodle(d: ImageDraw.ImageDraw, kind: str, cx: float, cy: float, s: float, rot: float, color, w: int) -> None:
    """Small hand-drawn style line pictures (unit = s, centred on cx, cy)."""
    def line(pts, close=False):
        pts = _rot(pts, cx, cy, s, rot)
        if close:
            pts = pts + [pts[0]]
        d.line(pts, fill=color, width=w, joint="curve")

    if kind == "heart":
        line([((x - cx) / s, (y - cy) / s) for x, y in _heart_points(cx, cy, s * 0.9)], close=True)
    elif kind == "hearts":
        line([((x - cx) / s, (y - cy) / s) for x, y in _heart_points(cx - s * 0.12, cy, s * 0.7)], close=True)
        line([((x - cx) / s, (y - cy) / s) for x, y in _heart_points(cx + s * 0.28, cy - s * 0.28, s * 0.35)], close=True)
    elif kind == "envelope":
        line([(-0.45, -0.3), (0.45, -0.3), (0.45, 0.3), (-0.45, 0.3)], close=True)
        line([(-0.45, -0.3), (0, 0.05), (0.45, -0.3)])
        line([((x - cx) / s, (y - cy) / s) for x, y in _heart_points(cx, cy + s * 0.12, s * 0.2)], close=True)
    elif kind == "key":
        line([((x - cx) / s, (y - cy) / s) for x, y in _heart_points(cx, cy - s * 0.25, s * 0.42)], close=True)
        line([(0, -0.08), (0, 0.48)])
        line([(0, 0.3), (0.14, 0.3)])
        line([(0, 0.42), (0.1, 0.42)])
    elif kind == "arrow":
        line([(-0.45, 0.45), (0.42, -0.42)])
        line([(0.42, -0.42), (0.2, -0.4)])
        line([(0.42, -0.42), (0.4, -0.2)])
        for k in (0, 0.12):
            line([(-0.45 + k, 0.45 - k), (-0.45 + k, 0.25 - k)])
            line([(-0.45 + k, 0.45 - k), (-0.25 + k, 0.45 - k)])
    elif kind == "bubble":
        pts = [(0.45 * math.cos(a), 0.33 * math.sin(a) - 0.06) for a in [i * math.pi / 18 for i in range(36)]]
        line(pts[:28] + [(-0.32, 0.38), (-0.2, 0.2)] + pts[29:], close=True)
        line([((x - cx) / s, (y - cy) / s) for x, y in _heart_points(cx, cy - s * 0.06, s * 0.3)], close=True)
    elif kind == "sparkle":
        line([(0, -0.45), (0.08, -0.08), (0.45, 0), (0.08, 0.08), (0, 0.45), (-0.08, 0.08), (-0.45, 0), (-0.08, -0.08)], close=True)
    elif kind == "star":
        line([((x - cx) / s, (y - cy) / s) for x, y in _star_points(cx, cy, s * 0.45)], close=True)
    elif kind == "lock":
        line([((x - cx) / s, (y - cy) / s) for x, y in _heart_points(cx, cy + s * 0.1, s * 0.7)], close=True)
        pts = [(0.18 * math.cos(a), -0.2 + 0.2 * math.sin(a)) for a in [math.pi + i * math.pi / 10 for i in range(11)]]
        line(pts)
    elif kind == "flower":
        for k in range(5):
            a = k * 2 * math.pi / 5
            px, py = 0.22 * math.cos(a), 0.22 * math.sin(a)
            line([(px + 0.16 * math.cos(b), py + 0.16 * math.sin(b)) for b in [i * math.pi / 8 for i in range(17)]])
        line([(0.07 * math.cos(b), 0.07 * math.sin(b)) for b in [i * math.pi / 6 for i in range(13)]])


_doodle_icons: dict = {}


def doodle_png(kind: str, px: int = 64) -> bytes | None:
    """Small picture of one doodle, for the editor's Elements list."""
    if kind not in DOODLE_KINDS:
        return None
    if kind not in _doodle_icons:
        k = 3
        im = Image.new("RGBA", (px * k, px * k), (0, 0, 0, 0))
        _doodle(ImageDraw.Draw(im), kind, px * k / 2, px * k / 2, px * k * 0.9, 0.0, (40, 40, 46, 255), max(2, int(px * k * 0.045)))
        buf = io.BytesIO()
        im.resize((px, px), Image.LANCZOS).save(buf, "PNG")
        _doodle_icons[kind] = buf.getvalue()
    return _doodle_icons[kind]


DOODLE_SETS = {
    "love": ["heart", "envelope", "key", "arrow", "bubble", "hearts", "lock", "sparkle"],
    "stars": ["star", "sparkle", "heart", "star", "sparkle"],
    "flowers": ["flower", "heart", "sparkle", "flower"],
}


def _free_spots(W, H, blocked, size, density, seed):
    """Spots for small pictures in the free space around the photo and the texts."""
    rnd = random.Random(seed)
    step = size * (1.25 / max(0.3, min(density, 3)))
    spots = []
    y = size * 0.6
    while y < H - size * 0.5:
        x = size * 0.6 + (rnd.random() - 0.5) * size * 0.3
        while x < W - size * 0.5:
            jx, jy = x + (rnd.random() - 0.5) * size * 0.4, y + (rnd.random() - 0.5) * size * 0.4
            box = (jx - size / 2, jy - size / 2, jx + size / 2, jy + size / 2)
            if box[0] >= 0 and box[1] >= 0 and box[2] <= W and box[3] <= H and not any(
                    box[0] < b[2] and box[2] > b[0] and box[1] < b[3] and box[3] > b[1] for b in blocked):
                spots.append((jx, jy))
            x += step
        y += step
    return spots, rnd


def _rgba(color, opacity=1.0):
    r, g, b = ImageColor.getrgb(color)[:3]
    return (r, g, b, int(255 * max(0.0, min(1.0, opacity))))


def _shape(layer: Image.Image, it: dict, W: int, H: int, m: float) -> None:
    """A filled or outlined shape in the box centred on x, y (w, h = share of the piece)."""
    kind = it.get("kind", "circle")
    cx, cy = float(it.get("x", 0.5)) * W, float(it.get("y", 0.5)) * H
    w, h = max(2.0, float(it.get("w", 0.3)) * W), max(2.0, float(it.get("h", 0.3)) * H)
    col = _rgba(it.get("color", "#000000"), float(it.get("opacity", 1) or 1))
    outline = bool(it.get("outline"))
    lw = max(1, int(m * float(it.get("width", 0.008) or 0.008)))
    pad = lw * 2 + 4
    tile = Image.new("RGBA", (int(w + 2 * pad), int(h + 2 * pad)), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    x0, y0, x1, y1 = pad, pad, pad + w, pad + h
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2

    def poly(pts):
        if outline:
            d.line(pts + [pts[0]], fill=col, width=lw, joint="curve")
        else:
            d.polygon(pts, fill=col)

    if kind == "circle":
        if outline:
            d.ellipse([x0, y0, x1, y1], outline=col, width=lw)
        else:
            d.ellipse([x0, y0, x1, y1], fill=col)
    elif kind == "star":
        pts = _star_points(mx, my, 1.0, 5, 0.45)
        poly([(mx + (x - mx) * w / 2, my + (y - my) * h / 2 * 1.05 + h * 0.04) for x, y in pts])
    elif kind == "burst":
        pts = _star_points(mx, my, 1.0, 12, 0.78)
        poly([(mx + (x - mx) * w / 2, my + (y - my) * h / 2) for x, y in pts])
    elif kind == "triangle":
        poly([(mx, y0), (x1, y1), (x0, y1)])
    elif kind == "diamond":
        poly([(mx, y0), (x1, my), (mx, y1), (x0, my)])
    elif kind == "ribbon":  # a banner with folded ends, for names and dates
        e = min(w * 0.12, h * 0.6)
        poly([(x0, y0), (x1, y0), (x1 - e, my), (x1, y1), (x0, y1), (x0 + e, my)])
    elif kind == "bubble":  # a speech bubble
        bh = h * 0.78
        if outline:
            d.rounded_rectangle([x0, y0, x1, y0 + bh], radius=min(w, bh) * 0.3, outline=col, width=lw)
        else:
            d.rounded_rectangle([x0, y0, x1, y0 + bh], radius=min(w, bh) * 0.3, fill=col)
        tail = [(x0 + w * 0.22, y0 + bh - lw), (x0 + w * 0.36, y0 + bh - lw), (x0 + w * 0.18, y1)]
        if outline:
            d.line(tail[1:] + [tail[0]], fill=col, width=lw, joint="curve")
        else:
            d.polygon(tail, fill=col)
    elif kind == "arch":  # a rounded-top window
        r = w / 2
        if outline:
            d.arc([x0, y0, x1, y0 + w], 180, 360, fill=col, width=lw)
            d.line([(x0 + lw / 2, y0 + r), (x0 + lw / 2, y1), (x1 - lw / 2, y1), (x1 - lw / 2, y0 + r)], fill=col, width=lw)
        else:
            d.pieslice([x0, y0, x1, y0 + w], 180, 360, fill=col)
            d.rectangle([x0, y0 + r, x1, y1], fill=col)
    rot = float(it.get("rotate", 0) or 0)
    if rot:
        tile = tile.rotate(-rot, expand=True, resample=Image.BICUBIC)
    layer.alpha_composite(tile, (int(cx - tile.width / 2), int(cy - tile.height / 2)))


def _draw_decor(layer: Image.Image, design: dict, blocked: list, k: float, only: set | None = None) -> None:
    """Decorations (all, or the ones whose index is in `only`), on a layer drawn k times bigger
    (smooth edges after shrinking)."""
    W, H = layer.size
    m = min(W, H)
    d = ImageDraw.Draw(layer)
    for i, it in enumerate(design["decor"]):
        if only is not None and i not in only:
            continue
        t = it["type"]
        col = it.get("color", "#000000")
        op = float(it.get("opacity", 1) or 1)
        if t == "doodles":
            size = m * float(it.get("size", 0.11) or 0.11)
            for _ in range(6):  # shrink until they fit in the border around the photo
                spots, rnd = _free_spots(W, H, blocked, size, float(it.get("density", 1) or 1), 11 + i)
                if len(spots) >= 8:
                    break
                size *= 0.85
            kinds = DOODLE_SETS.get(it.get("set", "love"), DOODLE_SETS["love"])
            w = max(1, int(m * float(it.get("width", 0.007) or 0.007)))
            for n, (x, y) in enumerate(spots):
                _doodle(d, kinds[n % len(kinds)], x, y, size * rnd.uniform(0.75, 0.95), rnd.uniform(-0.45, 0.45), _rgba(col, op), w)
        elif t == "confetti":
            colors = it.get("colors") or [col]
            size = m * float(it.get("size", 0.035) or 0.035)
            spots, rnd = _free_spots(W, H, blocked if it.get("area", "margin") == "margin" else [], size * 1.6,
                                     float(it.get("density", 1) or 1), 23 + i)
            for n, (x, y) in enumerate(spots):
                if rnd.random() > 0.75:
                    continue
                c = _rgba(colors[n % len(colors)], op)
                s = size * rnd.uniform(0.5, 1.2)
                if it.get("hearts", True) and rnd.random() < 0.3:
                    d.polygon(_heart_points(x, y, s * 1.6, rnd.uniform(-0.5, 0.5)), fill=c)
                else:
                    d.ellipse([x - s / 2, y - s / 2, x + s / 2, y + s / 2], fill=c)
        elif t == "heart":
            x, y, s = it.get("x", 0.5) * W, it.get("y", 0.5) * H, m * float(it.get("size", 0.12) or 0.12)
            pts = _heart_points(x, y, s, math.radians(float(it.get("rotate", 0) or 0)))
            if it.get("outline"):
                d.line(pts + [pts[0]], fill=_rgba(col, op), width=max(1, int(m * float(it.get("width", 0.008) or 0.008))), joint="curve")
            else:
                d.polygon(pts, fill=_rgba(col, op))
        elif t == "sparkle":
            x, y, s = it.get("x", 0.5) * W, it.get("y", 0.5) * H, m * float(it.get("size", 0.06) or 0.06)
            d.polygon(_star_points(x, y, s / 2, 4, 0.28, 0), fill=_rgba(col, op))
        elif t == "wave":
            top, amp = float(it.get("top", 0.75)) * H, float(it.get("amp", 0.04)) * H
            pts = [(x, top + amp * math.sin(x / W * math.pi * 2 * 0.9 + 0.6)) for x in range(0, W + 1, max(1, W // 120))]
            d.polygon(pts + [(W, H), (0, H)], fill=_rgba(col, op))
            if it.get("line", True):
                line = [(x, y - amp * 0.55) for x, y in pts]
                d.line(line, fill=_rgba(it.get("color2", "#ffffff"), 0.9), width=max(1, int(m * 0.006)))
        elif t == "cloud":
            cx, cy = it.get("x", 0.5) * W, it.get("y", 0.85) * H
            w, h = float(it.get("w", 0.6)) * W, float(it.get("h", 0.22)) * H
            c = _rgba(col, op)
            d.rounded_rectangle([cx - w / 2, cy - h * 0.15, cx + w / 2, cy + h / 2], radius=h * 0.3, fill=c)
            for fx, fy, fr in ((-0.3, 0.0, 0.3), (-0.05, -0.18, 0.4), (0.25, -0.05, 0.32)):
                r = fr * h * 1.4
                d.ellipse([cx + fx * w - r, cy + fy * h - r, cx + fx * w + r, cy + fy * h + r], fill=c)
        elif t == "rainbow":
            cx, cy, r = it.get("x", 0.8) * W, it.get("y", 0.85) * H, m * float(it.get("size", 0.12) or 0.12)
            colors = it.get("colors") or ["#ef8a80", "#f6c36b", "#9fd3c7", "#8fb8e8"]
            band = r / (len(colors) + 1.5)
            for n, c in enumerate(colors):
                rr = r - n * band
                d.arc([cx - rr, cy - rr, cx + rr, cy + rr], 180, 360, fill=_rgba(c, op), width=max(1, int(band * 0.85)))
        elif t == "swirl":
            y0, wdt = float(it.get("y", 0.9)) * H, max(1, int(m * float(it.get("width", 0.008) or 0.008)))
            x0 = float(it.get("x", 0.12)) * W
            s = m * float(it.get("size", 0.12) or 0.12)
            hp = _heart_points(x0, y0 - s * 0.15, s)
            d.line(hp + [hp[0]], fill=_rgba(col, op), width=wdt, joint="curve")
            pts = [(x0, y0 + s * 0.45)]
            x = x0
            while x < W * float(it.get("end", 0.95)):
                x += W / 160
                f = (x - x0) / (W - x0)
                pts.append((x, y0 + s * 0.45 - math.sin(f * math.pi * 2.2) * s * 0.35 * (1 - f * 0.6)))
            d.line(pts, fill=_rgba(col, op), width=wdt, joint="curve")
        elif t == "line":
            x, y, w = it.get("x", 0.3) * W, it.get("y", 0.9) * H, float(it.get("w", 0.4)) * W
            wdt = max(1, int(m * float(it.get("width", 0.006) or 0.006)))
            pts = [(x + w * f, y + math.sin(f * math.pi) * m * 0.012 - f * m * 0.01) for f in [n / 40 for n in range(41)]]
            d.line(pts, fill=_rgba(col, op), width=wdt, joint="curve")
        elif t == "rect":
            x, y, w, h = it.get("box", [0, 0.8, 1, 0.2])
            box = [x * W, y * H, (x + w) * W, (y + h) * H]
            rad = m * float(it.get("radius", 0) or 0)
            if it.get("outline"):
                d.rounded_rectangle(box, radius=rad, outline=_rgba(col, op), width=max(1, int(m * float(it.get("width", 0.006) or 0.006))))
            else:
                d.rounded_rectangle(box, radius=rad, fill=_rgba(col, op))
        elif t == "doodle":
            x, y, sz = it.get("x", 0.5) * W, it.get("y", 0.5) * H, m * float(it.get("size", 0.12) or 0.12)
            w = max(1, int(m * float(it.get("width", 0.007) or 0.007)))
            _doodle(d, it.get("kind", "heart"), x, y, sz, math.radians(float(it.get("rotate", 0) or 0)), _rgba(col, op), w)
        elif t == "shape":
            _shape(layer, it, W, H, m)
            d = ImageDraw.Draw(layer)
        elif t == "image":
            pic = load_asset(it.get("asset"))
            if pic is not None:
                w = max(1, int(float(it.get("w", 0.2)) * W))
                h = max(1, int(pic.height * w / pic.width))
                p = pic.resize((w, h), Image.LANCZOS)
                if op < 1:
                    p.putalpha(p.getchannel("A").point(lambda v: int(v * op)))
                rot = float(it.get("rotate", 0) or 0)
                if rot:
                    p = p.rotate(-rot, expand=True, resample=Image.BICUBIC)
                x, y = it.get("x", 0.5) * W - p.width / 2, it.get("y", 0.5) * H - p.height / 2
                layer.alpha_composite(p, (int(x), int(y)))


def _segments(s: str) -> list[tuple[str, bool]]:
    parts = s.split("*")
    return [(p, i % 2 == 1) for i, p in enumerate(parts) if p]


def _draw_text(canvas: Image.Image, t: dict, s: str) -> None:
    if not s.strip():
        return
    W, H = canvas.size
    m = min(W, H)
    x, y, w, h = t["box"]
    box = (x * W, y * H, (x + w) * W, (y + h) * H)
    bw, bh = box[2] - box[0], box[3] - box[1]
    lines = s.split("\n")
    acc_scale = float(t.get("accent_scale") or 1)

    def measure(px):
        fn = get_font(t["font"], px)
        fa = get_font(t.get("accent_font") or t["font"], int(px * acc_scale))
        trk = t.get("tracking", 0) * px
        rows = []
        for ln in lines:
            segs = _segments(ln) or [("", False)]
            width = 0.0
            asc = desc = 0
            for txt, acc in segs:
                f = fa if acc else fn
                width += f.getlength(txt) + trk * len(txt)
                a, dsc = f.getmetrics()
                asc, desc = max(asc, a), max(desc, dsc)
            rows.append((segs, width, asc, desc))
        return fn, fa, trk, rows

    px = int(m * t["size"])
    for _ in range(40):
        fn, fa, trk, rows = measure(px)
        tot_h = sum(a + dsc for _, _, a, dsc in rows) * 0.95
        if (max(r[1] for r in rows) <= bw and tot_h <= bh * 1.15) or px <= 6:
            break
        px = max(6, int(px * 0.92))
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    col = ImageColor.getrgb(t["color"])
    acol = ImageColor.getrgb(t.get("accent_color") or t["color"])
    tot_h = sum(a + dsc for _, _, a, dsc in rows) * 0.95
    cy = box[1] + (bh - tot_h) / 2
    for segs, width, asc, desc in rows:
        if t["align"] == "left":
            cx = box[0]
        elif t["align"] == "right":
            cx = box[2] - width
        else:
            cx = box[0] + (bw - width) / 2
        base = cy + asc
        for txt, acc in segs:
            f = fa if acc else fn
            c = acol if acc else col
            if trk:
                for ch in txt:
                    d.text((cx, base), ch, font=f, fill=c, anchor="ls")
                    cx += f.getlength(ch) + trk
            else:
                d.text((cx, base), txt, font=f, fill=c, anchor="ls")
                cx += f.getlength(txt)
        cy += (asc + desc) * 0.95
    if t.get("rotate"):
        cxm, cym = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        layer = layer.rotate(-t["rotate"], center=(cxm, cym), resample=Image.BICUBIC)
    if t.get("shadow"):
        sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        sh.putalpha(layer.getchannel("A").point(lambda v: int(v * 0.45)))
        sh = sh.filter(ImageFilter.GaussianBlur(max(1, m * 0.006)))
        canvas.alpha_composite(sh, (max(1, int(m * 0.004)), max(1, int(m * 0.005))))
    canvas.alpha_composite(layer)


def _shape_mask(size: tuple[int, int], shape: str, radius: int) -> Image.Image:
    w, h = size
    k = 3
    mask = Image.new("L", (w * k, h * k), 0)
    d = ImageDraw.Draw(mask)
    if shape == "circle":
        d.ellipse([0, 0, w * k - 1, h * k - 1], fill=255)
    elif shape == "heart":
        s = min(w, h) * k * 1.02
        d.polygon(_heart_points(w * k / 2, h * k / 2, s), fill=255)
    else:
        d.rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=radius * k, fill=255)
    return mask.resize((w, h), Image.LANCZOS)


def render(design: dict, photo: Image.Image | None, size: tuple[int, int], values: dict | None = None,
           preview: bool = False, skip: str | None = None, only: str | None = None) -> Image.Image:
    """The finished piece: background, decorations behind the photo, the photo (already the size
    of its window), decorations, texts, frame picture.

    Element keys: "photo", "t:<n>" (text n), "d:<n>" (decoration n), "bg", "overlay".
    skip leaves one element out; only draws just that element on a see-through piece
    (the design editor drags it smoothly over the rest)."""
    values = values or {}
    W, H = size
    m = min(W, H)

    def want(key: str) -> bool:
        return key == only if only is not None else key != skip

    canvas = _background(design, size) if want("bg") else Image.new("RGBA", size, (0, 0, 0, 0))
    x0, y0, x1, y1 = photo_box_px(design, size)
    pw, ph = x1 - x0, y1 - y0
    pd = design["photo"]
    under = {i for i, it in enumerate(design["decor"]) if it.get("under") and want(f"d:{i}")}
    over = {i for i, it in enumerate(design["decor"]) if not it.get("under") and want(f"d:{i}")}
    blocked_cache: list = []

    def decor_layer(idx: set) -> None:
        if not idx:
            return
        k = 3 if max(W, H) <= 1400 else 2
        layer = Image.new("RGBA", (W * k, H * k), (0, 0, 0, 0))
        if not blocked_cache:
            blocked_cache.extend(_blocked(design, values, W, H, m, k, (x0, y0, x1, y1)))
        _draw_decor(layer, design, blocked_cache, k, idx)
        canvas.alpha_composite(layer.resize(size, Image.LANCZOS))

    decor_layer(under)
    if photo is not None and want("photo"):
        photo = photo.convert("RGBA")
        if photo.size != (pw, ph):
            from PIL import ImageOps

            photo = ImageOps.fit(photo, (pw, ph), Image.LANCZOS)
        radius = int(m * pd.get("radius", 0))
        shape = pd.get("shape", "rect")
        mask = _shape_mask((pw, ph), shape, radius) if (radius or shape != "rect") else None
        bdr = int(m * pd.get("border", 0))
        if pd.get("shadow"):
            sh = Image.new("RGBA", size, (0, 0, 0, 0))
            sm = mask or Image.new("L", (pw, ph), 255)
            blk = Image.new("RGBA", (pw + 2 * bdr, ph + 2 * bdr), (0, 0, 0, 90))
            big = sm.resize((pw + 2 * bdr, ph + 2 * bdr))
            sh.paste(blk, (x0 - bdr + int(m * 0.01), y0 - bdr + int(m * 0.014)), big)
            canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(m * 0.012)))
        if bdr:
            frame = Image.new("RGBA", (pw + 2 * bdr, ph + 2 * bdr), _rgba(pd.get("border_color", "#ffffff")))
            fm = _shape_mask(frame.size, shape, radius + bdr) if (radius or shape != "rect") else None
            canvas.alpha_composite(_masked(frame, fm), (x0 - bdr, y0 - bdr))
        if mask is not None:
            photo.putalpha(ImageChops.multiply(photo.getchannel("A"), mask))
        canvas.alpha_composite(photo, (x0, y0))
    decor_layer(over)
    for i, t in enumerate(design["texts"]):
        if want(f"t:{i}"):
            _draw_text(canvas, t, fill_text(t, values, preview))
    ov = load_asset(design.get("overlay")) if want("overlay") else None
    if ov is not None:
        canvas.alpha_composite(ov.resize(size, Image.LANCZOS))
    return canvas if only is not None else canvas.convert("RGB")


def _masked(im: Image.Image, mask: Image.Image | None) -> Image.Image:
    if mask is None:
        return im
    im = im.copy()
    im.putalpha(ImageChops.multiply(im.getchannel("A"), mask))
    return im


def _blocked(design: dict, values: dict, W: int, H: int, m: int, k: int, pbox) -> list:
    """Areas scattered doodles and confetti keep away from: the photo, the words, the other pictures."""
    x0, y0, x1, y1 = pbox
    gap = m * 0.02 * k
    blocked = [(x0 * k - gap, y0 * k - gap, x1 * k + gap, y1 * k + gap)]
    for t in design["texts"]:
        if fill_text(t, values, True).strip():
            bx, by, bw_, bh_ = t["box"]
            blocked.append((bx * W * k, by * H * k, (bx + bw_) * W * k, (by + bh_) * H * k))
    for it in design["decor"]:
        cx, cy = float(it.get("x", 0.5)) * W * k, float(it.get("y", 0.5)) * H * k
        if it["type"] in ("heart", "sparkle", "rainbow", "doodle"):
            s = float(it.get("size", 0.12) or 0.12) * m * k * 1.2
            blocked.append((cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2))
        elif it["type"] in ("cloud", "image", "shape"):
            w_, h_ = float(it.get("w", 0.3)) * W * k, float(it.get("h", it.get("w", 0.3))) * H * k
            blocked.append((cx - w_ / 2, cy - h_ / 2, cx + w_ / 2, cy + h_ / 2))
        elif it["type"] == "line":
            x_, y_, w_ = float(it.get("x", 0.3)) * W * k, float(it.get("y", 0.9)) * H * k, float(it.get("w", 0.4)) * W * k
            blocked.append((x_ - m * k * 0.03, y_ - m * k * 0.04, x_ + w_ + m * k * 0.03, y_ + m * k * 0.04))
        elif it["type"] == "swirl":
            y_ = float(it.get("y", 0.9)) * H * k
            s = float(it.get("size", 0.12) or 0.12) * m * k
            blocked.append((0, y_ - s, W * k, y_ + s))
    return blocked


def element_keys(design: dict) -> list[str]:
    """Every element of a design, from the back to the front."""
    keys = ["d:%d" % i for i, it in enumerate(design["decor"]) if it.get("under")] + ["photo"]
    keys += ["d:%d" % i for i, it in enumerate(design["decor"]) if not it.get("under")]
    keys += ["t:%d" % i for i in range(len(design["texts"]))]
    return keys


def _fit_photo_for(design: dict, size: tuple[int, int], photo: Image.Image | None, edit: dict | None = None) -> Image.Image:
    """The photo cut to the design's photo window. edit (studio, one live photo): its "rotate"
    (degrees), "crop" ([x, y, w, h] of the turned photo) and colour "look"."""
    from . import imaging

    x0, y0, x1, y1 = photo_box_px(design, size)
    src = photo if photo is not None else sample_photo()
    win = (max(1, x1 - x0), max(1, y1 - y0))
    edit = edit or {}
    if photo is not None and (edit.get("rotate") or edit.get("crop") or edit.get("look")):
        rot = imaging.clean_rotate(edit.get("rotate"))
        before = src.size
        src = imaging.rotate_image(src, rot)
        turned = (before[0], before[1], rot) if rot and abs(rot / 90 - round(rot / 90)) > 1e-3 else None
        out = imaging.fit_photo(src, win, "center", edit.get("crop"), "#ffffff", turned)
        if edit.get("look"):
            out = imaging.adjust(out, edit["look"], ("studio", imaging.fingerprint_of(src), rot, tuple(edit.get("crop") or ()), round(win[0] / win[1], 3)))
        return out
    box = imaging.crop_box(src.width, src.height, win[0] / win[1], (0.5, 0.45))
    return src.crop(box).resize(win, Image.LANCZOS)


def preview_size(piece_in: tuple[float, float], max_px: int) -> tuple[int, int]:
    w_in, h_in = (float(v) for v in piece_in)
    s = max_px / max(w_in, h_in)
    return max(20, int(w_in * s)), max(20, int(h_in * s))


def part_png(design: dict, piece_in, photo: Image.Image | None = None, values: dict | None = None,
             max_px: int = 700, key: str = "photo", edit: dict | None = None) -> bytes:
    """One element alone on a see-through piece (PNG), for dragging it in the editor."""
    size = preview_size(piece_in, max_px)
    ph = _fit_photo_for(design, size, photo, edit) if key == "photo" else None
    out = render(design, ph, size, values or {}, preview=True, only=key)
    buf = io.BytesIO()
    out.save(buf, "PNG", compress_level=1)
    return buf.getvalue()


def element_boxes(design: dict, piece_in, values: dict | None = None, max_px: int = 360) -> dict:
    """Where each element is drawn ([x, y, w, h] as shares of the piece), for clicking and handles."""
    size = preview_size(piece_in, max_px)
    W, H = size
    out = {}
    ph = _fit_photo_for(design, size, None)
    for key in element_keys(design):
        if key == "photo":
            x, y, w, h = design["photo"]["box"]
            out[key] = [x, y, w, h]
            continue
        im = render(design, ph, size, values or {}, preview=True, only=key)
        bb = im.getchannel("A").getbbox()
        out[key] = [bb[0] / W, bb[1] / H, (bb[2] - bb[0]) / W, (bb[3] - bb[1]) / H] if bb else None
    return {"size": [W, H], "boxes": out, "order": element_keys(design)}


# ---------------------------------------------------------------------------
# previews
# ---------------------------------------------------------------------------
@functools.lru_cache(maxsize=1)
def sample_photo() -> Image.Image:
    """A friendly sunset picture for previews (no real people)."""
    W, H = 900, 900
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / H
        c = (int(250 - 60 * t), int(170 - 40 * t + 30 * t * t), int(120 + 60 * t))
        d.line([(0, y), (W, y)], fill=c)
    d.ellipse([W * 0.55, H * 0.28, W * 0.8, H * 0.53], fill=(255, 224, 160))
    d.polygon([(0, H * 0.62), (W * 0.25, H * 0.45), (W * 0.5, H * 0.6), (W * 0.75, H * 0.42), (W, H * 0.58), (W, H), (0, H)], fill=(122, 86, 120))
    d.polygon([(0, H * 0.75), (W * 0.35, H * 0.6), (W * 0.7, H * 0.78), (W, H * 0.66), (W, H), (0, H)], fill=(70, 50, 80))
    d.polygon(_heart_points(W * 0.3, H * 0.3, W * 0.14), fill=(232, 72, 85))
    d.line([(W * 0.3, H * 0.37), (W * 0.33, H * 0.55)], fill=(255, 255, 255), width=3)
    return im


_thumb_cache: dict[str, bytes] = {}


def preview_jpeg(design: dict, piece_in: tuple[float, float], photo: Image.Image | None = None,
                 values: dict | None = None, max_px: int = 600, quality: int = 85, skip: str | None = None,
                 edit: dict | None = None) -> bytes:
    """Small JPEG of the design on one piece (with the sample photo when none is given).
    skip leaves out one element (the one being dragged in the editor)."""

    size = preview_size(piece_in, max_px)
    ph = _fit_photo_for(design, size, photo, edit)
    out = render(design, ph, size, values or {}, preview=True, skip=skip)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def thumb(design_id: str, piece_in: tuple[float, float], max_px: int = 360) -> bytes | None:
    d = get_design(design_id)
    if not d:
        return None
    key = hashlib.sha1(json.dumps([d, list(piece_in), max_px], sort_keys=True).encode()).hexdigest()
    if key not in _thumb_cache:
        if len(_thumb_cache) > 300:
            _thumb_cache.clear()
        _thumb_cache[key] = preview_jpeg(d, piece_in, max_px=max_px)
    return _thumb_cache[key]


# ---------------------------------------------------------------------------
# bundled designs
# ---------------------------------------------------------------------------
def _t(**kw):
    base = {"id": "t1", "label": "Text", "content": "", "placeholder": "", "font": "Poppins-SemiBold.ttf",
            "size": 0.1, "color": "#222222", "box": [0.05, 0.82, 0.9, 0.14], "align": "center",
            "accent_font": "", "accent_color": "", "accent_scale": 1, "upper": False, "tracking": 0,
            "shadow": False, "editable": True, "rotate": 0}
    base.update(kw)
    return base


def _d(id, name, bg, photo, texts=(), decor=(), tags=()):
    ph = {"box": [0.06, 0.06, 0.88, 0.74], "radius": 0, "border": 0, "border_color": "#ffffff", "shadow": False, "shape": "rect"}
    ph.update(photo)
    b = {"color": "#ffffff", "color2": "", "texture": "", "image": ""}
    b.update(bg)
    return {"id": id, "name": name, "tags": list(tags), "bg": b, "photo": ph, "decor": list(decor),
            "texts": list(texts), "overlay": "", "customer": True}


BUILTIN: list[dict] = [
    _d("doodle-love", "Love doodles", {"color": "#ffffff"}, {"box": [0.12, 0.1, 0.76, 0.64], "radius": 0.01},
       texts=[_t(id="name", label="Name", content="{name}", placeholder="Kaviya", font="PermanentMarker.ttf",
                 size=0.12, color="#1d1d1f", box=[0.2, 0.79, 0.52, 0.15])],
       decor=[{"type": "doodles", "set": "love", "color": "#222222", "size": 0.09, "density": 0.9, "width": 0.0065},
              {"type": "heart", "x": 0.79, "y": 0.84, "size": 0.09, "color": "#1d1d1f", "outline": True, "width": 0.007, "rotate": 12},
              {"type": "line", "x": 0.5, "y": 0.935, "w": 0.3, "color": "#1d1d1f", "width": 0.006}],
       tags=["love", "name"]),
    _d("together-maroon", "Together (maroon)", {"color": "#4f1328"}, {"box": [0.2, 0.2, 0.6, 0.43], "radius": 0.01},
       texts=[_t(id="title", label="Title", content="Together", font="GreatVibes.ttf", size=0.17, color="#ffffff",
                 box=[0.1, 0.03, 0.8, 0.17], editable=True),
              _t(id="line2", label="Line 2", content="is my *favorite*", font="PlayfairDisplay-SemiBold.ttf", size=0.085,
                 color="#ffffff", box=[0.1, 0.65, 0.8, 0.1], accent_font="DancingScript-Bold.ttf", accent_color="#f2c14e",
                 accent_scale=1.25),
              _t(id="line3", label="Line 3", content="place to be.", font="PlayfairDisplay-SemiBold.ttf", size=0.08,
                 color="#ffffff", box=[0.1, 0.75, 0.8, 0.09])],
       decor=[{"type": "confetti", "colors": ["#f2c14e", "#c8323c", "#f2c14e", "#e0573f"], "size": 0.022, "density": 0.55, "hearts": True},
              {"type": "swirl", "x": 0.14, "y": 0.9, "size": 0.09, "color": "#f2c14e", "width": 0.007, "end": 0.95},
              {"type": "heart", "x": 0.15, "y": 0.7, "size": 0.06, "color": "#f2c14e"},
              {"type": "heart", "x": 0.86, "y": 0.72, "size": 0.06, "color": "#f2c14e"}],
       tags=["love", "couple"]),
    _d("together-forever", "Together forever (wave)", {"color": "#ffffff"}, {"box": [0, 0, 1, 1]},
       texts=[_t(id="title", label="Title", content="Together", font="GreatVibes.ttf", size=0.17, color="#ffffff",
                 box=[0.08, 0.74, 0.84, 0.15], shadow=True),
              _t(id="sub", label="Small line", content="— FOREVER —", font="Montserrat-SemiBold.ttf", size=0.05,
                 color="#ffffff", box=[0.2, 0.89, 0.6, 0.07], tracking=0.15)],
       decor=[{"type": "wave", "top": 0.76, "amp": 0.035, "color": "#d9a07e", "opacity": 0.88, "line": True, "color2": "#ffffff"},
              {"type": "heart", "x": 0.18, "y": 0.86, "size": 0.05, "color": "#f0627e"},
              {"type": "heart", "x": 0.84, "y": 0.79, "size": 0.065, "color": "#f0627e", "rotate": 15}],
       tags=["love", "couple", "full photo"]),
    _d("little-joy", "Little joy (baby)", {"color": "#ffffff"}, {"box": [0, 0, 1, 1]},
       texts=[_t(id="title", label="Title", content="Little", font="Lobster.ttf", size=0.1, color="#8c2433",
                 box=[0.3, 0.74, 0.4, 0.1]),
              _t(id="sub", label="Line 2", content="JOY", font="Fredoka-SemiBold.ttf", size=0.085, color="#3b2b2b",
                 box=[0.3, 0.84, 0.4, 0.09], tracking=0.08)],
       decor=[{"type": "cloud", "x": 0.5, "y": 0.86, "w": 0.52, "h": 0.17, "color": "#ffffff", "opacity": 0.96},
              {"type": "rainbow", "x": 0.8, "y": 0.92, "size": 0.09},
              {"type": "sparkle", "x": 0.22, "y": 0.78, "size": 0.05, "color": "#e0573f"},
              {"type": "sparkle", "x": 0.28, "y": 0.9, "size": 0.035, "color": "#8c2433"}],
       tags=["kids", "baby", "full photo"]),
    _d("wood-polaroid", "Wood polaroid", {"color": "#ead6b6", "texture": "wood"}, {"box": [0.08, 0.06, 0.84, 0.72], "radius": 0.025},
       texts=[_t(id="text", label="Your text", content="{name}", placeholder="YOUR CUSTOM TEXT HERE", font="AmaticSC-Bold.ttf",
                 size=0.1, color="#3a2a20", box=[0.07, 0.81, 0.62, 0.14], align="left", upper=True)],
       decor=[{"type": "heart", "x": 0.82, "y": 0.88, "size": 0.15, "color": "#e3171e"}],
       tags=["family", "name"]),
    _d("red-polaroid", "Red polaroid", {"color": "#d71f2c"}, {"box": [0.07, 0.06, 0.86, 0.76], "radius": 0.035},
       texts=[_t(id="text", label="Your text", content="{name}", placeholder="", font="Satisfy.ttf", size=0.09,
                 color="#ffffff", box=[0.25, 0.83, 0.68, 0.13], align="right")],
       decor=[{"type": "heart", "x": 0.15, "y": 0.9, "size": 0.12, "color": "#ffffff"}],
       tags=["love", "couple"]),
    _d("classic-white", "Classic white", {"color": "#ffffff"}, {"box": [0.06, 0.06, 0.88, 0.76]},
       texts=[_t(id="text", label="Your text", content="{name}", placeholder="Best day ever", font="Caveat-Bold.ttf",
                 size=0.11, color="#2b2b2b", box=[0.08, 0.83, 0.84, 0.14])],
       tags=["simple", "name"]),
    _d("black-polaroid", "Black polaroid", {"color": "#141414"}, {"box": [0.06, 0.06, 0.88, 0.76]},
       texts=[_t(id="text", label="Your text", content="{event}", placeholder="Memories", font="Pacifico.ttf",
                 size=0.09, color="#ffffff", box=[0.08, 0.83, 0.84, 0.14])],
       decor=[{"type": "sparkle", "x": 0.9, "y": 0.9, "size": 0.05, "color": "#f9c31b"}],
       tags=["simple"]),
    _d("birthday", "Happy birthday", {"color": "#ffe1ea", "color2": "#fff3c4"}, {"box": [0.1, 0.17, 0.8, 0.6], "radius": 0.03, "border": 0.02},
       texts=[_t(id="title", label="Title", content="Happy Birthday", font="Pacifico.ttf", size=0.1, color="#e0457b",
                 box=[0.06, 0.02, 0.88, 0.14]),
              _t(id="name", label="Name", content="{name}", placeholder="Aarav", font="Fredoka-SemiBold.ttf", size=0.09,
                 color="#5a3d8a", box=[0.1, 0.81, 0.8, 0.12])],
       decor=[{"type": "confetti", "colors": ["#e0457b", "#f9c31b", "#14a08d", "#a866d9", "#4aa3df"], "size": 0.028, "density": 1.2, "hearts": False},
              {"type": "sparkle", "x": 0.08, "y": 0.1, "size": 0.06, "color": "#f9c31b"},
              {"type": "sparkle", "x": 0.92, "y": 0.1, "size": 0.06, "color": "#f9c31b"}],
       tags=["birthday", "kids", "name"]),
    _d("wedding-gold", "Wedding gold", {"color": "#fbf6ec"}, {"box": [0.12, 0.1, 0.76, 0.62], "radius": 0.0},
       texts=[_t(id="title", label="Title", content="Mr & Mrs", font="GreatVibes.ttf", size=0.13, color="#b08a3e",
                 box=[0.1, 0.73, 0.8, 0.14]),
              _t(id="date", label="Date", content="{date}", font="Cinzel-SemiBold.ttf", size=0.05, color="#8a6d33",
                 box=[0.2, 0.87, 0.6, 0.07], tracking=0.1, upper=True)],
       decor=[{"type": "rect", "box": [0.04, 0.03, 0.92, 0.94], "color": "#c9a45c", "outline": True, "width": 0.006},
              {"type": "rect", "box": [0.06, 0.045, 0.88, 0.91], "color": "#c9a45c", "outline": True, "width": 0.003},
              {"type": "heart", "x": 0.5, "y": 0.06, "size": 0.05, "color": "#c9a45c"}],
       tags=["wedding", "couple"]),
    _d("best-friends", "Best friends", {"color": "#14a08d"}, {"box": [0.08, 0.07, 0.84, 0.7], "radius": 0.03, "border": 0.015},
       texts=[_t(id="title", label="Title", content="Best Friends", font="PermanentMarker.ttf", size=0.1, color="#ffffff",
                 box=[0.08, 0.8, 0.84, 0.15], rotate=-3)],
       decor=[{"type": "doodles", "set": "stars", "color": "#f9c31b", "size": 0.07, "density": 0.8, "width": 0.007}],
       tags=["friends"]),
    _d("memories-paper", "Made with love", {"color": "#f5efe3", "texture": "paper"}, {"box": [0.08, 0.07, 0.84, 0.7], "shadow": True},
       texts=[_t(id="text", label="Line 1", content="Made with love", font="Sacramento.ttf", size=0.12, color="#a2384d",
                 box=[0.08, 0.79, 0.84, 0.11]),
              _t(id="event", label="Line 2", content="{event}", font="Montserrat-SemiBold.ttf", size=0.04, color="#6b5b4b",
                 box=[0.15, 0.9, 0.7, 0.06], tracking=0.12, upper=True)],
       decor=[{"type": "doodles", "set": "flowers", "color": "#c98a8a", "size": 0.08, "density": 0.5, "width": 0.005}],
       tags=["event", "simple"]),
    _d("heart-window", "Heart window", {"color": "#fde7ee", "color2": "#f8c9d8"}, {"box": [0.12, 0.08, 0.76, 0.66], "shape": "heart"},
       texts=[_t(id="name", label="Names", content="{name}", placeholder="Ravi & Priya", font="DancingScript-Bold.ttf", size=0.11,
                 color="#b02a52", box=[0.06, 0.77, 0.88, 0.17])],
       decor=[{"type": "confetti", "colors": ["#ffffff", "#f06292"], "size": 0.03, "density": 0.9, "hearts": True}],
       tags=["love", "couple", "name"]),
]
