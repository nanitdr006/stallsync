"""Web server: dashboard, phone upload page, JSON API and live WebSocket."""
from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import shutil
from pathlib import Path

import qrcode
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, imaging
from .config import CROP_MODES, PRESETS, ConfigError, product_problems, resource_dir
from .ingest import safe_name

log = logging.getLogger("stallsync.server")

MAX_UPLOAD = 60 * 1024 * 1024
NO_CACHE = {"Cache-Control": "no-store"}


def create_app(hub) -> FastAPI:
    """`hub` is the running stallsync.main.Hub (config, db, bus, queue, ingestor, dirs)."""
    cfg, db, bus = hub.cfg, hub.db, hub.bus

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        bus.attach(asyncio.get_running_loop())
        yield

    app = FastAPI(title="StallSync", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)
    web = resource_dir() / "web"
    app.mount("/static", StaticFiles(directory=str(web)), name="static")

    # ---- pages ----------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    async def dashboard():
        return FileResponse(web / "dashboard.html", headers=NO_CACHE)

    @app.get("/up", response_class=HTMLResponse)
    async def upload_page():
        return FileResponse(web / "upload.html", headers=NO_CACHE)

    # ---- state ----------------------------------------------------------
    def settings_payload() -> dict:
        snap = cfg.snapshot()
        return {
            "config": snap,
            "crop_modes": list(CROP_MODES),
            "presets": list(PRESETS),
            "slots": imaging.sheet_slots(cfg.product()),
        }

    @app.get("/api/state")
    async def state():
        return JSONResponse({
            "version": __version__,
            "event": cfg.get("event"),
            "mode": cfg.get("print.mode"),
            "active_product": cfg.get("active_product"),
            "products": {k: v.get("label", k) for k, v in cfg.get("products").items()},
            "photos": db.photos(limit=300),
            "jobs": db.jobs(limit=30),
            "devices": db.devices(),
            "queue": hub.queue.state(),
            "stats": db.stats(),
            "urls": hub.urls(),
            "ftp": {"enabled": cfg.get("sources.ftp.enabled"), "port": cfg.get("sources.ftp.port"),
                    "users": list((cfg.get("sources.ftp.users") or {}).keys())},
            "hot_folders": [str(cfg.resolve(f)) for f in cfg.get("sources.hot_folders", [])],
            "wifi": bool(cfg.get("network.wifi_ssid")),
        }, headers=NO_CACHE)

    @app.get("/api/photos")
    async def photos(limit: int = 300, status: str | None = None):
        return db.photos(limit=limit, status=status)

    # ---- media ----------------------------------------------------------
    @app.get("/media/sheet/{jid}")
    async def sheet(jid: int):
        j = db.job(jid)
        if not j or not j.get("sheet_path") or not Path(j["sheet_path"]).exists():
            raise HTTPException(404)
        return FileResponse(j["sheet_path"], headers=NO_CACHE)

    @app.get("/media/{kind}/{pid}")
    async def media(kind: str, pid: int):
        p = db.photo(pid)
        if not p:
            raise HTTPException(404)
        if kind == "thumb":
            path = p.get("thumb_path")
        elif kind == "processed":
            path = p.get("processed_path")
        elif kind == "original":
            path = p.get("orig_path")
        elif kind == "preview":
            path = str(hub.dirs["previews"] / f"{pid:05d}.jpg")
            if not Path(path).exists():
                await run_in_threadpool(imaging.make_preview, Path(p["orig_path"]), Path(path))
        else:
            raise HTTPException(404)
        if not path or not Path(path).exists():
            raise HTTPException(404, "not ready yet")
        return FileResponse(path, headers=NO_CACHE)

    # ---- upload from phones ----------------------------------------------
    @app.post("/api/upload")
    async def upload(files: list[UploadFile] = File(...), device: str = Form("phone")):
        if not cfg.get("sources.upload.enabled", True):
            raise HTTPException(403, "Phone upload is turned off in settings")
        source = "phone:" + (safe_name(device, 24) or "phone")
        results = []
        for f in files:
            data = await f.read()
            if len(data) > MAX_UPLOAD:
                results.append({"name": f.filename, "ok": False, "error": "file too big"})
                continue
            name = f.filename or "photo.jpg"
            if not hub.ingestor.accepts(name):
                ctype = (f.content_type or "").lower()
                if ctype.startswith("image/"):
                    name = Path(name).stem + ".jpg"
                else:
                    results.append({"name": f.filename, "ok": False, "error": "not a photo"})
                    continue
            pid, new = await run_in_threadpool(hub.ingestor.submit_bytes, data, source, name)
            results.append({"name": f.filename, "ok": True, "id": pid, "duplicate": not new})
        return {"results": results}

    @app.get("/api/upload/config")
    async def upload_config():
        return {"max_side": int(cfg.get("sources.upload.max_side", 2400)),
                "quality": float(cfg.get("sources.upload.jpeg_quality", 90)) / 100,
                "event": cfg.get("event.name"),
                "enabled": bool(cfg.get("sources.upload.enabled", True))}

    # ---- photo actions ---------------------------------------------------
    def need_photo(pid: int) -> dict:
        p = db.photo(pid)
        if not p:
            raise HTTPException(404, "photo not found")
        return p

    @app.post("/api/photos/{pid}/print")
    async def print_photo(pid: int, body: dict | None = None):
        p = need_photo(pid)
        if not p.get("processed_path"):
            raise HTTPException(409, "photo is still being processed")
        copies = int((body or {}).get("copies", 1))
        await run_in_threadpool(hub.queue.add, pid, copies)
        return {"ok": True}

    @app.post("/api/photos/{pid}/reject")
    async def reject(pid: int):
        need_photo(pid)
        hub.queue.remove_photo(pid)
        db.update_photo(pid, status="rejected")
        bus.publish("photo", photo=db.photo(pid))
        return {"ok": True}

    @app.post("/api/photos/{pid}/restore")
    async def restore(pid: int):
        p = need_photo(pid)
        db.update_photo(pid, status="printed" if p.get("prints") else "ready")
        bus.publish("photo", photo=db.photo(pid))
        return {"ok": True}

    @app.post("/api/photos/{pid}/crop")
    async def crop(pid: int, body: dict):
        p = need_photo(pid)
        c = body.get("crop")
        if c is not None:
            if len(c) != 4 or any(not (0 <= float(v) <= 1.0001) for v in c):
                raise HTTPException(400, "crop must be [x, y, w, h] between 0 and 1")
            c = [float(v) for v in c]
        db.update_photo(pid, crop=c)
        if p["status"] == "error":
            db.update_photo(pid, status="ready")
        hub.ingestor.reprocess(pid, print_copies=int(body.get("print_copies", 0)))
        return {"ok": True}

    @app.post("/api/photos/reprocess_waiting")
    async def reprocess_waiting():
        """Apply new frame / colour / text settings to photos not printed yet."""
        n = 0
        for p in db.photos(limit=2000):
            if p["status"] in ("ready", "error"):
                db.update_photo(p["id"], product=cfg.get("active_product"), status="ready")
                hub.ingestor.reprocess(p["id"])
                n += 1
        return {"ok": True, "count": n}

    # ---- queue -----------------------------------------------------------
    @app.post("/api/queue/{action}")
    async def queue_action(action: str):
        q = hub.queue
        if action == "flush":
            q.flush()
        elif action == "pause":
            q.pause()
        elif action == "resume":
            q.resume()
        else:
            raise HTTPException(404)
        return q.state()

    @app.post("/api/jobs/{jid}/{action}")
    async def job_action(jid: int, action: str):
        if action == "retry":
            hub.queue.retry(jid)
        elif action == "cancel":
            hub.queue.cancel(jid)
        else:
            raise HTTPException(404)
        return {"ok": True}

    # ---- settings --------------------------------------------------------
    @app.get("/api/settings")
    async def get_settings():
        return settings_payload()

    @app.post("/api/settings")
    async def set_settings(changes: dict):
        try:
            await run_in_threadpool(cfg.update, changes)
        except ConfigError as e:
            raise HTTPException(400, str(e))
        hub.queue.publish_state()
        bus.publish("settings", settings=settings_payload())
        return settings_payload()

    @app.post("/api/products/check")
    async def check_product(product: dict):
        return {"problems": product_problems(product)}

    @app.get("/api/printers")
    async def printers():
        b = hub.queue.backend()
        return {"backend": b.name, "printers": await run_in_threadpool(b.list_printers),
                "default": await run_in_threadpool(b.default_printer)}

    @app.get("/api/templates")
    async def templates():
        base = cfg.path.resolve().parent
        tdir = base / "templates"
        return sorted(str(p.relative_to(base)).replace("\\", "/") for p in tdir.glob("*.png"))

    @app.post("/api/templates")
    async def upload_template(file: UploadFile = File(...)):
        if not (file.filename or "").lower().endswith(".png"):
            raise HTTPException(400, "Frame templates must be PNG files with a transparent photo area")
        base = cfg.path.resolve().parent
        dest = base / "templates" / (safe_name(Path(file.filename).stem) + ".png")
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = await file.read()
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(data)
        try:
            from PIL import Image

            Image.open(tmp).verify()
        except Exception:  # noqa: BLE001
            tmp.unlink(missing_ok=True)
            raise HTTPException(400, "That file is not a valid PNG image")
        shutil.move(tmp, dest)
        return {"path": str(dest.relative_to(base)).replace("\\", "/")}

    # ---- QR codes --------------------------------------------------------
    def qr_png(text: str) -> Response:
        img = qrcode.make(text, box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return Response(buf.getvalue(), media_type="image/png", headers=NO_CACHE)

    @app.get("/qr/upload.png")
    async def qr_upload():
        return qr_png(hub.urls()["upload"])

    @app.get("/qr/wifi.png")
    async def qr_wifi():
        ssid = cfg.get("network.wifi_ssid") or ""
        pw = cfg.get("network.wifi_password") or ""
        esc = lambda s: "".join("\\" + c if c in '\\;,:"' else c for c in s)  # noqa: E731
        return qr_png(f"WIFI:T:{'WPA' if pw else 'nopass'};S:{esc(ssid)};P:{esc(pw)};;")

    # ---- live updates ----------------------------------------------------
    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        await sock.accept()
        q = bus.subscribe()
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=20)
                    await sock.send_text(msg)
                except asyncio.TimeoutError:
                    await sock.send_text('{"type":"ping"}')
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            bus.unsubscribe(q)

    return app
