"""Sheets as PDF files: the printed JPEG goes inside unchanged (no second compression),
on a page of the sheet's real size (A4, A3, 4x6...)."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from .imaging import PRINT_JPEG_QUALITY, replace_file


def _jpeg_info(data: bytes) -> tuple[int, int, str, tuple[float, float] | None]:
    with Image.open(io.BytesIO(data)) as im:
        if im.format != "JPEG":
            raise ValueError("not a JPEG")
        dpi = im.info.get("dpi")
        return im.width, im.height, im.mode, (float(dpi[0]), float(dpi[1])) if dpi and dpi[0] else None


def jpeg_to_pdf(data: bytes, dpi: float | None = None, title: str = "Dear Moments sheet") -> bytes:
    """One-page PDF holding the JPEG bytes as they are, page size = pixels / dpi."""
    w, h, mode, file_dpi = _jpeg_info(data)
    dx = dy = float(dpi or 0)
    if not dx:
        dx, dy = file_dpi or (300.0, 300.0)
    space = {"L": "/DeviceGray", "CMYK": "/DeviceCMYK"}.get(mode, "/DeviceRGB")
    decode = " /Decode [1 0 1 0 1 0 1 0]" if mode == "CMYK" else ""  # Adobe CMYK JPEGs are inverted
    pw, ph = w / dx * 72.0, h / dy * 72.0
    content = f"q {pw:.4f} 0 0 {ph:.4f} 0 0 cm /Im0 Do Q".encode()
    safe = title.replace("\\", "").replace("(", "").replace(")", "")[:120]
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.4f} {ph:.4f}] "
         f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>").encode(),
        (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace {space} "
         f"/BitsPerComponent 8 /Filter /DCTDecode{decode} /Length {len(data)} >>\nstream\n").encode()
        + data + b"\nendstream",
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
        f"<< /Title ({safe}) /Producer (Dear Moments) >>".encode(),
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info {len(objs)} 0 R >>\n"
              f"startxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def image_to_pdf(img: Image.Image, dpi: float, title: str = "Dear Moments sheet") -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=PRINT_JPEG_QUALITY, subsampling=0, dpi=(dpi, dpi))
    return jpeg_to_pdf(buf.getvalue(), dpi, title)


def write_pdf_for(jpg: Path, dpi: float | None = None, title: str = "Dear Moments sheet") -> Path:
    """sheet_00012.jpg -> sheet_00012.pdf next to it (written safely)."""
    pdf = jpg.with_suffix(".pdf")
    tmp = pdf.with_name(pdf.name + ".tmp")
    tmp.write_bytes(jpeg_to_pdf(jpg.read_bytes(), dpi, title))
    replace_file(tmp, pdf)
    return pdf
