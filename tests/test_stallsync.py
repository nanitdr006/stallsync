"""End-to-end tests: hot folder, FTP, phone upload, processing, sheet layout, print queue."""
import ftplib
import io
import shutil
import socket
import time
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image

from stallsync import imaging
from stallsync.config import Config, ConfigError, product_problems
from stallsync.main import Hub
from stallsync.server import create_app

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def jpeg_bytes(w=3000, h=2000, color=(200, 80, 40), orientation=None) -> bytes:
    im = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    im.save(buf, "JPEG", quality=90, exif=exif)
    return buf.getvalue()


def wait_for(fn, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("timed out")


@pytest.fixture
def hub(tmp_path):
    cfg_data = yaml.safe_load((ROOT / "config.example.yaml").read_text())
    cfg_data["event"]["folder"] = "event"
    cfg_data["sources"]["hot_folders"] = ["hot"]
    cfg_data["sources"]["ftp"]["port"] = free_port()
    cfg_data["sources"]["ftp"]["passive_ports"] = [free_port(), free_port()]
    cfg_data["sources"]["ftp"]["passive_ports"].sort()
    cfg_data["print"]["backend"] = "folder"
    cfg_data["active_product"] = "magnet_2x3_4x6"
    cfg_data["print"]["batch_wait_sec"] = 1
    cfg_data["print"].update({"batch_timer": True, "auto_print_full": True})  # the 1.0 behaviour these tests check
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg_data))
    shutil.copytree(ROOT / "templates", tmp_path / "templates", dirs_exist_ok=True)
    cfg = Config(tmp_path / "config.yaml")
    h = Hub(cfg)
    h.start_background()
    yield h
    h.stop()


def test_config_rejects_impossible_layout(tmp_path):
    p = {"size_in": [3, 3], "dpi": 300, "crop": "center", "sheet": {"size_in": [4, 6], "layout": [2, 2], "gap_in": 0}}
    assert product_problems(p)
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"products": {"x": p}, "active_product": "x"}))
    with pytest.raises(ConfigError):
        Config(tmp_path / "config.yaml")


def test_crop_box_keeps_ratio():
    x0, y0, x1, y1 = imaging.crop_box(6000, 4000, 2 / 3, (0.9, 0.5))
    assert abs((x1 - x0) / (y1 - y0) - 2 / 3) < 0.01
    assert x1 <= 6000 and x0 >= 0


def test_process_and_sheet(tmp_path, hub):
    src = tmp_path / "a.jpg"
    src.write_bytes(jpeg_bytes(orientation=6))  # rotated 90 degrees in EXIF
    product = hub.cfg.product("magnet_2x3_4x6")
    out = imaging.process_photo(src, product, {"preset": "vivid"}, {"name": "Test"}, hub.cfg.path.parent)
    assert out.size == (600, 900)
    piece = tmp_path / "p.jpg"
    out.save(piece)
    sheet = imaging.compose_sheet([piece, piece, None, piece], product)
    assert sheet.size == (1200, 1800)


def test_hot_folder_to_printed_sheet(hub):
    hot = hub.cfg.resolve("hot")
    # write slowly in two parts like tethering software does
    data = jpeg_bytes()
    target = hot / "IMG_0001.JPG"
    with open(target, "wb") as f:
        f.write(data[: len(data) // 2])
        f.flush()
        time.sleep(0.2)
        f.write(data[len(data) // 2:])
    (hot / ".syncthing.IMG_2.JPG.tmp").write_bytes(b"partial")  # must be ignored
    t0 = time.time()
    p = wait_for(lambda: next(iter(hub.db.photos(status="printed")), None))
    assert p["source"] == "folder:hot"
    assert len(hub.db.photos()) == 1
    job = hub.db.jobs()[0]
    assert job["status"] == "done" and Path(job["sheet_path"]).exists()
    print(f"hot folder -> printed sheet: {time.time() - t0:.2f}s (batch wait 1s)")


def test_ftp_camera_upload_and_dedupe(hub):
    port = hub.cfg.get("sources.ftp.port")
    data = jpeg_bytes(color=(10, 120, 200))
    ftp = ftplib.FTP()
    ftp.connect("127.0.0.1", port, timeout=10)
    ftp.login("cam1", "1234")
    ftp.storbinary("STOR IMG_5001.JPG", io.BytesIO(data))
    ftp.storbinary("STOR IMG_5001_again.JPG", io.BytesIO(data))  # same bytes: no second print
    ftp.quit()
    wait_for(lambda: hub.db.photos(status="printed"))
    time.sleep(0.5)
    photos = hub.db.photos()
    assert len(photos) == 1 and photos[0]["source"] == "ftp:cam1"


def test_phone_upload_approve_mode_and_api(hub):
    hub.cfg.update({"print": {"mode": "approve"}})
    with TestClient(create_app(hub)) as c:
        assert c.get("/").status_code == 200
        assert c.get("/up").status_code == 200
        r = c.post("/api/upload", data={"device": "Ravi"},
                   files=[("files", ("x.jpg", jpeg_bytes(1200, 1600), "image/jpeg"))])
        res = r.json()["results"][0]
        assert res["ok"] and not res["duplicate"]
        pid = res["id"]
        wait_for(lambda: hub.db.photo(pid)["status"] == "ready")
        assert c.get(f"/media/thumb/{pid}").status_code == 200
        assert c.get(f"/media/preview/{pid}").status_code == 200
        assert not hub.db.jobs()  # approve mode: nothing printed yet
        # manual crop + print 2 copies
        assert c.post(f"/api/photos/{pid}/crop", json={"crop": [0.1, 0.1, 0.5, 0.5], "print_copies": 2}).status_code == 200
        wait_for(lambda: hub.db.photo(pid)["status"] == "printed")
        assert hub.db.photo(pid)["prints"] == 2
        st = c.get("/api/state").json()
        assert st["devices"][0]["source"] == "phone:Ravi"
        assert c.get("/qr/upload.png").status_code == 200
        # settings validation
        before = hub.cfg.product("magnet_2x3_4x6")["sheet"]["layout"]
        bad = c.post("/api/settings", json={"products": {"magnet_2x3_4x6": {"sheet": {"layout": [5, 5]}}}})
        assert bad.status_code == 400
        assert hub.cfg.product("magnet_2x3_4x6")["sheet"]["layout"] == before


def test_printer_hiccup_is_retried_by_itself(hub, monkeypatch):
    backend = hub.queue.backend()
    calls = {"n": 0}

    def broken(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("Spooler busy")

    monkeypatch.setattr(backend, "print_image", broken)
    hub.ingestor.submit_bytes(jpeg_bytes(), "test", "a.jpg")
    # a one-off failure is tried again at once: the sheet prints, the printer never pauses
    wait_for(lambda: hub.db.jobs() and hub.db.jobs()[0]["status"] == "done", timeout=20)
    assert calls["n"] == 2 and not hub.queue.printers[""].paused


def test_printer_error_marks_sheet_and_retry(hub, monkeypatch):
    backend = hub.queue.backend()
    hub.cfg.update({"print": {"send_tries": 1}})
    state = {"broken": True}

    def broken(*a, **k):
        if state["broken"]:
            raise RuntimeError("Paper out")

    monkeypatch.setattr(backend, "print_image", broken)
    hub.ingestor.submit_bytes(jpeg_bytes(), "test", "a.jpg")
    # with one printer the sheet shows as failed with Retry; the printer is not left paused,
    # so the next sheets are not stuck behind a hidden "Resume"
    wait_for(lambda: hub.db.jobs() and hub.db.jobs()[0]["status"] == "error")
    job = hub.db.jobs()[0]
    assert "Paper out" in job["error"] and not hub.queue.printers[""].paused
    assert job["sheet_path"]  # the sheet picture is kept, so it can be downloaded or retried
    state["broken"] = False
    hub.queue.retry(job["id"])
    wait_for(lambda: hub.db.job(job["id"])["status"] == "done")
