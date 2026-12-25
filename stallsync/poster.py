"""A printable table poster: join the stall Wi-Fi, scan, send your photos."""
from __future__ import annotations

import qrcode
from PIL import Image, ImageDraw

from . import designs

PLUM, CORAL, TEAL, CREAM = (59, 12, 46), (242, 90, 76), (20, 160, 141), (255, 248, 240)


def _qr(text: str, px: int) -> Image.Image:
    q = qrcode.QRCode(border=1, error_correction=qrcode.constants.ERROR_CORRECT_M)
    q.add_data(text)
    q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("RGB").resize((px, px), Image.NEAREST)


def _center(d: ImageDraw.ImageDraw, W: int, y: float, text: str, font, fill) -> float:
    l, t, r, b = d.textbbox((0, 0), text, font=font)
    d.text(((W - (r - l)) / 2 - l, y - t), text, font=font, fill=fill)
    return y + (b - t)


def render(customer_url: str, wifi: tuple[str, str] | None, title: str = "", event: str = "",
           prices: list[tuple[str, str]] | None = None, dpi: int = 150, internet: bool = False) -> Image.Image:
    """A4 portrait poster. wifi = (name, password) or None."""
    W, H = int(8.27 * dpi), int(11.69 * dpi)
    im = Image.new("RGB", (W, H), CREAM)
    d = ImageDraw.Draw(im)
    u = W / 100  # 1% of the width
    f = lambda name, k: designs.get_font(name, int(u * k))  # noqa: E731
    logo = designs.load_asset("b:logo.png")
    y = 4 * u
    if logo is not None:
        lw = int(W * 0.46)
        lh = int(logo.height * lw / logo.width)
        im.paste(logo.resize((lw, lh), Image.LANCZOS), ((W - lw) // 2, int(y)), logo.resize((lw, lh), Image.LANCZOS))
        y += lh + 2 * u
    y = _center(d, W, y, title or "Turn your photos into magnets!", f("Fredoka-SemiBold.ttf", 6.2), PLUM) + 1.4 * u
    if event:
        y = _center(d, W, y, event, f("Poppins-SemiBold.ttf", 3), CORAL) + 1.5 * u
    y += 2 * u
    steps = []
    if wifi and wifi[0]:
        name, pw = wifi
        esc = lambda s: "".join("\\" + c if c in '\\;,:"' else c for c in s)  # noqa: E731
        steps.append(("1", "Join our Wi-Fi", f"WIFI:T:{'WPA' if pw else 'nopass'};S:{esc(name)};P:{esc(pw)};;",
                      [f"Wi-Fi: {name}"] + ([f"Password: {pw}"] if pw else [])))
    short = customer_url.replace("https://", "").replace("http://", "")
    lines = ["Choose photos from your gallery,", "pick a size and design, then Send."]
    if internet:
        lines.append("Works on mobile data or any Wi-Fi.")
    steps.append((str(len(steps) + 1), "Scan and send your photos", customer_url, lines + [short]))
    qr_px = int(W * (0.36 if len(steps) == 2 else 0.5))
    col_w = W / len(steps)
    top = y
    for i, (num, head, data, lines) in enumerate(steps):
        cx = col_w * i + col_w / 2
        r = 4.2 * u
        d.ellipse([cx - r, top, cx + r, top + 2 * r], fill=CORAL)
        l, t, rr, b = d.textbbox((0, 0), num, font=f("Fredoka-SemiBold.ttf", 5))
        d.text((cx - (rr - l) / 2 - l, top + r - (b - t) / 2 - t), num, font=f("Fredoka-SemiBold.ttf", 5), fill="white")
        yy = top + 2 * r + 2 * u
        top_q = None
        hf = f("Fredoka-SemiBold.ttf", 3.6 if len(steps) == 2 else 4.4)
        l, t, rr, b = d.textbbox((0, 0), head, font=hf)
        d.text((cx - (rr - l) / 2 - l, yy - t), head, font=hf, fill=PLUM)
        yy += (b - t) + 2.5 * u
        q = _qr(data, qr_px)
        card = 2 * u
        d.rounded_rectangle([cx - qr_px / 2 - card, yy - card, cx + qr_px / 2 + card, yy + qr_px + card], radius=3 * u, fill="white",
                            outline=TEAL, width=max(2, int(u * 0.5)))
        im.paste(q, (int(cx - qr_px / 2), int(yy)))
        yy += qr_px + card + 2.5 * u
        for ln in lines:
            lf = f("Poppins-SemiBold.ttf", 2.3)
            l, t, rr, b = d.textbbox((0, 0), ln, font=lf)
            d.text((cx - (rr - l) / 2 - l, yy - t), ln, font=lf, fill=PLUM)
            yy += (b - t) + 1.3 * u
        y = max(y, yy)
    y += 3 * u
    if prices:
        y = _center(d, W, y, "Prices", f("Fredoka-SemiBold.ttf", 4), CORAL) + 1.5 * u
        for label, price in prices[:6]:
            y = _center(d, W, y, f"{label}  ·  {price}", f("Poppins-SemiBold.ttf", 2.8), PLUM) + 1.2 * u
    foot = "Your photos stay on this stall's laptop. No internet needed."
    _center(d, W, H - 6 * u, foot, f("Poppins-SemiBold.ttf", 2), (120, 100, 110))
    d.rectangle([0, H - 2 * u, W, H], fill=CORAL)
    return im
