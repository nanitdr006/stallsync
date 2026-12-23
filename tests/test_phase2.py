"""Phase 2: several printers, product per photo, events, dashboard PIN, sales report."""
import threading
import time

import yaml
from fastapi.testclient import TestClient

from stallsync.config import Config
from stallsync.main import Hub
from stallsync.server import create_app
from test_stallsync import ROOT, free_port, jpeg_bytes, wait_for  # noqa: F401  (fixtures/helpers)
from test_stallsync import hub  # noqa: F401


def make_hub(tmp_path, **print_cfg):
    cfg_data = yaml.safe_load((ROOT / "config.example.yaml").read_text())
    cfg_data["event"]["folder"] = "events/test"
    cfg_data["sources"]["hot_folders"] = ["hot"]
    cfg_data["sources"]["ftp"]["enabled"] = False
    cfg_data["print"].update({"backend": "folder", "batch_wait_sec": 0.5, "batch_timer": True,
                              "auto_print_full": True, **print_cfg})
    cfg_data["active_product"] = "magnet_2x3_4x6"
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg_data))
    h = Hub(Config(tmp_path / "config.yaml"))
    h.start_background()
    return h


def test_old_single_printer_config_is_upgraded(tmp_path):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"print": {"printer": "DNP DS620"}}))
    assert Config(tmp_path / "config.yaml").get("print.printers") == ["DNP DS620"]


def test_two_printers_share_work_and_cover_a_failure(tmp_path, monkeypatch):
    h = make_hub(tmp_path, printers=["Left", "Right"])
    h.cfg.update({"active_product": "photo_4x6"})  # 1 piece per sheet = 1 job per photo
    used, lock = [], threading.Lock()

    def slow_print(path, printer, title, scale, **kw):
        with lock:
            used.append(printer)
        time.sleep(0.4)

    monkeypatch.setattr(h.queue.backend(), "print_image", slow_print)
    try:
        for i in range(6):
            h.ingestor.submit_bytes(jpeg_bytes(color=(i * 30, 50, 90)), "cam", f"{i}.jpg")
        wait_for(lambda: len(h.db.jobs(status="done")) == 6, timeout=30)
        assert {"Left", "Right"} <= set(used), used  # both printers were busy

        # now "Left" breaks: its sheet must come out of "Right"
        def left_broken(path, printer, title, scale, **kw):
            if printer == "Left":
                raise RuntimeError("Ribbon out")
            used.append(printer)

        monkeypatch.setattr(h.queue.backend(), "print_image", left_broken)
        h.queue.resume_printer("Right")
        h.queue.pause_printer("Right")  # make sure Left takes the next sheet first
        h.ingestor.submit_bytes(jpeg_bytes(color=(1, 2, 3)), "cam", "x.jpg")
        wait_for(lambda: h.queue.printers["Left"].paused)
        h.queue.resume_printer("Right")
        wait_for(lambda: len(h.db.jobs(status="done")) == 7)
        assert h.db.jobs(limit=1)[0]["printer"] == "Right"
    finally:
        h.stop()


def test_product_per_photo_and_report(tmp_path):
    h = make_hub(tmp_path, mode="approve")
    h.cfg.update({"products": {"magnet_2x3_4x6": {"price": 150}, "photo_4x6": {"price": 100}}})
    try:
        with TestClient(create_app(h)) as c:
            ids = []
            for i in range(2):
                r = c.post("/api/upload", data={"device": "Asha"},
                           files=[("files", (f"{i}.jpg", jpeg_bytes(1200, 1800, color=(i * 90, 20, 20)), "image/jpeg"))])
                ids.append(r.json()["results"][0]["id"])
            for pid in ids:
                wait_for(lambda pid=pid: h.db.photo(pid)["status"] == "ready")
            # photo 2 becomes a 4x6 print
            assert c.post(f"/api/photos/{ids[1]}/product", json={"product": "photo_4x6"}).status_code == 200
            wait_for(lambda: h.db.photo(ids[1])["product"] == "photo_4x6" and h.db.photo(ids[1])["status"] == "ready")
            from PIL import Image
            wait_for(lambda: Image.open(h.db.photo(ids[1])["processed_path"]).size == (1200, 1800))
            # 4 magnets of photo 1 fill a 2x3 sheet; photo 2 prints alone on its own sheet
            c.post(f"/api/photos/{ids[0]}/print", json={"copies": 4})
            c.post(f"/api/photos/{ids[1]}/print", json={"copies": 1})
            wait_for(lambda: len(h.db.jobs(status="done")) == 2)
            products = sorted(j["product"] for j in h.db.jobs(status="done"))
            assert products == ["magnet_2x3_4x6", "photo_4x6"]
            rep = c.get("/api/report").json()
            assert rep["pieces"] == 5 and rep["amount"] == 4 * 150 + 100
            assert rep["sources"][0]["source"] == "phone:Asha"
            csv_text = c.get("/api/report.csv").text
            assert "TOTAL" in csv_text and "700" in csv_text
    finally:
        h.stop()


def test_dashboard_pin(tmp_path):
    h = make_hub(tmp_path)
    h.cfg.update({"server": {"dashboard_pin": "2468"}})
    try:
        with TestClient(create_app(h)) as c:
            assert c.get("/", follow_redirects=False).status_code == 303
            assert c.get("/api/state").status_code == 401
            assert c.get("/media/thumb/1").status_code == 401
            # phones can still send photos
            assert c.get("/up").status_code == 200
            r = c.post("/api/upload", data={"device": "p"}, files=[("files", ("a.jpg", jpeg_bytes(400, 600), "image/jpeg"))])
            assert r.status_code == 200
            # live updates are refused without the PIN
            try:
                with c.websocket_connect("/ws") as ws:
                    ws.receive_text()
                ok = True
            except Exception:  # noqa: BLE001
                ok = False
            assert not ok
            assert c.post("/login", data={"pin": "0000"}, follow_redirects=False).status_code == 401
            r = c.post("/login", data={"pin": "2468"}, follow_redirects=False)
            assert r.status_code == 303
            assert c.get("/api/state").status_code == 200
            with c.websocket_connect("/ws"):
                pass
            c.post("/logout")
            c.cookies.clear()
            assert c.get("/api/state").status_code == 401
    finally:
        h.stop()


def test_new_event_and_switch_back(tmp_path):
    h = make_hub(tmp_path)
    try:
        with TestClient(create_app(h)) as c:
            h.ingestor.submit_bytes(jpeg_bytes(), "cam", "old.jpg")
            wait_for(lambda: h.db.photos(status="printed"))
            first = h.cfg.event_dir().name
            r = c.post("/api/events", json={"name": "Sharma Wedding"})
            assert r.status_code == 200
            assert h.cfg.event_dir().name.endswith("Sharma_Wedding")
            assert h.cfg.get("event.name") == "Sharma Wedding"
            assert c.get("/api/state").json()["photos"] == []
            # the hot folder now feeds the new event
            (h.cfg.resolve("hot") / "new.jpg").write_bytes(jpeg_bytes(color=(5, 200, 5)))
            wait_for(lambda: h.db.photos(status="printed"))
            evs = c.get("/api/events").json()["events"]
            assert len(evs) == 2 and sum(e["current"] for e in evs) == 1
            assert c.post("/api/events/switch", json={"folder": "../../etc"}).status_code == 404
            assert c.post("/api/events/switch", json={"folder": first}).status_code == 200
            assert h.cfg.event_dir().name == first
            photos = c.get("/api/state").json()["photos"]
            assert len(photos) == 1 and photos[0]["orig_name"] == "old.jpg"
    finally:
        h.stop()
