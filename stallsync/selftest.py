"""`StallSync.exe --smoke-test result.json`: proves a build works on this machine.

Used by the Windows build on GitHub before an installer is published. It runs the
real app on spare ports in a temporary folder, sends photos in through the hot
folder and FTP, prints a sheet (save-only), and on Windows also prints that sheet
to "Microsoft Print to PDF" to test the real Windows printing code.
"""
from __future__ import annotations

import ftplib
import io
import json
import socket
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from pathlib import Path


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _jpeg(color=(200, 90, 40)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1800, 1200), color).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _wait(fn, timeout=40.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    raise TimeoutError("timed out")


def smoke_test(result_path: str) -> int:
    from . import __version__, imaging
    from .config import Config
    from .main import Hub
    from .printing import make_backend

    checks: dict = {"version": __version__, "platform": sys.platform}
    errors: list[str] = []
    hub = server = None
    try:
        home = Path(tempfile.mkdtemp(prefix="stallsync-smoke-"))
        cfg = Config(home / "config.yaml")  # a fresh config with all defaults
        web_port, ftp_port = _free_port(), _free_port()
        p1 = _free_port()
        cfg.update({
            "server": {"port": web_port},
            "print": {"backend": "folder", "batch_wait_sec": 0.5, "batch_timer": True, "auto_print_full": True},
            "sources": {"ftp": {"port": ftp_port, "passive_ports": [p1, p1 + 20]}},
            "update": {"auto_check": False},
        })
        checks["defaults_products"] = sorted(cfg.get("products"))
        checks["face_detection"] = imaging.HAVE_CV2

        hub = Hub(cfg)
        hub.start_background()
        import uvicorn

        from .server import create_app

        server = uvicorn.Server(uvicorn.Config(create_app(hub), host="127.0.0.1", port=web_port,
                                               log_level="warning", log_config=None))
        threading.Thread(target=server.run, daemon=True).start()
        _wait(lambda: server.started, 20)
        with urllib.request.urlopen(f"http://127.0.0.1:{web_port}/api/ping", timeout=5) as r:
            checks["ping"] = json.load(r)

        # HTTPS for the phones' live camera, with the certificate the app makes itself
        import ssl

        from .tls import ensure_cert

        pair = ensure_cert(home / "tls", ["127.0.0.1"])
        if not pair:
            raise RuntimeError("HTTPS certificate could not be made (cryptography missing)")
        https_port = _free_port()
        https = uvicorn.Server(uvicorn.Config(create_app(hub), host="127.0.0.1", port=https_port, log_level="warning",
                                              log_config=None, ssl_certfile=str(pair[0]), ssl_keyfile=str(pair[1])))
        threading.Thread(target=https.run, daemon=True).start()
        _wait(lambda: https.started, 20)
        ctx = ssl.create_default_context(cafile=str(pair[0]))
        with urllib.request.urlopen(f"https://127.0.0.1:{https_port}/up", timeout=5, context=ctx) as r:
            checks["https_camera_page"] = r.status == 200 and b"openCam" in r.read()
        https.should_exit = True

        # hot folder -> processed -> sheet
        (cfg.resolve("hotfolder") / "IMG_0001.JPG").write_bytes(_jpeg())
        _wait(lambda: hub.db.photos())
        ftp = ftplib.FTP()
        ftp.connect("127.0.0.1", ftp_port, timeout=10)
        ftp.login("cam1", "1234")
        ftp.storbinary("STOR IMG_0002.JPG", io.BytesIO(_jpeg((30, 120, 200))))
        ftp.quit()
        _wait(lambda: len(hub.db.photos()) == 2)
        _wait(lambda: hub.db.jobs(status="done"))
        job = hub.db.jobs(status="done")[0]
        from PIL import Image

        sheet = Image.open(job["sheet_path"])
        checks["sheet_px"] = list(sheet.size)
        checks["sheet_pieces"] = len(job["photo_ids"])
        pdf = hub.queue.sheet_pdf(job["id"])  # 3.4: every sheet as a PDF
        checks["sheet_pdf_bytes"] = pdf.stat().st_size if pdf else 0
        if not pdf or not pdf.read_bytes().startswith(b"%PDF"):
            raise RuntimeError("sheet PDF missing")
        # 3.4: the customers' internet server (127.0.0.1 only) shows their page and nothing else
        from urllib.error import HTTPError

        iport = hub.internet._ensure_server()
        with urllib.request.urlopen(f"http://127.0.0.1:{iport}/c", timeout=5) as r:
            page_ok = r.status == 200
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{iport}/api/settings", timeout=5)
            hidden = False
        except HTTPError as e:
            hidden = e.code == 404
        checks["internet_page"] = page_ok and hidden

        # 3.3: every bundled design renders with its bundled fonts, the customer page and the poster work
        from . import designs

        fonts = {f["id"] for f in designs.font_list()}
        missing = sorted({t["font"] for d in designs.list_designs() for t in d["texts"]} - fonts)
        if missing:
            raise RuntimeError(f"fonts missing from the build: {missing}")
        checks["designs"] = len(designs.list_designs())
        checks["fonts"] = len(fonts)
        im = designs.render(designs.get_design("doodle-love"), designs.sample_photo(), (600, 600), {"name": "Test"})
        checks["design_px"] = list(im.size)
        with urllib.request.urlopen(f"http://127.0.0.1:{web_port}/c", timeout=5) as r:
            checks["customer_page"] = r.status == 200 and b"Send" in r.read()
        with urllib.request.urlopen(f"http://127.0.0.1:{web_port}/api/customer/config", timeout=10) as r:
            checks["customer_designs"] = len(json.load(r)["designs"])
        from . import poster

        checks["poster_px"] = list(poster.render("http://127.0.0.1/c", ("DearMoments", "1234")).size)

        # real Windows printing, to a PDF file
        if sys.platform == "win32":
            backend = make_backend("windows")
            printers = backend.list_printers()
            checks["printers"] = printers
            pdf_printer = next((p for p in printers if "pdf" in p.lower() and "microsoft" in p.lower()), None)
            if pdf_printer:
                out = home / "sheet.pdf"
                checks["caps"] = backend.caps(pdf_printer)
                backend.print_image(Path(job["sheet_path"]), pdf_printer, "Dear Moments self-test", "fill",
                                    paper=hub.queue.paper_for(cfg.product()), output=str(out),
                                    options={"quality": "high", "color": "color", "scale_x_pct": 100.5, "offset_x_mm": 0.5})
                _wait(lambda: out.exists() and out.stat().st_size > 1000, 60)
                checks["pdf_bytes"] = out.stat().st_size
            else:
                checks["pdf_bytes"] = "skipped: no Microsoft Print to PDF on this machine"
    except Exception as e:  # noqa: BLE001
        errors.append(f"{type(e).__name__}: {e}")
        errors.append(traceback.format_exc())
    finally:
        if server is not None:
            server.should_exit = True
        if hub is not None:
            try:
                hub.stop()
            except Exception:  # noqa: BLE001
                pass
    result = {"ok": not errors, "checks": checks, "errors": errors}
    Path(result_path).write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    return 0 if not errors else 1
