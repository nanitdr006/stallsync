"""People in photos: background blur (an offline AI model finds the people) and skin brighten.

The built-in model (models/u2netp.onnx, 4.6 MB) works everywhere. The better one
(u2net_human_seg.onnx, 170 MB) is downloaded once into <data>/models and then used instead.
Both run on OpenCV, which the app already has: nothing here needs the internet at the stall.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
import urllib.request
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter

log = logging.getLogger("stallsync.portrait")

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    HAVE_CV2 = hasattr(cv2, "dnn")
except Exception:  # noqa: BLE001
    HAVE_CV2 = False

SMALL = "u2netp.onnx"
BEST = "u2net_human_seg.onnx"
BEST_SHA256 = "01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c"
BEST_BYTES = 175997641
BEST_URLS = ("https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx",)  # its public home
SIDE = 320  # the model looks at the photo at 320 x 320

_lock = threading.Lock()
_net = None
_net_file = ""
_masks: OrderedDict = OrderedDict()  # key -> 320x320 "L" mask
_MAX_MASKS = 200
_data_dir: Path | None = None
download = {"state": "idle", "done": 0, "total": BEST_BYTES, "error": ""}


def setup(data_dir: Path) -> None:
    global _data_dir
    _data_dir = Path(data_dir)


def models_dir() -> Path | None:
    return _data_dir / "models" if _data_dir else None


def _builtin() -> Path:
    from .config import resource_dir

    return resource_dir() / "models" / SMALL


def best_path() -> Path | None:
    d = models_dir()
    p = d / BEST if d else None
    return p if p and p.is_file() and p.stat().st_size > 1_000_000 else None


def model_file() -> Path | None:
    p = best_path()
    if p:
        return p
    b = _builtin()
    return b if b.is_file() else None


def info() -> dict:
    return {"available": HAVE_CV2 and model_file() is not None, "quality": "best" if best_path() else "standard",
            "folder": str(models_dir() or ""), "size_mb": round(BEST_BYTES / 1e6), **{"download": dict(download)}}


def _load():
    global _net, _net_file
    f = model_file()
    if not HAVE_CV2 or f is None:
        return None
    if _net is None or _net_file != str(f):
        t = time.time()
        _net = cv2.dnn.readNetFromONNX(str(f))
        _net_file = str(f)
        _masks.clear()
        log.info("person model %s loaded in %.1fs", f.name, time.time() - t)
    return _net


def fingerprint(im: Image.Image) -> str:
    """The same picture at any size gives the same key."""
    small = im.convert("RGB").resize((24, 24), Image.BILINEAR)
    return hashlib.md5(bytes(v >> 4 for v in small.tobytes())).hexdigest() + f"{im.width / im.height:.3f}"


def person_mask(im: Image.Image, key=None) -> Image.Image | None:
    """White where people are, black for the background, at the photo's size. None without the model."""
    k0 = key if key is not None else fingerprint(im)
    with _lock:
        net = _load()
        if net is None:
            return None
        k = (k0, _net_file)
        m = _masks.get(k)
        if m is None:
            x = np.asarray(im.convert("RGB").resize((SIDE, SIDE), Image.BILINEAR), np.float32) / 255.0
            x = (x - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
            net.setInput(x.transpose(2, 0, 1)[None].astype(np.float32))
            d = net.forward(net.getUnconnectedOutLayersNames()[0])[0, 0]
            d = (d - d.min()) / (float(d.max() - d.min()) + 1e-6)
            m = Image.fromarray((d * 255).astype(np.uint8), "L")
            m = ImageChops.lighter(m, _face_guard(im))  # faces always stay sharp
            _masks[k] = m
            while len(_masks) > _MAX_MASKS:
                _masks.popitem(last=False)
        else:
            _masks.move_to_end(k)
    big = m.resize(im.size, Image.BILINEAR)
    # firm up the edge a little, then soften it so hair does not look cut out
    big = big.point(lambda v: max(0, min(255, int((v - 60) * 1.6))))
    return big.filter(ImageFilter.GaussianBlur(max(1.0, max(im.size) / 400)))


def _face_guard(im: Image.Image) -> Image.Image:
    """White over each face with its hair and a little of the shoulders, on the 320 x 320 mask."""
    guard = Image.new("L", (SIDE, SIDE), 0)
    try:
        from . import imaging

        if not imaging.HAVE_CV2:
            return guard
        small = im.convert("L").copy()
        small.thumbnail((720, 720))
        cascade = getattr(imaging._local, "cascade", None) or cv2.CascadeClassifier(imaging._CASCADE_PATH)
        imaging._local.cascade = cascade
        faces = cascade.detectMultiScale(cv2.equalizeHist(np.asarray(small)), scaleFactor=1.1, minNeighbors=6, minSize=(24, 24))
        from PIL import ImageDraw

        dr = ImageDraw.Draw(guard)
        sx, sy = SIDE / small.width, SIDE / small.height
        for x, y, w, h in faces:
            cx, cy = (x + w / 2) * sx, (y + h / 2 - 0.12 * h) * sy
            dr.ellipse([cx - 0.85 * w * sx, cy - 1.0 * h * sy, cx + 0.85 * w * sx, cy + 1.05 * h * sy], fill=255)  # face + hair
            ny = (y + 1.55 * h) * sy
            dr.ellipse([cx - 1.25 * w * sx, ny - 0.45 * h * sy, cx + 1.25 * w * sx, ny + 0.75 * h * sy], fill=200)  # neck, shoulders
        return guard.filter(ImageFilter.GaussianBlur(4))
    except Exception:  # noqa: BLE001
        return guard


def blur_background(im: Image.Image, amount: float, key=None) -> Image.Image:
    """amount 0..100: how strongly the background is blurred, like a camera with a wide-open lens."""
    amount = max(0.0, min(100.0, float(amount or 0)))
    if amount <= 0:
        return im
    mask = person_mask(im, key)
    if mask is None:
        return im
    radius = max(1.0, amount / 100 * max(im.size) / 28)
    soft = im.filter(ImageFilter.GaussianBlur(radius))
    return Image.composite(im, soft, mask)


def brighten_skin(im: Image.Image, amount: float) -> Image.Image:
    """amount 0..100: lifts faces and skin (a little of the rest too), gently, keeping colours natural."""
    amount = max(0.0, min(100.0, float(amount or 0)))
    if amount <= 0:
        return im
    s = amount / 100
    rgb = im.convert("RGB")
    y, cb, cr = rgb.convert("YCbCr").split()
    # skin colours sit in a narrow band of Cr/Cb whatever the skin tone
    skin = ImageChops.multiply(
        ImageChops.multiply(cr.point(lambda v: 255 if 130 <= v <= 180 else 0), cb.point(lambda v: 255 if 75 <= v <= 135 else 0)),
        y.point(lambda v: 255 if 15 <= v <= 245 else 0))
    skin = skin.filter(ImageFilter.GaussianBlur(max(2.0, min(im.size) / 30)))
    # 35% everywhere, 100% on skin, then by the amount
    blend = skin.point(lambda v: int((0.35 + 0.65 * v / 255) * s * 255))
    g = 1.0 - 0.42 * s
    lut = [min(255, int(((i / 255) ** g) * 255)) for i in range(256)]
    lifted = rgb.point(lut * 3)
    r, gr, b = lifted.split()
    r = r.point(lambda v: min(255, int(v * (1 + 0.04 * s))))
    gr = gr.point(lambda v: min(255, int(v * (1 + 0.02 * s))))
    lifted = Image.merge("RGB", (r, gr, b))
    return Image.composite(lifted, rgb, blend)


def start_download() -> dict:
    """Fetch the better model once (at home, on Wi-Fi). Checked by its SHA-256 before it is used."""
    d = models_dir()
    if d is None:
        raise RuntimeError("no data folder")
    if download["state"] == "downloading":
        return dict(download)
    download.update(state="downloading", done=0, error="")
    threading.Thread(target=_download, args=(d,), daemon=True, name="model-download").start()
    return dict(download)


def _download(d: Path) -> None:
    d.mkdir(parents=True, exist_ok=True)
    part = d / (BEST + ".part")
    err = ""
    for url in BEST_URLS:
        try:
            h = hashlib.sha256()
            req = urllib.request.Request(url, headers={"User-Agent": "DearMoments"})
            with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
                download["total"] = int(r.headers.get("Content-Length") or BEST_BYTES)
                download["done"] = 0
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    download["done"] += len(chunk)
            if h.hexdigest() != BEST_SHA256:
                raise ValueError("the downloaded file is damaged")
            part.replace(d / BEST)
            with _lock:
                _masks.clear()
            download.update(state="done", error="")
            log.info("better person model downloaded from %s", url)
            return
        except Exception as e:  # noqa: BLE001
            err = str(e)
            log.warning("model download from %s failed: %s", url, e)
            part.unlink(missing_ok=True)
    download.update(state="error", error="Could not download. Check the internet and try again." + (f" ({err})" if err else ""))


def remove_best() -> None:
    p = best_path()
    if p:
        p.unlink(missing_ok=True)
    with _lock:
        _masks.clear()
    download.update(state="idle", done=0, error="")
