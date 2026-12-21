"""The StallSync app icon, drawn in code (tray icon, favicon, installer .ico)."""
from __future__ import annotations

import functools
import io

from PIL import Image, ImageDraw


@functools.lru_cache(maxsize=8)
def make_icon(size: int = 256) -> Image.Image:
    s = size * 4  # draw big, shrink for smooth edges
    grad = Image.new("RGB", (s, s))
    d = ImageDraw.Draw(grad)
    a, b = (124, 58, 237), (236, 72, 153)  # violet -> pink
    for y in range(s):
        t = y / s
        d.line([(0, y), (s, y)], fill=tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3)))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=s // 4.5, fill=255)
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    # camera body + lens + flash bump
    bx0, by0, bx1, by1 = s * 0.18, s * 0.33, s * 0.82, s * 0.76
    d.rounded_rectangle([s * 0.36, s * 0.24, s * 0.56, s * 0.36], radius=s * 0.03, fill=white)
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=s * 0.08, fill=white)
    cx, cy, r = s * 0.5, s * 0.545, s * 0.15
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(124, 58, 237, 255))
    r2 = r * 0.55
    d.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=white)
    d.ellipse([s * 0.7, s * 0.39, s * 0.76, s * 0.45], fill=(236, 72, 153, 255))
    return img.resize((size, size), Image.LANCZOS)


def png_bytes(size: int = 64) -> bytes:
    buf = io.BytesIO()
    make_icon(size).save(buf, "PNG")
    return buf.getvalue()


def save_ico(path: str) -> None:
    make_icon(256).save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
