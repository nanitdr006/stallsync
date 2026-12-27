"""3.8: reliable printing, crop with turn, pieces placed by hand, reprint, border lines,
editing / deleting events, live photos in the design studio, the demo tour."""
import re
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from stallsync import imaging
from stallsync.config import normalize_product, product_problems
from stallsync.server import create_app
from test_phase2 import make_hub
from test_stallsync import jpeg_bytes, wait_for

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.fixture
def ahub(tmp_path):
    h = make_hub(tmp_path, mode="approve", batch_timer=False, auto_print_full=False)
    yield h
    h.stop()


def gradient_jpeg(w=1200, h=900) -> bytes:
    import io

    # dark on the left, bright on the right
    im = Image.linear_gradient("L").transpose(Image.Transpose.ROTATE_90).resize((w, h)).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def add_ready(c, h, n=3, data=None):
    ids = []
    for i in range(n):
        r = c.post("/api/upload", files=[("files", (f"{i}.jpg", data or jpeg_bytes(1200, 900, color=(i * 70, 40, 40)), "image/jpeg"))])
        ids.append(r.json()["results"][0]["id"])
    wait_for(lambda: all(h.db.photo(i)["status"] == "ready" for i in ids))
    return ids


# ---- printing ----------------------------------------------------------------
def test_sleeping_printer_still_gets_the_sheet(ahub, monkeypatch):
    """Windows often says "Offline" for a printer that is only asleep: with one printer the
    sheet must still be sent (it prints when the printer wakes), never wait for a Resume."""
    backend = ahub.queue.backend()
    sent = []
    monkeypatch.setattr(backend, "status", lambda name: (False, "HP: Offline"))
    monkeypatch.setattr(backend, "print_image", lambda *a, **k: sent.append(a[1]))
    with TestClient(create_app(ahub)) as c:
        ids = add_ready(c, ahub, 1)
        c.post(f"/api/photos/{ids[0]}/print", json={"copies": 1})
        key = ahub.queue.state()["buckets"][0]["product"]
        c.post("/api/queue/flush", json={"product": key})
        wait_for(lambda: ahub.db.jobs() and ahub.db.jobs()[0]["status"] == "done")
    assert sent and not ahub.queue.printers[""].paused


def test_print_button_resumes_a_paused_queue(ahub):
    with TestClient(create_app(ahub)) as c:
        ids = add_ready(c, ahub, 1)
        c.post(f"/api/photos/{ids[0]}/print", json={"copies": 1})
        ahub.queue.pause()
        key = ahub.queue.state()["buckets"][0]["product"]
        q = c.post("/api/queue/flush", json={"product": key}).json()
        assert q["paused"] is False
        wait_for(lambda: ahub.db.jobs() and ahub.db.jobs()[0]["status"] == "done")


def test_a_hung_driver_does_not_block_later_sheets(ahub, monkeypatch):
    ahub.cfg.update({"print": {"send_timeout_sec": 1, "send_tries": 1}})
    backend = ahub.queue.backend()
    gate = threading.Event()
    calls = {"n": 0}

    def hang_once(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            gate.wait(10)  # the first sheet hangs in the driver

    monkeypatch.setattr(backend, "print_image", hang_once)
    try:
        with TestClient(create_app(ahub)) as c:
            ids = add_ready(c, ahub, 2)
            key = None
            for pid in ids:
                c.post(f"/api/photos/{pid}/print", json={"copies": 1})
                key = ahub.queue.state()["buckets"][0]["product"]
                c.post("/api/queue/flush", json={"product": key})
            wait_for(lambda: sorted(j["status"] for j in ahub.db.jobs()) == ["done", "error"], timeout=20)
            failed = [j for j in ahub.db.jobs() if j["status"] == "error"][0]
            assert "did not take the sheet" in failed["error"]
    finally:
        gate.set()


# ---- crop with a turn -----------------------------------------------------------
def test_turned_photo_with_crop_and_auto_crop(tmp_path):
    src = tmp_path / "p.jpg"
    src.write_bytes(gradient_jpeg(1200, 800))
    prod = normalize_product({"size_in": [2, 2], "dpi": 100})
    plain = imaging.process_photo(src, prod, {}, {}, tmp_path)
    quarter = imaging.process_photo(src, prod, {}, {}, tmp_path, rotate=90)
    assert plain.size == quarter.size == (200, 200)
    # a left-to-right gradient turned 90° runs top to bottom
    assert abs(quarter.getpixel((10, 100))[0] - quarter.getpixel((190, 100))[0]) < 25
    assert abs(quarter.getpixel((100, 10))[0] - quarter.getpixel((100, 190))[0]) > 100
    # a slight turn with auto crop shows no white corners
    tilt = imaging.process_photo(src, prod, {}, {}, tmp_path, rotate=17)
    for xy in ((1, 1), (198, 1), (1, 198), (198, 198)):
        assert tilt.getpixel(xy) != (255, 255, 255)
    # a manual crop is a part of the turned photo
    part = imaging.process_photo(src, prod, {}, {}, tmp_path, manual_crop=[0.0, 0.0, 0.4, 0.4], rotate=180)
    assert part.getpixel((100, 100))[0] > 180  # turned 180°: the bright right side is now on the left
    assert imaging.clean_rotate(370) == 10 and imaging.clean_rotate("x") == 0 and imaging.clean_rotate(-190) == 170


def test_rotate_is_saved_and_previewed(ahub):
    with TestClient(create_app(ahub)) as c:
        ids = add_ready(c, ahub, 1, data=gradient_jpeg())
        a = c.get(f"/api/photos/{ids[0]}/look.jpg?rotate=0&crop=auto").content
        b = c.get(f"/api/photos/{ids[0]}/look.jpg?rotate=90&crop=auto").content
        assert a != b
        assert c.get(f"/api/photos/{ids[0]}/look.jpg?rotate=abc").status_code == 400
        r = c.post("/api/photos/adjust", json={"ids": ids, "adjust": None, "crop": [0.1, 0.1, 0.5, 0.5], "rotate": 33})
        assert r.status_code == 200 and ahub.db.photo(ids[0])["rotate"] == 33


# ---- pieces placed by hand -------------------------------------------------------
def test_move_and_nudge_pieces_then_print_where_they_were_put(ahub):
    with TestClient(create_app(ahub)) as c:
        ids = add_ready(c, ahub, 3)
        ahub.cfg.update({"active_product": "magnet_2x2_a4"})
        for pid in ids:
            c.post(f"/api/photos/{pid}/product", json={"product": "magnet_2x2_a4"})
        wait_for(lambda: all(ahub.db.photo(i)["status"] == "ready" for i in ids))
        for pid in ids:
            c.post(f"/api/photos/{pid}/print", json={"copies": 1})
        key = "magnet_2x2_a4"
        q = c.post("/api/sheet/move", json={"product": key, "sheet": 0, "slot": 2, "x": 4, "y": 7}).json()
        sh = [b for b in q["buckets"] if b["product"] == key][0]["plan"][0]
        assert sh["custom"] and sh["boxes"][2][:2] == [4, 7] and not sh["overlap"]
        # off the paper is not allowed: it stops at the edge
        q = c.post("/api/sheet/move", json={"product": key, "sheet": 0, "slot": 2, "x": 99, "y": -5}).json()
        W = 8.27
        box = [b for b in q["buckets"] if b["product"] == key][0]["plan"][0]["boxes"][2]
        assert abs(box[0] - (W - 2)) < 1e-3 and box[1] == 0
        # on top of another piece: flagged
        q = c.post("/api/sheet/move", json={"product": key, "sheet": 0, "slot": 2, "x": 0.5, "y": 0.5}).json()
        assert [b for b in q["buckets"] if b["product"] == key][0]["plan"][0]["overlap"]
        # arrows with nothing picked move every piece together
        c.post("/api/sheet/move", json={"product": key, "sheet": 0, "slot": 2, "x": 4, "y": 7})
        before = [b for b in ahub.queue.state()["buckets"] if b["product"] == key][0]["plan"][0]["boxes"]
        q = c.post("/api/sheet/nudge", json={"product": key, "sheet": 0, "dx": 0.5, "dy": 1}).json()
        after = [b for b in q["buckets"] if b["product"] == key][0]["plan"][0]["boxes"]
        assert all(abs(a[0] - b[0] - 0.5) < 1e-6 and abs(a[1] - b[1] - 1) < 1e-6 for a, b in zip(after, before))
        assert c.get(f"/api/sheet/preview.jpg?product={key}&sheet=0").status_code == 200
        c.post("/api/queue/flush", json={"product": key, "sheet": 0})
        wait_for(lambda: ahub.db.jobs() and ahub.db.jobs()[0]["status"] == "done")
        job = ahub.db.jobs()[0]
        assert job["boxes"] == after and not ahub.queue.custom.get(key)
        # the printed sheet has the moved piece where it was put (4.5 in, 8 in from the top left)
        sheet = Image.open(job["sheet_path"])
        dpi = sheet.info.get("dpi", (300, 300))[0]
        x, y = int((after[2][0] + 1) * dpi), int((after[2][1] + 1) * dpi)
        assert sheet.getpixel((x, y)) != (255, 255, 255)
        # back to normal
        c.post("/api/sheet/reset_places", json={"product": key})


# ---- reprint ---------------------------------------------------------------------
def test_reprint_is_the_same_sheet_and_not_sold_twice(ahub):
    with TestClient(create_app(ahub)) as c:
        ids = add_ready(c, ahub, 2)
        for pid in ids:
            c.post(f"/api/photos/{pid}/print", json={"copies": 1})
        key = ahub.queue.state()["buckets"][0]["product"]
        c.post("/api/queue/flush", json={"product": key})
        wait_for(lambda: ahub.db.jobs() and ahub.db.jobs()[0]["status"] == "done")
        first = ahub.db.jobs()[0]
        sold = c.get("/api/report").json()
        r = c.post(f"/api/jobs/{first['id']}/reprint").json()
        wait_for(lambda: ahub.db.job(r["id"])["status"] == "done")
        again = ahub.db.job(r["id"])
        assert again["reprint_of"] == first["id"] and again["photo_ids"] == first["photo_ids"]
        assert [ahub.db.photo(i)["prints"] for i in ids] == [1, 1]
        now = c.get("/api/report").json()
        assert (now["sheets"], now["photos_printed"]) == (sold["sheets"], sold["photos_printed"])
        assert c.post("/api/jobs/9999/reprint").status_code == 404


# ---- border lines ------------------------------------------------------------------
def test_border_line_on_chosen_sides_at_chosen_distance(tmp_path):
    piece = tmp_path / "p.jpg"
    Image.new("RGB", (600, 600), (20, 120, 200)).save(piece)
    prod = normalize_product({"size_in": [2, 2], "dpi": 100,
                              "sheet": {"preset": "A6", "margin_in": 0.3, "gap_in": 0.3, "cut_marks": False},
                              "cut_border": {"enabled": True, "sides": [True, False, True, True],
                                             "offset_in": [0.1, 0, 0.05, 0], "width_mm": 0.5,
                                             "color": "#ff0000", "style": "solid"}})
    assert not product_problems(prod)
    sheet = imaging.compose_sheet([piece], prod)
    _, boxes = imaging.piece_boxes(prod, 1)
    x, y, w, h = (round(v * 100) for v in boxes[0])
    red = (255, 0, 0)

    def near(xy_list):  # within 2 px (0.02 in) of where it should be
        return any(sheet.getpixel(p) == red for p in xy_list)

    assert near([(x + 50, y - 10 + d) for d in range(-3, 3)])  # top, 0.1 in above the piece
    assert near([(x + 50, y + h + 5 + d) for d in range(-2, 4)])  # bottom, 0.05 in below
    assert near([(x + d, y + 50) for d in range(-3, 2)])  # left, on the edge
    assert not near([(x + w + d, y + 50) for d in range(0, 12)])  # right is off
    assert not near([(x + 50, y + 20 + d) for d in range(0, 150)])  # nothing on the photo itself
    bad = normalize_product({"size_in": [2, 2], "cut_border": {"enabled": True, "offset_in": [5, 0, 0, 0]}})
    assert any("border line" in p for p in product_problems(bad))


# ---- events ------------------------------------------------------------------------
def test_edit_and_delete_events(tmp_path):
    h = make_hub(tmp_path)
    try:
        with TestClient(create_app(h)) as c:
            first = c.get("/api/events").json()["current"]
            r = c.post("/api/events/edit", json={"folder": first, "name": "Mehta wedding", "date_text": "12 Jan"})
            assert r.status_code == 200 and h.cfg.get("event.name") == "Mehta wedding" and h.cfg.get("event.date_text") == "12 Jan"
            assert c.post("/api/events/delete", json={"folder": first, "confirm": "DELETE"}).status_code == 409  # open now
            c.post("/api/events", json={"name": "Second"})
            evs = {e["folder"]: e for e in c.get("/api/events").json()["events"]}
            assert evs[first]["name"] == "Mehta wedding" and evs[first]["date_text"] == "12 Jan"
            assert h.cfg.get("event.date_text") == ""  # the new event has its own date
            assert c.post("/api/events/edit", json={"folder": first, "name": "Mehta & Rao"}).status_code == 200
            assert {e["folder"]: e for e in c.get("/api/events").json()["events"]}[first]["name"] == "Mehta & Rao"
            assert c.post("/api/events/delete", json={"folder": first}).status_code == 400  # not confirmed
            assert c.post("/api/events/delete", json={"folder": "../x", "confirm": "DELETE"}).status_code == 404
            assert c.post("/api/events/delete", json={"folder": first, "confirm": "DELETE"}).status_code == 200
            assert first not in {e["folder"] for e in c.get("/api/events").json()["events"]}
    finally:
        h.stop()


# ---- live photo in the studio ---------------------------------------------------------
def test_photo_edited_in_the_studio_gets_its_own_hidden_design(ahub):
    with TestClient(create_app(ahub)) as c:
        ids = add_ready(c, ahub, 1, data=gradient_jpeg())
        pid = ids[0]
        design = {"name": "x", "bg": {"color": "#fff3c4"}, "photo": {"box": [0.1, 0.1, 0.8, 0.7]},
                  "texts": [{"content": "Happy Birthday", "box": [0.05, 0.82, 0.9, 0.14]}], "decor": []}
        body = {"design": design, "photo_id": pid, "rotate": 90, "crop": [0.1, 0.1, 0.6, 0.5],
                "adjust": {"preset": "warm"}, "max_px": 300}
        plain = c.post("/api/designs/preview.jpg", json={"design": design, "photo_id": pid, "max_px": 300}).content
        edited = c.post("/api/designs/preview.jpg", json=body).content
        assert plain != edited
        assert c.post("/api/designs/preview.jpg", json={**body, "crop": [0, 0, 2, 1]}).status_code == 400
        r = c.post(f"/api/photos/{pid}/studio", json={**body, "print_copies": 1}).json()
        p = ahub.db.photo(pid)
        assert p["design"] == r["design"] and r["design"].startswith("ph-") and p["rotate"] == 90
        assert p["crop"] == [0.1, 0.1, 0.6, 0.5] and p["adjust"]["preset"] == "warm"
        cat = c.get("/api/designs").json()["designs"]
        mine = [d for d in cat if d["id"] == r["design"]][0]
        assert mine["hidden"] and not mine["customer"]
        assert r["design"] not in {d["id"] for d in c.get("/api/customer/config").json().get("designs", [])}
        wait_for(lambda: ahub.db.photo(pid)["status"] == "queued")  # Done & add to sheet


# ---- dashboard ---------------------------------------------------------------------------
def test_tour_and_new_controls_are_on_the_page():
    html = (WEB / "dashboard.html").read_text(encoding="utf-8")
    tour = (WEB / "tour.js").read_text(encoding="utf-8")
    for needle in ('id="tourBtn"', 'id="navTour"', "/static/tour.js", 'id="cropRot"', 'id="p_bl_on"',
                   'id="deDone"', 'id="deDoneSheet"', 'id="dzPhotos"', 'id="edStudio"', 'data-rail="photo"'):
        assert needle in html, needle
    assert html.index("/static/studio.js") < html.index("/static/tour.js")
    assert tour.lstrip().startswith("/*") and "(() => {" in tour  # one closed scope: no names leak
    # every page the tour visits exists
    for page in set(re.findall(r'page: "(\w+)"', tour)):
        assert f'id="page-{page}"' in html, page
    js = (WEB / "dashboard.js").read_text(encoding="utf-8")
    assert "Place</span>" not in js  # the Top / Middle / Bottom buttons on sheet cards became arrows
    assert 'data-move="left"' in js and "/api/sheet/move" in js and "reprint" in js


# ---- 3.8.1: the border line replaces the cutting marks; every size has its own tab ----------
def _grey_near_corner(sheet, box, dpi):
    """Any corner mark just outside the top-left corner of a piece?"""
    x, y = round(box[0] * dpi), round(box[1] * dpi)
    return any(sheet.getpixel((x - d, y - 1))[0] < 200 for d in range(3, 25)) or \
        any(sheet.getpixel((x - 1, y - d))[0] < 200 for d in range(3, 25))


def test_border_line_turns_off_corner_marks_unless_kept(tmp_path):
    piece = tmp_path / "p.jpg"
    Image.new("RGB", (300, 300), (20, 120, 200)).save(piece)
    base = {"size_in": [2, 2], "dpi": 100,
            "sheet": {"preset": "A6", "margin_in": 0.3, "gap_in": 0.5, "cut_marks": True, "cut_style": "corners"}}
    marks = normalize_product(base)
    _, boxes = imaging.piece_boxes(marks, 1)
    assert _grey_near_corner(imaging.compose_sheet([piece], marks), boxes[0], 100)
    lined = normalize_product({**base, "cut_border": {"enabled": True, "offset_in": [0.2, 0.2, 0.2, 0.2], "color": "#ff0000"}})
    assert not _grey_near_corner(imaging.compose_sheet([piece], lined), boxes[0], 100)
    both = normalize_product({**base, "cut_border": {"enabled": True, "offset_in": [0.2] * 4, "color": "#ff0000", "keep_marks": True}})
    assert _grey_near_corner(imaging.compose_sheet([piece], both), boxes[0], 100)
    # mixed sheet: only the piece with a border line loses its marks
    spec = {"preset": "A6", "margin_in": 0.3, "gap_in": 0.5, "cut_marks": True, "cut_style": "corners", "label": False}
    b1, b2 = [0.5, 0.5, 1.5, 1.5], [2.3, 0.5, 1.5, 1.5]
    sheet = imaging.compose_mixed([(piece, b1), (piece, b2)], spec, 100,
                                  borders=[(lined["cut_border"], False), (marks["cut_border"], False)])
    assert not _grey_near_corner(sheet, b1, 100) and _grey_near_corner(sheet, b2, 100)


def test_size_page_explains_where_marks_come_from():
    html = (WEB / "dashboard.html").read_text(encoding="utf-8")
    js = (WEB / "dashboard.js").read_text(encoding="utf-8")
    for needle in ('id="p_bl_marks"', 'id="p_cutnote"', 'id="p_mixnote"'):
        assert needle in html, needle
    assert "keep_marks" in js and "function tabSize" in js and "mixtab" in js
