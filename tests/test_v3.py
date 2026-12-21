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
