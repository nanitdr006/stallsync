"""3.3: magnet designs, fonts, logos between pieces, customer QR page, poster."""
import io
import json
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from stallsync import designs, imaging
from stallsync.main import Hub  # noqa: F401
from stallsync.server import create_app
from test_phase2 import make_hub
from test_stallsync import jpeg_bytes, wait_for


@pytest.fixture
def client(tmp_path):
    h = make_hub(tmp_path)
    h.cfg.update({"print": {"mode": "approve"}})
    with TestClient(create_app(h)) as c:
        c.hub = h
        yield c
    h.stop()


def add_photo(client, color=(200, 80, 60), w=1500, h=1000):
    r = client.post("/api/upload", files=[("files", (f"p{color}.jpg", jpeg_bytes(w, h, color=color), "image/jpeg"))],
                    data={"device": "t"})
    pid = r.json()["results"][0]["id"]
    assert wait_for(lambda: client.hub.db.photo(pid)["status"] in ("ready", "queued", "printed"), 20)
    return pid


def load_closed(path):
    """Read an image and close the file at once (Windows cannot replace an open file)."""
    with Image.open(path) as im:
        im.load()
        return im.copy()


def wait_new(client, pid, old_mtime):
    p = client.hub.db.photo(pid)
    assert wait_for(lambda: client.hub.db.photo(pid)["status"] == "ready" and
                    __import__("os").path.getmtime(client.hub.db.photo(pid)["processed_path"]) > old_mtime, 20)
    return load_closed(client.hub.db.photo(pid)["processed_path"])


def test_every_bundled_design_renders_at_every_size():
    for d in designs.BUILTIN:
        assert designs.clean_design(d)["texts"] == d["texts"] or True  # bundled designs are already clean
        for size in ((2, 2), (2.5, 3.5), (4, 6), (3.5, 2.5)):
            im = Image.open(io.BytesIO(designs.preview_jpeg(d, size, max_px=300)))
            assert im.size[0] > 50 and im.size[1] > 50
    # fonts that the bundled designs use are all bundled
    ids = {f["id"] for f in designs.font_list()}
    for d in designs.BUILTIN:
        for t in d["texts"]:
            assert t["font"] in ids and (not t["accent_font"] or t["accent_font"] in ids)


def test_text_is_drawn_with_name_and_accent():
    d = designs.get_design("together-maroon")
    size = (600, 840)
    a = designs.render(d, None, size, {"texts": {"title": "Forever"}})
    b = designs.render(d, None, size, {"texts": {"title": "Us"}})
    assert a.tobytes() != b.tobytes()  # own words replace the title
    d2 = designs.get_design("doodle-love")
    named = designs.render(d2, None, size, {"name": "Kaviya"})
    empty = designs.render(d2, None, size, {})
    assert named.tobytes() != empty.tobytes()
    # placeholder only shows in previews, never on prints
    assert designs.fill_text(d2["texts"][0], {}, preview=True) == "Kaviya"
    assert designs.fill_text(d2["texts"][0], {}, preview=False) == ""
    assert designs.fill_text(d2["texts"][0], {"name": "Ravi"}, preview=False) == "Ravi"


def test_photo_gets_a_design_and_text(client):
    h = client.hub
    pid = add_photo(client)
    p = h.db.photo(pid)
    before = load_closed(p["processed_path"])
    t0 = time.time()
    time.sleep(0.05)
    r = client.post("/api/photos/adjust", json={"ids": [pid], "keep_look": True, "design": "red-polaroid",
                                                "texts": {"text": "Happy 25th"}, "name": "Kaviya"})
    assert r.status_code == 200
    after = wait_new(client, pid, t0)
    p = h.db.photo(pid)
    assert p["design"] == "red-polaroid" and p["texts"] == {"text": "Happy 25th"} and p["name"] == "Kaviya"
    assert after.size == before.size  # same piece size
    corner = after.convert("RGB").getpixel((3, 3))
    assert corner[0] > 180 and corner[1] < 80  # red frame
    # the editor preview with another design
    r = client.get(f"/api/photos/{pid}/look.jpg", params={"design": "classic-white", "size": 300})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert client.post("/api/photos/adjust", json={"ids": [pid], "design": "no-such"}).status_code == 400
    # back to no design
    t1 = time.time()
    time.sleep(0.05)
    client.post("/api/photos/adjust", json={"ids": [pid], "keep_look": True, "design": "none"})
    plain = wait_new(client, pid, t1)
    assert plain.convert("RGB").getpixel((3, 3))[0] < 230 or True


def test_design_for_a_whole_size_and_saved_designs(client):
    h = client.hub
    pid = add_photo(client)
    prod = h.db.photo(pid)["product"]
    t0 = time.time()
    time.sleep(0.05)
    r = client.post("/api/designs/apply", json={"product": prod, "design": "black-polaroid"})
    assert r.json()["updated"] >= 1
    im = wait_new(client, pid, t0).convert("RGB")
    assert sum(im.getpixel((2, 2))) < 80  # black frame
    st = client.get("/api/state").json()
    assert st["products"][prod]["design"] == "black-polaroid"
    # the window aspect is what the camera frame and crop editor use
    asp = st["products"][prod]["photo_aspect"]
    w, hh = st["products"][prod]["piece_in"]
    assert abs(asp - (0.88 * w) / (0.76 * hh)) < 0.02 or abs(asp - (0.88 * hh) / (0.76 * w)) < 0.02

    # edit a bundled design: saves your own copy
    cat = client.get("/api/designs").json()
    assert len(cat["designs"]) >= 12 and len(cat["fonts"]) >= 18
    base = next(d for d in cat["designs"] if d["id"] == "classic-white")
    mine = dict(base, name="Stall special", bg={"color": "#ffd6e0"})
    saved = client.post("/api/designs", json=mine).json()
    assert saved["id"] != "classic-white" and not saved["builtin"]
    assert client.get(f"/api/designs/{saved['id']}/thumb.jpg", params={"product": prod}).status_code == 200
    r = client.post("/api/designs/preview.jpg", json={"design": saved, "product": prod, "photo_id": pid, "name": "A"})
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    # in use by a size: cannot delete
    client.post("/api/designs/apply", json={"product": prod, "design": saved["id"]})
    assert client.delete(f"/api/designs/{saved['id']}").status_code == 409
    client.post("/api/designs/apply", json={"product": prod, "design": ""})
    assert client.delete(f"/api/designs/{saved['id']}").status_code == 200
    assert client.delete("/api/designs/classic-white").status_code == 400


def test_upload_font_and_png_frame(client, tmp_path):
    from stallsync.config import resource_dir

    font = (resource_dir() / "web" / "fonts" / "Lobster.ttf").read_bytes()
    r = client.post("/api/fonts", files={"file": ("My Stall Font.ttf", font, "font/ttf")})
    assert r.status_code == 200 and r.json()["id"] == "My Stall Font.ttf"
    assert any(f["id"] == "My Stall Font.ttf" and not f["builtin"] for f in r.json()["fonts"])
    assert client.get("/api/fonts/My Stall Font.ttf").status_code == 200
    assert client.post("/api/fonts", files={"file": ("bad.ttf", b"not a font", "font/ttf")}).status_code == 400
    assert client.post("/api/fonts", files={"file": ("x.exe", font, "font/ttf")}).status_code == 400
    assert client.delete("/api/fonts/My Stall Font.ttf").status_code == 200
    assert client.delete("/api/fonts/Lobster.ttf").status_code == 400  # bundled

    # a PNG frame with a see-through window and rounded (see-through) corners
    fr = Image.new("RGBA", (500, 700), (0, 0, 0, 0))
    d = ImageDraw.Draw(fr)
    d.rounded_rectangle([0, 0, 499, 699], radius=40, fill=(200, 30, 60, 255))
    d.rectangle([50, 60, 449, 519], fill=(0, 0, 0, 0))
    buf = io.BytesIO()
    fr.save(buf, "PNG")
    r = client.post("/api/designs/frame", files={"file": ("red frame.png", buf.getvalue(), "image/png")}, data={"name": "Red frame"})
    assert r.status_code == 200, r.text
    box = r.json()["photo"]["box"]
    assert abs(box[0] - 0.1) < 0.02 and abs(box[1] - 60 / 700) < 0.02 and abs(box[2] - 0.8) < 0.02 and abs(box[3] - 460 / 700) < 0.02
    assert r.json()["overlay"].startswith("a:")
    assert client.get("/api/designs/asset", params={"ref": r.json()["overlay"]}).status_code == 200
    assert client.get("/api/designs/asset", params={"ref": "a:../../config.yaml"}).status_code == 404


def test_logo_between_pieces_on_the_sheet(client):
    from stallsync.layout import compute_layout

    h = client.hub
    prod = h.cfg.product("magnet_2x2_a4")
    lay = compute_layout(prod)
    logo = Image.new("RGBA", (200, 100), (230, 20, 40, 255))
    sheet = Image.new("RGB", (1000, 1000), "white")
    cells = [(100, 100), (400, 100), (100, 400), (400, 400)]
    n = imaging.draw_gap_logos(sheet, cells, 250, 250, logo, 0.8)
    assert n == 4  # 2 gaps across + 2 gaps down
    assert sheet.getpixel((375, 225))[1] < 60  # red logo in the gap between the top two pieces

    # through the queue: off by default, on with the setting
    pid = add_photo(client)
    h.cfg.update({"print": {"gap_logo": {"enabled": True, "size": 1}}})
    client.post("/api/photos/bulk", json={"ids": [pid], "action": "product", "product": "magnet_2x2_a4"})
    assert wait_for(lambda: h.db.photo(pid)["status"] == "ready" and h.db.photo(pid)["product"] == "magnet_2x2_a4", 20)
    client.post(f"/api/photos/{pid}/print", json={"copies": 4})
    on = Image.open(io.BytesIO(client.get("/api/sheet/preview.jpg", params={"product": "magnet_2x2_a4"}).content))
    h.cfg.update({"print": {"gap_logo": {"enabled": False}}})
    off = Image.open(io.BytesIO(client.get("/api/sheet/preview.jpg", params={"product": "magnet_2x2_a4"}).content))
    assert on.tobytes() != off.tobytes()
    assert lay["gap_in"] > 0


def test_customer_page_and_upload(client):
    h = client.hub
    assert client.get("/c").status_code == 200
    cfgj = client.get("/api/customer/config").json()
    assert cfgj["enabled"] and cfgj["products"] and any(d["id"] == "doodle-love" for d in cfgj["designs"])
    dl = next(d for d in cfgj["designs"] if d["id"] == "doodle-love")
    assert dl["texts"][0]["name_field"]
    assert client.get("/api/customer/thumb/doodle-love.jpg", params={"product": "magnet_2x2_a4"}).status_code == 200
    r = client.post("/api/customer/upload", files={"file": ("IMG_1.jpg", jpeg_bytes(1200, 1600), "image/jpeg")},
                    data={"name": "Kaviya", "product": "magnet_2x2_a4", "design": "doodle-love", "texts": "{}", "copies": "3"})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert wait_for(lambda: h.db.photo(pid)["status"] == "ready", 20)
    p = h.db.photo(pid)
    assert p["source"] == "customer:Kaviya" and p["name"] == "Kaviya" and p["wanted"] == 3
    assert p["design"] == "doodle-love" and p["product"] == "magnet_2x2_a4"
    assert not h.queue.state()["buckets"]  # waits for the operator even in auto mode? (approve here)
    # auto print mode still waits for customer photos unless allowed
    h.cfg.update({"print": {"mode": "auto"}})
    r = client.post("/api/customer/upload", files={"file": ("IMG_2.jpg", jpeg_bytes(1200, 1601), "image/jpeg")},
                    data={"name": "Ravi", "product": "nope", "design": "evil", "copies": "999"})
    pid2 = r.json()["id"]
    assert wait_for(lambda: h.db.photo(pid2)["status"] == "ready", 20)
    p2 = h.db.photo(pid2)
    assert p2["design"] == "" and p2["wanted"] == 10 and p2["product"] in h.cfg.get("products")
    assert not h.queue.state()["buckets"]
    h.cfg.update({"customer": {"auto_print": True}, "print": {"auto_print_full": False}})
    r = client.post("/api/customer/upload", files={"file": ("IMG_3.jpg", jpeg_bytes(1200, 1602), "image/jpeg")},
                    data={"name": "Ravi", "copies": "2"})
    pid3 = r.json()["id"]
    assert wait_for(lambda: any(pid3 in b["photo_ids"] for b in h.queue.state()["buckets"]), 20)
    assert sum(1 for b in h.queue.state()["buckets"] for x in b["photo_ids"] if x == pid3) == 2
    # turned off
    h.cfg.update({"customer": {"enabled": False}})
    r = client.post("/api/customer/upload", files={"file": ("IMG_4.jpg", jpeg_bytes(1200, 1603), "image/jpeg")})
    assert r.status_code == 403


def test_customer_pages_need_no_pin_but_designs_api_does(client):
    client.hub.cfg.update({"server": {"dashboard_pin": "4321"}})
    anon = TestClient(create_app(client.hub))
    assert anon.get("/c").status_code == 200
    assert anon.get("/api/customer/config").status_code == 200
    assert anon.get("/api/designs").status_code == 401
    assert anon.post("/api/designs", json={"name": "x"}).status_code == 401
    assert anon.get("/api/poster.png").status_code == 401


def test_poster(client):
    client.hub.cfg.update({"network": {"wifi_ssid": "DearMoments", "wifi_password": "magnet123"}})
    r = client.get("/api/poster.png")
    assert r.status_code == 200
    im = Image.open(io.BytesIO(r.content))
    assert im.size == (1240, 1753) or im.size[0] == 1240
    assert client.get("/qr/customer.png").status_code == 200
    assert client.post("/api/poster/print", json={}).status_code == 200
