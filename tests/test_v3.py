"""v3: sheet presets and auto layout, white sheets, product editing, camera logins,
config migration, updates and the self-test."""
import ftplib
import io
import json

import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image

from stallsync import __version__, imaging
from stallsync.config import DEFAULT_PRODUCTS, Config, ConfigError, normalize_product
from stallsync.layout import SHEET_PRESETS, compute_layout, layout_problems
from stallsync.main import Hub
from stallsync.server import create_app
from stallsync.updater import parse_version, pick_installer, release_info
from test_phase2 import make_hub
from test_stallsync import free_port, jpeg_bytes, wait_for


def product(w, h, preset="A4", **sheet):
    return normalize_product({"size_in": [w, h], "sheet": {"preset": preset, **sheet}})


# ---------- layout ----------------------------------------------------------
@pytest.mark.parametrize("w,h,preset,count", [
    (2, 2, "A4", 15), (2.5, 3.5, "A4", 9), (2, 3, "A4", 10), (2, 2, "A3", 35),
    (2.5, 2.5, "A4", 12), (4, 6, "4x6", 1), (3, 3, "Letter", 6),
])
def test_auto_layout_counts(w, h, preset, count):
    p = product(w, h, preset, margin_in=0.2 if preset != "4x6" else 0, gap_in=0.1 if preset != "4x6" else 0)
    lay = compute_layout(p)
    assert lay["count"] == count
    assert len(lay["cells"]) == count
    W, H = lay["sheet_in"]
    pw, ph = lay["piece_in"]
    for x, y in lay["cells"]:  # every piece inside the margins
        assert x >= lay["margin_in"] - 1e-6 and y >= lay["margin_in"] - 1e-6
        assert x + pw <= W - lay["margin_in"] + 1e-6 and y + ph <= H - lay["margin_in"] + 1e-6


def test_manual_grid_and_problems():
    p = product(2, 2, "A4", layout=[2, 3])
    assert compute_layout(p)["count"] == 6
    too_big = product(2, 2, "A4", layout=[9, 9])
    assert compute_layout(too_big)["count"] == 0
    assert layout_problems(too_big)


def test_custom_sheet_and_presets():
    p = product(2, 2, "Custom", size_in=[6, 8], margin_in=0, gap_in=0)
    assert p["sheet"]["preset"] == "Custom"
    assert compute_layout(p)["count"] == 12
    # a sheet size that matches a preset is recognised
    assert normalize_product({"size_in": [2, 2], "sheet": {"size_in": [8.27, 11.69]}})["sheet"]["preset"] == "A4"
    assert {"A4", "A3", "Letter", "4x6"} <= set(SHEET_PRESETS)


def test_sheet_is_white_a4_with_all_pieces(tmp_path):
    p = product(2, 2, "A4", margin_in=0.2, gap_in=0.1, cut_marks=False, label=False)
    piece = tmp_path / "piece.jpg"
    Image.new("RGB", (600, 600), (200, 30, 30)).save(piece)
    sheet = imaging.compose_sheet([piece] * 15, p)
    assert sheet.size == (round(8.27 * 300), round(11.69 * 300))
    assert sheet.getpixel((5, 5)) == (255, 255, 255)
    assert sheet.getpixel((sheet.width - 5, sheet.height - 5)) == (255, 255, 255)
    lay = compute_layout(p)
    x, y = lay["cells"][-1]
    r, g, b = sheet.getpixel((int((x + 1) * 300), int((y + 1) * 300)))[:3]
    assert r > 150 and g < 90  # the last piece is printed


# ---------- config migration ---------------------------------------------
def test_v1_config_is_upgraded_and_backed_up(tmp_path):
    old = {
        "active_product": "magnet_2x3",
        "print": {"printer": "Canon SELPHY"},
        "products": {"magnet_2x3": {
            "label": "Magnet 2x3", "size_in": [2, 3], "dpi": 300, "template": "templates/sample_frame_2x3.png",
            "photo_area": [0.06, 0.06, 0.88, 0.78], "text": {"enabled": True, "content": "{event}"},
            "sheet": {"size_in": [4, 6], "layout": [2, 2], "gap_in": 0, "cut_marks": True}}},
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(old))
    cfg = Config(path)
    assert cfg.get("config_version") == 3
    assert cfg.get("print.printers") == ["Canon SELPHY"]
    p = cfg.get("products")["magnet_2x3"]
    assert p["template"] == "" and p["text"]["enabled"] is False  # plain photo on white now
    assert p["sheet"]["preset"] == "4x6"
    assert compute_layout(p)["count"] == 4
    assert set(DEFAULT_PRODUCTS) <= set(cfg.get("products"))  # new A4 products added
    assert cfg.get("active_product") == "magnet_2x3"  # operator's choice kept
    assert (tmp_path / "config.yaml.bak").exists()
    assert Config(path).get("config_version") == 3  # stable on reload


def test_missing_config_is_created(tmp_path):
    cfg = Config(tmp_path / "config.yaml")
    assert (tmp_path / "config.yaml").exists()
    assert cfg.get("active_product") in cfg.get("products")


def test_set_and_delete_product_rules(tmp_path):
    cfg = Config(tmp_path / "config.yaml")
    cfg.set_product("x", {"label": "X", "size_in": [2, 2], "sheet": {"preset": "A4"}})
    assert cfg.get("products")["x"]["sheet"]["size_in"] == [8.27, 11.69]
    with pytest.raises(ConfigError):
        cfg.set_product("bad", {"label": "Bad", "size_in": [20, 20], "sheet": {"preset": "A6"}})
    assert "bad" not in cfg.get("products")
    with pytest.raises(ConfigError):
        cfg.delete_product(cfg.get("active_product"))
    cfg.delete_product("x")
    assert "x" not in cfg.get("products")


# ---------- server API -------------------------------------------------------
@pytest.fixture
def client(tmp_path):
    h = make_hub(tmp_path)
    with TestClient(create_app(h)) as c:
        c.hub = h
        yield c
    h.stop()


def test_product_api(client):
    assert client.get("/api/sheets").json()["presets"][0]["name"]
    r = client.post("/api/products/preview", json={"size_in": [2.5, 3.5], "sheet": {"preset": "A4", "margin_in": 0.2, "gap_in": 0.1}})
    assert r.json()["layout"]["count"] == 9 and r.json()["problems"] == []
    bad = client.post("/api/products/preview", json={"size_in": [12, 12], "sheet": {"preset": "A4"}}).json()
    assert bad["problems"]

    new = {"label": "Square 2.5", "price": 120, "size_in": [2.5, 2.5], "sheet": {"preset": "A4", "margin_in": 0.2, "gap_in": 0.1}}
    assert client.put("/api/products/sq25", json=new).status_code == 200
    st = client.get("/api/state").json()
    assert st["products"]["sq25"]["slots"] == 12 and st["products"]["sq25"]["sheet"] == "A4"
    assert client.put("/api/products/Bad Id", json=new).status_code == 400
    assert client.put("/api/products/huge", json={**new, "size_in": [30, 30]}).status_code == 400
    assert client.delete(f"/api/products/{st['active_product']}").status_code == 400
    assert client.delete("/api/products/sq25").status_code == 200
    assert "sq25" not in client.get("/api/state").json()["products"]


def test_photo_prints_on_a4_with_paper_size(client):
    h = client.hub
    h.cfg.update({"active_product": "magnet_2x2_a4", "print": {"batch_wait_sec": 0.3}})
    calls = []
    b = h.queue.backend()
    orig = b.print_image
    b.print_image = lambda path, printer, title, scale, **kw: (calls.append(kw), orig(path, printer, title, scale, **kw))
    r = client.post("/api/upload", files=[("files", ("a.jpg", jpeg_bytes(), "image/jpeg"))], data={"device": "t"})
    assert r.status_code == 200
    assert wait_for(lambda: calls, 20)
    assert calls[0]["paper"]["preset"] == "A4" and calls[0]["paper"]["code"] == 9
    job = h.db.jobs(limit=1)[0]
    with Image.open(job["sheet_path"]) as im:
        assert im.size == (2481, 3507)
    rep = client.get("/api/report").json()
    assert rep["hourly"] and rep["hourly"][0]["pieces"] == 1


def test_paper_driver_setting(client):
    client.hub.cfg.update({"print": {"paper": "driver"}})
    assert client.hub.queue.paper_for(client.hub.cfg.product()) is None


def test_ping_and_icon_public_with_pin(client):
    client.post("/api/settings", json={"server": {"dashboard_pin": "4321"}})
    client.cookies.clear()
    assert client.get("/api/state").status_code == 401
    r = client.get("/api/ping")
    assert r.status_code == 200 and r.json() == {"app": "stallsync", "version": __version__}
    assert client.get("/icon.png").headers["content-type"] == "image/png"


def test_ftp_logins_change_live(tmp_path):
    from test_stallsync import ROOT

    data = yaml.safe_load((ROOT / "config.example.yaml").read_text())
    port = free_port()
    data["event"]["folder"] = "events/ftp"
    data["sources"]["hot_folders"] = []
    data["sources"]["ftp"].update({"enabled": True, "port": port, "passive_ports": [port + 1, port + 5], "users": {"cam1": "1234"}})
    data["print"]["backend"] = "folder"
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(data))
    h = Hub(Config(tmp_path / "config.yaml"))
    h.start_background()
    try:
        with TestClient(create_app(h)) as c:
            r = c.put("/api/ftp/users", json={"users": {"cam2": "999"}})
            assert r.status_code == 200
            assert c.put("/api/ftp/users", json={"users": {"bad name!": "1"}}).status_code == 400
        ftp = ftplib.FTP()
        ftp.connect("127.0.0.1", port, timeout=5)
        ftp.login("cam2", "999")
        ftp.storbinary("STOR x.jpg", io.BytesIO(jpeg_bytes()))
        ftp.quit()
        ftp = ftplib.FTP()
        ftp.connect("127.0.0.1", port, timeout=5)
        with pytest.raises(ftplib.error_perm):
            ftp.login("cam1", "1234")
        assert wait_for(lambda: h.db.photos(), 20)
    finally:
        h.stop()


# ---------- updates --------------------------------------------------------
def test_versions_and_release_info():
    assert parse_version("v3.0.1") > parse_version("3.0.0") > parse_version("2.9")
    assets = [{"name": "notes.txt"}, {"name": "StallSync-Setup-3.1.0.exe", "browser_download_url": "https://x/s.exe",
                                     "size": 10, "digest": "sha256:ab"}]
    assert pick_installer(assets)["name"].endswith(".exe")
    info = release_info({"tag_name": "v3.1.0", "assets": assets, "body": "new"}, "3.0.0")
    assert info["newer"] and info["installer"]["url"] == "https://x/s.exe" and info["latest"] == "3.1.0"
    assert not release_info({"tag_name": "v3.0.0", "assets": assets}, "3.0.0")["newer"]
    assert not release_info({"tag_name": "v9.0.0", "assets": []}, "3.0.0")["newer"]  # no installer yet


def test_smoke_test_runs(tmp_path):
    from stallsync.selftest import smoke_test

    out = tmp_path / "r.json"
    assert smoke_test(str(out)) == 0
    res = json.loads(out.read_text())
    assert res["ok"] and res["checks"]["ping"]["app"] == "stallsync"


def test_face_model_available_when_opencv_installed():
    pytest.importorskip("cv2")
    assert imaging.HAVE_CV2, "OpenCV is installed but has no face model (OpenCV 5 dropped it): keep opencv < 5"


# ---------- v3.1: Dear Moments -------------------------------------------------
from stallsync.tls import ensure_cert  # noqa: E402


def add_photo(client, color=(200, 80, 60)):
    r = client.post("/api/upload", files=[("files", (f"p{color}.jpg", jpeg_bytes(1500, 1000, color=color), "image/jpeg"))], data={"device": "t"})
    pid = r.json()["results"][0]["id"]
    assert wait_for(lambda: client.hub.db.photo(pid)["status"] in ("ready", "queued", "printed"), 20)
    return pid


def test_colour_look_per_photo_and_bulk(client):
    h = client.hub
    h.cfg.update({"print": {"mode": "approve"}})
    a, b = add_photo(client), add_photo(client, (40, 90, 200))
    assert h.db.photo(a)["adjust"] is None
    # live preview of a look, without saving
    r = client.get(f"/api/photos/{a}/look.jpg", params={"adj": json.dumps({"preset": "bw"}), "size": 300})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(r.content)) as im:
        px = im.convert("RGB").getpixel((im.width // 2, im.height // 2))
        assert max(px) - min(px) < 12  # black & white
    # one photo
    r = client.post("/api/photos/adjust", json={"ids": [a], "adjust": {"preset": "warm", "brightness": 9, "warmth": 20}})
    assert r.json()["count"] == 1
    look = h.db.photo(a)["adjust"]
    assert look["preset"] == "warm" and look["brightness"] == 2.0 and look["warmth"] == 20  # clamped to the safe range
    assert any(p["adjust"] for p in h.db.photos())  # list decodes it too
    # all waiting photos, and save as default for new photos
    r = client.post("/api/photos/adjust", json={"scope": "waiting", "adjust": {"preset": "vivid"}, "make_default": True})
    assert r.json()["count"] == 2 and h.cfg.get("adjust.preset") == "vivid"
    # back to the default look
    client.post("/api/photos/adjust", json={"ids": [b], "adjust": None})
    assert h.db.photo(b)["adjust"] is None
    # colour and crop saved together, then printed
    client.post("/api/photos/adjust", json={"ids": [b], "adjust": {"preset": "cool"}, "crop": [0.1, 0.1, 0.5, 0.5], "print_copies": 2})
    assert wait_for(lambda: h.db.photo(b)["status"] in ("queued", "printed"), 20)
    assert h.db.photo(b)["crop"] == [0.1, 0.1, 0.5, 0.5]


def test_new_looks_change_the_picture():
    im = Image.new("RGB", (40, 40), (120, 120, 120))
    assert imaging.adjust(im, {"preset": "sepia"}).getpixel((5, 5)) != (120, 120, 120)
    warm = imaging.adjust(im, {"warmth": 20}).getpixel((5, 5))
    cool = imaging.adjust(im, {"warmth": -20}).getpixel((5, 5))
    assert warm[0] > warm[2] and cool[2] > cool[0]
    dull = Image.linear_gradient("L").resize((40, 40)).point(lambda v: 100 + v // 5).convert("RGB")
    fixed = imaging.adjust(dull, {"auto": True})
    assert max(fixed.getdata())[0] - min(fixed.getdata())[0] > 150
    assert imaging.clean_adjust({"preset": "nope", "contrast": "x"}) == {**imaging.clean_adjust({}), "preset": "none"}


def test_bulk_actions(client):
    h = client.hub
    h.cfg.update({"active_product": "magnet_2x2_a4", "print": {"mode": "approve", "batch_timer": False}})
    ids = [add_photo(client, (i * 40, 100, 100)) for i in range(1, 4)]
    r = client.post("/api/photos/bulk", json={"ids": ids[:2], "action": "print", "copies": 2})
    assert r.json()["count"] == 2
    q = h.queue.state()
    bucket = next(b for b in q["buckets"] if b["product"] == "magnet_2x2_a4")
    assert bucket["photo_ids"] == [ids[0], ids[0], ids[1], ids[1]]
    assert client.post("/api/photos/bulk", json={"ids": [ids[2]], "action": "reject"}).json()["count"] == 1
    assert h.db.photo(ids[2])["status"] == "rejected"
    assert client.post("/api/photos/bulk", json={"ids": [ids[2]], "action": "restore"}).json()["count"] == 1
    r = client.post("/api/photos/bulk", json={"ids": [ids[2]], "action": "product", "product": "photo_4x6"})
    assert r.json()["count"] == 1 and h.db.photo(ids[2])["product"] == "photo_4x6"
    assert client.post("/api/photos/bulk", json={"ids": ids, "action": "explode"}).status_code == 400


def test_sheet_preview_remove_and_timer_off(client):
    h = client.hub
    h.cfg.update({"active_product": "magnet_2x2_a4", "print": {"mode": "approve", "batch_timer": False, "batch_wait_sec": 0.3}})
    a, b = add_photo(client), add_photo(client, (30, 160, 90))
    client.post(f"/api/photos/{a}/print", json={"copies": 1})
    client.post(f"/api/photos/{b}/print", json={"copies": 1})
    import time
    time.sleep(1.2)  # longer than the wait: with the timer off nothing prints
    st = client.get("/api/state").json()
    bucket = st["queue"]["buckets"][0]
    assert st["queue"]["timer"] is False and bucket["seconds_left"] is None and bucket["pending"] == 2
    assert not h.db.jobs()
    prod = st["products"]["magnet_2x2_a4"]
    assert len(prod["cells"]) == prod["slots"] == 15 and prod["piece_in"]
    # live preview is the real sheet: white A4 with the two pieces in the first cells
    r = client.get("/api/sheet/preview.jpg", params={"product": "magnet_2x2_a4"})
    with Image.open(io.BytesIO(r.content)) as im:
        assert abs(im.width / im.height - 8.27 / 11.69) < 0.01 and max(im.size) <= 1000
        x, y = prod["cells"][1]
        k = im.width / prod["sheet_in"][0]
        g = im.convert("RGB").getpixel((int((x + 1) * k), int((y + 1) * k)))
        assert g[1] > g[0]  # the green photo sits in the second cell
        assert im.convert("RGB").getpixel((5, 5)) == (255, 255, 255)
    # take the first piece off: it goes back to Waiting
    r = client.post("/api/sheet/remove", json={"product": "magnet_2x2_a4", "index": 0})
    assert r.status_code == 200 and r.json()["buckets"][0]["photo_ids"] == [b]
    assert h.db.photo(a)["status"] == "ready"
    assert client.post("/api/sheet/remove", json={"product": "magnet_2x2_a4", "index": 5}).status_code == 409
    client.post("/api/sheet/clear", json={"product": "magnet_2x2_a4"})
    assert not h.queue.state()["buckets"] and h.db.photo(b)["status"] == "ready"
    # timer back on: a part-filled sheet prints by itself
    client.post("/api/settings", json={"print": {"batch_timer": True}})
    client.post(f"/api/photos/{a}/print", json={"copies": 1})
    assert wait_for(lambda: h.db.jobs(status="done"), 20)


def test_mirror_sheet_copies_and_printer_options(client):
    h = client.hub
    h.cfg.update({"active_product": "photo_4x6", "print": {
        "mode": "auto", "mirror": True, "sheet_copies": 3,
        "printer_options": {"": {"quality": "high", "offset_x_mm": 1.5}}}})
    calls = []
    b = h.queue.backend()
    b.print_image = lambda path, printer, title, scale, **kw: calls.append((title, kw))
    add_photo(client)
    assert wait_for(lambda: len(calls) == 3, 20)
    assert calls[0][0].endswith("(1/3)") and calls[0][1]["options"] == {"quality": "high", "offset_x_mm": 1.5}


def test_print_settings_endpoints_and_test_sheet(client):
    assert client.get("/api/printers/caps", params={"name": ""}).json()["media"] == []
    assert client.post("/api/printers/preferences", json={"name": ""}).status_code == 409  # not on Windows here
    sent = []
    client.hub.queue.backend().print_image = lambda path, printer, title, scale, **kw: sent.append((path, title))
    assert client.post("/api/print/test", json={"printer": "", "product": "magnet_2x2_a4"}).json()["ok"]
    assert wait_for(lambda: sent, 20)
    with Image.open(sent[0][0]) as im:
        assert im.size == (2481, 3507)
    assert client.post("/api/print/test", json={"product": "nope"}).status_code == 400
    sheet = imaging.calibration_sheet(normalize_product({"size_in": [2, 2], "sheet": {"preset": "A4"}}))
    assert sheet.getpixel((sheet.width // 2, sheet.height // 2))[0] > 200  # red ruler in the middle


def test_upload_config_has_camera_frame(client):
    c = client.get("/api/upload/config").json()
    assert c["https_port"] == 8443 and 0.5 < c["frame"]["aspect"] < 1  # 2x3 magnet: taller than wide
    assert client.get("/qr/camera.png").status_code == 200


def test_https_certificate(tmp_path):
    cert, key = ensure_cert(tmp_path / "tls", ["192.168.1.5"])
    from cryptography import x509

    c = x509.load_pem_x509_certificate(cert.read_bytes())
    ips = [str(i) for i in c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)]
    assert "192.168.1.5" in ips and "127.0.0.1" in ips
    assert ensure_cert(tmp_path / "tls") == (cert, key)  # made once, then kept


def test_installer_names_and_data_folder(tmp_path, monkeypatch):
    assets = [{"name": "StallSync-Setup-3.1.0.exe", "browser_download_url": "u1", "size": 1},
              {"name": "DearMoments-Setup-3.1.0.exe", "browser_download_url": "u2", "size": 1}]
    assert pick_installer(assets)["name"].startswith("DearMoments")
    assert pick_installer(assets[:1])["name"].startswith("StallSync")
    import sys

    from stallsync import config as config_mod

    monkeypatch.delenv("STALLSYNC_HOME", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(config_mod.Path, "home", staticmethod(lambda: tmp_path))
    if sys.platform != "win32":
        assert config_mod.data_dir() == tmp_path / "DearMoments"
        (tmp_path / "StallSync").mkdir()
        assert config_mod.data_dir() == tmp_path / "StallSync"  # existing laptops keep their folder


def test_pages_never_use_stale_cached_files(client):
    """After an update the app window must load the new style.css / dashboard.js, not cached 3.0 ones."""
    import re

    html = client.get("/").text
    build = client.get("/api/state").json()["build"]
    assert f'<meta name="build" content="{build}">' in html
    refs = re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
    assert refs and all(r.endswith(f"?v={build}") for r in refs)
    assert "/static/dashboard.js?v=" in html and "/static/style.css?v=" in html
    assert client.get("/static/dashboard.js").headers["cache-control"] == "no-cache"
    assert f"?v={build}" in client.get("/up").text
    assert client.get("/").headers["cache-control"] == "no-store"


def test_full_sheets_wait_and_overflow_to_next_sheet(client):
    """Default: a full sheet does not print by itself; more photos start sheet 2; each sheet prints on its own."""
    h = client.hub
    h.cfg.update({"active_product": "magnet_2x3_4x6", "print": {"mode": "approve", "auto_print_full": False, "batch_timer": False}})
    slots = imaging.sheet_slots(h.cfg.product())
    a, b = add_photo(client), add_photo(client, (20, 150, 60))
    client.post(f"/api/photos/{a}/print", json={"copies": slots})  # exactly one full sheet
    client.post(f"/api/photos/{b}/print", json={"copies": 1})      # goes to sheet 2
    import time
    time.sleep(0.8)
    assert not h.db.jobs()  # nothing printed by itself
    bucket = h.queue.state()["buckets"][0]
    assert bucket["sheets"] == 2 and bucket["full_sheets"] == 1 and bucket["pending"] == slots + 1
    r = client.get("/api/sheet/preview.jpg", params={"product": "magnet_2x3_4x6", "sheet": 1})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    # print only sheet 1
    client.post("/api/queue/flush", json={"product": "magnet_2x3_4x6", "sheet": 0})
    assert wait_for(lambda: h.db.jobs(status="done"), 20)
    assert h.db.jobs()[0]["photo_ids"] == [a] * slots
    assert h.queue.state()["buckets"][0]["photo_ids"] == [b]
    # clear the remaining sheet: its photo goes back to Waiting
    client.post("/api/sheet/clear", json={"product": "magnet_2x3_4x6", "sheet": 0})
    assert not h.queue.state()["buckets"] and h.db.photo(b)["status"] == "ready"
    # switching "print full sheets by themselves" on sends the full ones at once
    client.post(f"/api/photos/{b}/print", json={"copies": slots})
    client.post("/api/settings", json={"print": {"auto_print_full": True}})
    assert wait_for(lambda: len(h.db.jobs(status="done")) == 2, 20)


def test_phone_camera_chooses_print_size(client):
    cfgj = client.get("/api/upload/config").json()
    ids = {f["id"] for f in cfgj["frames"]}
    assert "magnet_2x2_a4" in ids and cfgj["active_product"] in ids
    assert all(f["size_in"] and f["aspect"] > 0 for f in cfgj["frames"])
    r = client.post("/api/upload", files=[("files", ("cam.jpg", jpeg_bytes(1200, 900), "image/jpeg"))],
                    data={"device": "Ravi", "product": "magnet_2x2_a4"})
    pid = r.json()["results"][0]["id"]
    assert client.hub.db.photo(pid)["product"] == "magnet_2x2_a4"
    r = client.post("/api/upload", files=[("files", ("cam2.jpg", jpeg_bytes(1200, 901), "image/jpeg"))],
                    data={"device": "Ravi", "product": "no-such-size"})
    assert client.hub.db.photo(r.json()["results"][0]["id"])["product"] == client.hub.cfg.get("active_product")
