"""The Dear Moments app icon (tray icon, favicon, installer .ico), from web/brand/mark.png."""
from __future__ import annotations

import functools
import io

from PIL import Image, ImageDraw

from .config import resource_dir


@functools.lru_cache(maxsize=8)
def make_icon(size: int = 256) -> Image.Image:
    path = resource_dir() / "web" / "brand" / "mark.png"
    try:
        mark = Image.open(path).convert("RGBA")
        mark.load()
        return mark.resize((size, size), Image.LANCZOS)
    except OSError:  # brand file missing: plain coral square with a heart
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, size - 1, size - 1], radius=size // 5, fill=(242, 90, 76, 255))
        r = size * 0.18
        d.ellipse([size * 0.3 - r, size * 0.42 - r, size * 0.3 + r, size * 0.42 + r], fill="white")
        d.ellipse([size * 0.7 - r, size * 0.42 - r, size * 0.7 + r, size * 0.42 + r], fill="white")
        d.polygon([(size * 0.14, size * 0.47), (size * 0.86, size * 0.47), (size * 0.5, size * 0.84)], fill="white")
        return img


def png_bytes(size: int = 64) -> bytes:
    buf = io.BytesIO()
    make_icon(size).save(buf, "PNG")
    return buf.getvalue()


def save_ico(path: str) -> None:
    make_icon(256).save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
