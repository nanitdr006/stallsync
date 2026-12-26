"""Ready-made sizes to start a new size from (like a design tool's size presets).

Every entry is a starting point: the dashboard fills the size editor with it and the
operator can change anything before saving. Sizes are in inches; white space around the
photo (frame_in) is [top, right, bottom, left]. "Polaroid style" means a white instant-photo
border with a wider strip below the photo (it is a description, not a product of that brand).
"""
from __future__ import annotations

MM = 1 / 25.4


def _mm(*v: float) -> list[float]:
    return [round(x * MM, 4) for x in v]


def _sheet(preset="A4", margin=0.2, gap=0.1, cut="edge", align="top", label=True, orientation="auto") -> dict:
    return {"preset": preset, "margin_in": margin, "gap_in": gap, "cut_marks": cut != "", "cut_style": cut or "edge",
            "align": align, "label": label, "orientation": orientation}


GROUPS = [
    ("magnet", "Magnets"),
    ("instant", "Polaroid style (instant photo)"),
    ("card", "Cards"),
    ("id", "ID & passport photos"),
    ("photo", "Photo prints"),
    ("other", "Strips, bookmarks & more"),
]

LIBRARY: list[dict] = [
    # ---- magnets ----
    {"id": "mag-2x2", "group": "magnet", "name": "Magnet 2 × 2 in", "size_in": [2, 2], "sheet": _sheet()},
    {"id": "mag-2.5x2.5", "group": "magnet", "name": "Magnet 2.5 × 2.5 in", "size_in": [2.5, 2.5], "sheet": _sheet()},
    {"id": "mag-2x3", "group": "magnet", "name": "Magnet 2 × 3 in", "size_in": [2, 3], "sheet": _sheet()},
    {"id": "mag-2.5x3.5", "group": "magnet", "name": "Magnet 2.5 × 3.5 in", "size_in": [2.5, 3.5], "sheet": _sheet()},
    {"id": "mag-3x3", "group": "magnet", "name": "Magnet 3 × 3 in", "size_in": [3, 3], "sheet": _sheet()},
    {"id": "mag-3x4", "group": "magnet", "name": "Magnet 3 × 4 in", "size_in": [3, 4], "sheet": _sheet()},
    {"id": "mag-polaroid", "group": "magnet", "name": "Polaroid-style magnet 2.5 × 3 in", "size_in": [2.5, 3],
     "frame_in": [0.14, 0.14, 0.58, 0.14], "sheet": _sheet(gap=0.12, cut="corners"),
     "note": "White border, wider at the bottom for a name or date"},
    {"id": "mag-polaroid-big", "group": "magnet", "name": "Polaroid-style magnet 3 × 3.5 in", "size_in": [3, 3.5],
     "frame_in": [0.16, 0.16, 0.62, 0.16], "sheet": _sheet(gap=0.12, cut="corners")},
    # ---- instant photo look ----
    {"id": "inst-classic", "group": "instant", "name": "Classic instant 3.5 × 4.2 in", "size_in": [3.5, 4.2],
     "frame_in": [0.2, 0.2, 0.9, 0.2], "sheet": _sheet(gap=0.12, cut="corners"),
     "note": "Square photo 3.1 × 3.1 in, wide white strip below"},
    {"id": "inst-mini", "group": "instant", "name": "Mini instant 54 × 86 mm", "size_in": _mm(54, 86),
     "frame_in": _mm(6.5, 4, 17.5, 4), "sheet": _sheet(gap=0.12, cut="corners"), "note": "Photo 46 × 62 mm"},
    {"id": "inst-square", "group": "instant", "name": "Square instant 72 × 86 mm", "size_in": _mm(72, 86),
     "frame_in": _mm(6.5, 5, 17.5, 5), "sheet": _sheet(gap=0.12, cut="corners"), "note": "Photo 62 × 62 mm"},
    {"id": "inst-wide", "group": "instant", "name": "Wide instant 108 × 86 mm", "size_in": _mm(108, 86),
     "frame_in": _mm(6.5, 4.5, 17.5, 4.5), "sheet": _sheet(gap=0.12, cut="corners"), "note": "Photo 99 × 62 mm"},
    {"id": "inst-4x5", "group": "instant", "name": "Big instant 4 × 5 in", "size_in": [4, 5],
     "frame_in": [0.25, 0.25, 1.0, 0.25], "sheet": _sheet(gap=0.12, cut="corners")},
    # ---- cards ----
    {"id": "card-visiting", "group": "card", "name": "Visiting card 3.5 × 2 in", "size_in": [3.5, 2],
     "sheet": _sheet(margin=0.3, gap=0.0, cut="edge"), "crop": "center", "note": "India / US size, 10 on A4"},
    {"id": "card-visiting-eu", "group": "card", "name": "Business card 85 × 55 mm", "size_in": _mm(85, 55),
     "sheet": _sheet(margin=0.3, gap=0.0, cut="edge"), "crop": "center"},
    {"id": "card-gift-tag", "group": "card", "name": "Gift tag 2 × 3.5 in", "size_in": [2, 3.5],
     "sheet": _sheet(gap=0.12, cut="corners"), "crop": "center"},
    {"id": "card-postcard", "group": "card", "name": "Postcard 6 × 4 in", "size_in": [6, 4],
     "sheet": _sheet(gap=0.12, cut="corners"), "crop": "center"},
    {"id": "card-greeting-a6", "group": "card", "name": "Greeting card A6 (105 × 148 mm)", "size_in": _mm(105, 148),
     "sheet": _sheet(margin=0.0, gap=0.0, cut="edge", label=False), "crop": "center", "note": "4 on A4"},
    {"id": "card-invite", "group": "card", "name": "Invitation 5 × 7 in", "size_in": [5, 7],
     "sheet": _sheet(gap=0.12, cut="corners"), "crop": "center"},
    # ---- ID photos ----
    {"id": "id-passport-in", "group": "id", "name": "Passport photo 35 × 45 mm", "size_in": _mm(35, 45),
     "sheet": _sheet(preset="4x6", margin=0.15, gap=0.08, cut="outline", label=False), "crop": "face_center",
     "note": "India, UK, Europe and many more; 8 on a 4 × 6 sheet"},
    {"id": "id-passport-us", "group": "id", "name": "Passport photo 2 × 2 in", "size_in": [2, 2],
     "sheet": _sheet(preset="4x6", margin=0.0, gap=0.0, cut="outline", label=False), "crop": "face_center",
     "note": "USA; 6 on a 4 × 6 sheet"},
    {"id": "id-stamp", "group": "id", "name": "Stamp size 20 × 25 mm", "size_in": _mm(20, 25),
     "sheet": _sheet(preset="4x6", margin=0.15, gap=0.06, cut="outline", label=False), "crop": "face_center"},
    {"id": "id-visa", "group": "id", "name": "Visa photo 51 × 51 mm", "size_in": _mm(51, 51),
     "sheet": _sheet(preset="4x6", margin=0.0, gap=0.0, cut="outline", label=False), "crop": "face_center"},
    # ---- photo prints ----
    {"id": "ph-4x6", "group": "photo", "name": "Photo 4 × 6 in", "size_in": [4, 6], "match_orientation": True,
     "sheet": _sheet(preset="4x6", margin=0.0, gap=0.0, cut="", label=False)},
    {"id": "ph-5x7", "group": "photo", "name": "Photo 5 × 7 in", "size_in": [5, 7], "match_orientation": True,
     "sheet": _sheet(preset="5x7", margin=0.0, gap=0.0, cut="", label=False)},
    {"id": "ph-wallet", "group": "photo", "name": "Wallet photo 2.5 × 3.5 in", "size_in": [2.5, 3.5],
     "sheet": _sheet(gap=0.08, cut="outline")},
    {"id": "ph-square-4", "group": "photo", "name": "Square photo 4 × 4 in", "size_in": [4, 4],
     "sheet": _sheet(gap=0.12, cut="corners")},
    {"id": "ph-4x5", "group": "photo", "name": "Portrait 4 × 5 in", "size_in": [4, 5],
     "sheet": _sheet(gap=0.12, cut="corners")},
    {"id": "ph-a5", "group": "photo", "name": "Photo A5 (148 × 210 mm)", "size_in": [5.83, 8.27], "match_orientation": True,
     "sheet": _sheet(preset="A5", margin=0.0, gap=0.0, cut="", label=False)},
    {"id": "ph-a4", "group": "photo", "name": "Photo A4 (210 × 297 mm)", "size_in": [8.27, 11.69], "match_orientation": True,
     "sheet": _sheet(preset="A4", margin=0.0, gap=0.0, cut="", label=False), "dpi": 250},
    # ---- other ----
    {"id": "oth-strip", "group": "other", "name": "Photo strip 2 × 6 in", "size_in": [2, 6],
     "sheet": _sheet(gap=0.12, cut="corners")},
    {"id": "oth-bookmark", "group": "other", "name": "Bookmark 2 × 7 in", "size_in": [2, 7],
     "sheet": _sheet(gap=0.12, cut="corners"), "crop": "center"},
    {"id": "oth-badge", "group": "other", "name": "Badge / button 2.25 in", "size_in": [2.25, 2.25],
     "sheet": _sheet(gap=0.12, cut="corners"), "note": "Use a design with a circle photo for round badges"},
    {"id": "oth-keychain", "group": "other", "name": "Keychain 1.5 × 2 in", "size_in": [1.5, 2],
     "sheet": _sheet(gap=0.1, cut="outline")},
    {"id": "oth-coaster", "group": "other", "name": "Coaster 3.5 × 3.5 in", "size_in": [3.5, 3.5],
     "sheet": _sheet(gap=0.12, cut="corners")},
]


def library() -> dict:
    return {"groups": [{"id": g, "name": n} for g, n in GROUPS], "sizes": LIBRARY}


def product_from(entry_id: str) -> dict | None:
    """A full product (ready for the size editor) made from a library entry."""
    e = next((x for x in LIBRARY if x["id"] == entry_id), None)
    if not e:
        return None
    sheet = dict(e.get("sheet") or {})
    p = {"label": e["name"], "size_in": list(e["size_in"]), "frame_in": list(e.get("frame_in") or [0, 0, 0, 0]),
         "kind": e["group"], "sheet": sheet, "crop": e.get("crop", "face_center"),
         "match_orientation": bool(e.get("match_orientation", False)), "dpi": int(e.get("dpi", 300))}
    if e["group"] == "instant" or sum(p["frame_in"]) > 0:
        # words in the white strip under the photo (off until switched on)
        p["text"] = {"enabled": False, "content": "{name}", "size_pt": 11, "color": "#333333", "in_frame": True,
                     "area": [0, 0.9, 1, 0.1]}
    return p
