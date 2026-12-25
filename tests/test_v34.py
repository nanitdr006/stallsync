"""3.4: original photo quality, sheets as PDF, quick printing, customers over mobile data."""
import asyncio
import hashlib
import io
import os
import re
import sys
import threading
import time

import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image

from stallsync import pdfsheet
from stallsync.config import Config
from stallsync.events import EventBus
from stallsync.internet import InternetLink, RateLimit
from stallsync.server import create_app
from test_phase2 import make_hub
from test_stallsync import jpeg_bytes, wait_for


@pytest.fixture
def hub(tmp_path):
    h = make_hub(tmp_path)
    yield h
    h.stop()


# ---- quality ------------------------------------------------------------------
def test_phones_send_originals_and_the_laptop_keeps_them_untouched(hub):
    with TestClient(create_app(hub)) as c:
        assert c.get("/api/upload/config").json()["max_side"] == 0  # the phone page sends the original
        assert c.get("/api/customer/config").json()["max_side"] == 0
        big = jpeg_bytes(4000, 3000, color=(30, 140, 90))
        r = c.post("/api/customer/upload", files={"file": ("IMG_1.jpg", big, "image/jpeg")}, data={"name": "Asha"})
        pid = r.json()["id"]
        assert wait_for(lambda: hub.db.photo(pid)["status"] in ("ready", "queued"), 20)
        p = hub.db.photo(pid)
        with open(p["orig_path"], "rb") as f:
            assert hashlib.sha1(f.read()).hexdigest() == hashlib.sha1(big).hexdigest()  # byte for byte
        with Image.open(p["processed_path"]) as im:
            q = im.quantization  # JPEG quality 100: every table entry is 1
            assert all(v == 1 for table in q.values() for v in table)


def test_old_configs_stop_shrinking_phone_photos(tmp_path):
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(
        {"config_version": 3, "sources": {"upload": {"max_side": 2400}}}))
    cfg = Config(tmp_path / "config.yaml")
    assert cfg.get("sources.upload.max_side") == 0 and cfg.get("config_version") == 4
    (tmp_path / "b.yaml").write_text(yaml.safe_dump({"config_version": 3, "sources": {"upload": {"max_side": 3000}}}))
    assert Config(tmp_path / "b.yaml").get("sources.upload.max_side") == 3000  # a deliberate choice stays


# ---- PDF ----------------------------------------------------------------------
def test_pdf_holds_the_printed_jpeg_unchanged_at_paper_size(tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (2481, 3508), (250, 240, 230)).save(buf, "JPEG", quality=100, dpi=(300, 300))
    data = buf.getvalue()
    pdf = pdfsheet.jpeg_to_pdf(data)
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert data in pdf  # same bytes: no second compression
    box = [float(v) for v in re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", pdf).groups()]
    assert abs(box[0] - 595.4) < 1 and abs(box[1] - 842.0) < 1  # A4 in points
    xref = int(re.search(rb"startxref\n(\d+)", pdf).group(1))
    assert pdf[xref:xref + 4] == b"xref"


def test_every_printed_sheet_gets_a_pdf_to_download(hub):
    hub.cfg.update({"active_product": "photo_4x6"})  # one photo = one sheet
    with TestClient(create_app(hub)) as c:
        r = c.post("/api/upload", files=[("files", ("a.jpg", jpeg_bytes(1800, 1200), "image/jpeg"))], data={"device": "t"})
        pid = r.json()["results"][0]["id"]
        assert wait_for(lambda: hub.db.jobs(status="done"), 20)
        job = hub.db.jobs(status="done")[0]
        assert wait_for(lambda: os.path.exists(job["sheet_path"][:-4] + ".pdf"), 10)
        r = c.get(f"/api/jobs/{job['id']}/sheet.pdf")
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
        assert "attachment" in r.headers["content-disposition"] and ".pdf" in r.headers["content-disposition"]
        with open(job["sheet_path"], "rb") as f:
            assert f.read() in r.content
        assert c.get("/api/jobs/99999/sheet.pdf").status_code == 404
        assert pid


def test_a_waiting_sheet_downloads_as_pdf_without_printing(hub):
    hub.cfg.update({"print": {"mode": "approve"}, "active_product": "magnet_2x2_a4"})
    with TestClient(create_app(hub)) as c:
        r = c.post("/api/upload", files=[("files", ("a.jpg", jpeg_bytes(1500, 1500), "image/jpeg"))], data={"device": "t"})
        pid = r.json()["results"][0]["id"]
        assert wait_for(lambda: hub.db.photo(pid)["status"] == "ready", 20)
        assert c.get("/api/sheet/pdf", params={"product": "magnet_2x2_a4"}).status_code == 404  # empty
        c.post(f"/api/photos/{pid}/print", json={})
        assert wait_for(lambda: hub.queue.pending.get("magnet_2x2_a4"), 10)
        r = c.get("/api/sheet/pdf", params={"product": "magnet_2x2_a4", "sheet": 0})
        assert r.status_code == 200 and r.content.startswith(b"%PDF")
        assert not hub.db.jobs()  # nothing printed


def test_print_starts_at_once_and_prints_from_memory(hub, monkeypatch):
    hub.cfg.update({"print": {"mode": "approve"}, "active_product": "magnet_2x2_a4"})
    sent = []
    real = hub.queue.backend()

    def fake_print(path, printer, title, scale, **kw):
        sent.append((time.time(), kw.get("image")))

    monkeypatch.setattr(real, "print_image", fake_print)
    monkeypatch.setattr(hub.queue, "backend", lambda: real)
    with TestClient(create_app(hub)) as c:
        ids = []
        for i in range(3):
            r = c.post("/api/upload", files=[("files", (f"{i}.jpg", jpeg_bytes(1200, 1200, color=(i * 60, 90, 120)), "image/jpeg"))],
                       data={"device": "t"})
            ids.append(r.json()["results"][0]["id"])
        assert wait_for(lambda: all(hub.db.photo(i)["status"] == "ready" for i in ids), 20)
        for i in ids:
            c.post(f"/api/photos/{i}/print", json={})
        assert wait_for(lambda: len(hub.queue.pending.get("magnet_2x2_a4") or []) == 3, 10)
        t0 = time.time()
        c.post("/api/queue/flush", json={"product": "magnet_2x2_a4"})
        assert wait_for(lambda: sent, 10)
        assert sent[0][0] - t0 < 1.5, f"took {sent[0][0] - t0:.2f}s"
        assert isinstance(sent[0][1], Image.Image)  # the sheet came straight from memory


# ---- customers over mobile data -----------------------------------------------
def test_internet_server_shows_only_the_customer_page(hub):
    with TestClient(create_app(hub, public_only=True)) as c:
        r = c.get("/", follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "/c"
        assert c.get("/c").status_code == 200
        assert c.get("/api/customer/config").status_code == 200
        assert c.get("/static/brand/logo.png").status_code == 200
        for path in ("/api/settings", "/api/photos", "/api/state", "/media/thumb/1", "/static/dashboard.js",
                     "/up", "/login", "/api/poster.png", "/qr/customer.png", "/api/designs", "/ws"):
            assert c.get(path).status_code == 404, path
        assert c.post("/api/upload", files=[("files", ("a.jpg", b"x", "image/jpeg"))]).status_code == 404
        r = c.post("/api/customer/upload", files={"file": ("a.jpg", jpeg_bytes(800, 600), "image/jpeg")},
                   data={"name": "Ravi"}, headers={"CF-Connecting-IP": "203.0.113.5"})
        assert r.status_code == 200
        assert hub.db.photo(r.json()["id"])["source"] == "customer:Ravi"


def test_rate_limit_per_phone():
    rl = RateLimit(3, 60)
    assert [rl.allow("a") for _ in range(4)] == [True, True, True, False]
    assert rl.allow("b")


FAKE = r'''import sys, time
print("2026-12-25T10:00:00Z INF Requesting new quick Tunnel on trycloudflare.com...", flush=True)
print("2026-12-25T10:00:01Z INF |  https://sunny-magnet-photos-test.trycloudflare.com  |", flush=True)
print("2026-12-25T10:00:02Z INF Registered tunnel connection connIndex=0 location=bom01 protocol=quic", flush=True)
assert "--url" in sys.argv
time.sleep(60)
'''


def test_internet_link_comes_online_with_a_public_qr(hub, tmp_path):
    fake = tmp_path / "fake_cloudflared.py"
    fake.write_text(FAKE)
    link = hub.internet
    link.binary = lambda: sys.executable

    def cmd(exe, port):
        assert port > 0
        return [sys.executable, str(fake), "--url", f"http://127.0.0.1:{port}"]

    link._command = cmd
    with TestClient(create_app(hub)) as c:
        r = c.post("/api/internet", json={"enabled": True, "mode": "quick"})
        assert r.status_code == 200
        assert wait_for(lambda: link.state == "online", 15), link.error
        assert link.public_url() == "https://sunny-magnet-photos-test.trycloudflare.com/c"
        info = c.get("/api/state").json()["internet"]
        assert info["state"] == "online" and info["url"].endswith("/c")
        assert c.get("/qr/customer.png", params={"link": "internet"}).headers["content-type"] == "image/png"
        assert c.get("/api/poster.png", params={"link": "internet"}).status_code == 200
        # the local customer-only server answers on 127.0.0.1
        import urllib.request

        with urllib.request.urlopen(f"http://127.0.0.1:{link.port}/c", timeout=5) as resp:
            assert resp.status == 200
        with pytest.raises(Exception):
            urllib.request.urlopen(f"http://127.0.0.1:{link.port}/api/settings", timeout=5)
        r = c.post("/api/internet", json={"enabled": False})
        assert r.json()["state"] == "off" and link.proc is None
        assert c.get("/qr/customer.png", params={"link": "internet"}).status_code == 404


def test_own_tunnel_needs_token_and_address(hub):
    with TestClient(create_app(hub)) as c:
        assert c.post("/api/internet", json={"enabled": True, "mode": "token"}).status_code == 400
        assert not hub.internet.info()["enabled"]


def test_no_internet_message_is_friendly():
    from stallsync.internet import friendly_error

    msg = friendly_error('ERR failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel": dial tcp: '
                         "lookup api.trycloudflare.com: no such host", 1)
    assert "no internet" in msg.lower() and "tethering" in msg.lower()


# ---- live updates reach every server ------------------------------------------
def test_event_bus_delivers_to_clients_of_every_server():
    bus = EventBus()
    got = {"a": [], "b": []}
    ready = threading.Barrier(3)

    def server(name):
        async def main():
            q = bus.subscribe()
            bus.attach(asyncio.get_running_loop())
            ready.wait()
            got[name].append(await asyncio.wait_for(q.get(), 5))
        asyncio.run(main())

    ts = [threading.Thread(target=server, args=(n,)) for n in ("a", "b")]
    for t in ts:
        t.start()
    ready.wait()
    time.sleep(0.1)
    bus.publish("photo", id=7)
    for t in ts:
        t.join(6)
    assert got["a"] and got["b"] and '"id": 7' in got["a"][0]
