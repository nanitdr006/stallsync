"""Web server: dashboard, phone upload page, JSON API and live WebSocket."""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import hashlib
import hmac
import io
import logging
import re
import secrets
import shutil
from pathlib import Path

import qrcode
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, imaging
from .config import CROP_MODES, PRESETS, ConfigError, normalize_product, product_problems, resource_dir
from .layout import compute_layout, preset_list
from .ingest import safe_name
from .report import build_report, list_events, report_csv

log = logging.getLogger("stallsync.server")

MAX_UPLOAD = 60 * 1024 * 1024
NO_CACHE = {"Cache-Control": "no-store"}
COOKIE = "stallsync_auth"
# reachable without the dashboard PIN (phones / customers)
PUBLIC_EXACT = {"/up", "/api/upload", "/api/upload/config", "/login", "/favicon.ico", "/icon.png", "/api/ping"}
PUBLIC_PREFIX = ("/static/",)

LOGIN_HTML = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><link rel="icon" href="/icon.png">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Dear Moments - PIN</title>
<link rel="stylesheet" href="/static/style.css"></head>
<body class="login-page">
<form method="post" action="/login" class="login-card">
<img src="/static/brand/logo.png" alt="Dear Moments" class="login-logo">
<label class="field"><span>Dashboard PIN</span>
<input type="password" name="pin" inputmode="numeric" autofocus autocomplete="current-password" class="pin-input"></label>
<p class="problem">{error}</p>
<button class="primary big">Open dashboard</button>
<p class="muted small">Sending photos from a phone? Open <a href="/up">/up</a> instead.</p>
</form></body></html>"""


def create_app(hub) -> FastAPI:
    """`hub` is the running stallsync.main.Hub. Use hub.db / hub.queue / hub.ingestor
    at call time: they are replaced when the operator switches events."""
    cfg, bus = hub.cfg, hub.bus

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        bus.attach(asyncio.get_running_loop())
        yield

    app = FastAPI(title="Dear Moments", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)
    web = resource_dir() / "web"
    app.mount("/static", StaticFiles(directory=str(web)), name="static")

    def build_id() -> str:
        """Changes whenever the app or its web files change (version + file times and sizes)."""
        h = hashlib.sha1(__version__.encode())
        for f in sorted(web.glob("*.*")):
            st = f.stat()
            h.update(f"{f.name}:{st.st_mtime_ns}:{st.st_size}".encode())
        return h.hexdigest()[:10]

    STATIC_REF = re.compile(r'((?:href|src)=")(/static/[^"?#]+)(")')

    def page(html: str) -> HTMLResponse:
        """Serve a page whose /static/ links carry the build id, so a new version can never
        run with the browser's cached copy of the old style.css / dashboard.js."""
        b = build_id()
        html = STATIC_REF.sub(lambda m: f"{m.group(1)}{m.group(2)}?v={b}{m.group(3)}", html)
        html = html.replace("<head>", f'<head><meta name="build" content="{b}">', 1)
        return HTMLResponse(html, headers=NO_CACHE)

    # ---- dashboard PIN ----------------------------------------------------
    secret_file = cfg.path.resolve().parent / ".stallsync_secret"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(32))
    secret = secret_file.read_text().strip().encode()

    def pin() -> str:
        return str(cfg.get("server.dashboard_pin") or "").strip()

    def token_for(p: str) -> str:
        return hmac.new(secret, p.encode(), hashlib.sha256).hexdigest() if p else ""

    def authed(cookies) -> bool:
        p = pin()
        return not p or hmac.compare_digest(cookies.get(COOKIE, ""), token_for(p))

    def set_auth_cookie(resp: Response, p: str) -> None:
        resp.set_cookie(COOKIE, token_for(p), max_age=60 * 60 * 24 * 30, httponly=True, samesite="lax")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIX) or authed(request.cookies):
            resp = await call_next(request)
            if path.startswith("/static/"):  # always ask before reusing a saved copy (cheap: 304)
                resp.headers["Cache-Control"] = "no-cache"
            return resp
        if path.startswith(("/api/", "/media/", "/qr/")):
            return JSONResponse({"detail": "Dashboard PIN needed"}, status_code=401)
        return RedirectResponse("/login", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        if not pin() or authed(request.cookies):
            return RedirectResponse("/", status_code=303)
        return page(LOGIN_HTML.replace("{error}", ""))

    @app.post("/login")
    async def login(pin_in: str = Form("", alias="pin")):
        p = pin()
        if not p or hmac.compare_digest(pin_in.strip().encode(), p.encode()):
            resp = RedirectResponse("/", status_code=303)
            set_auth_cookie(resp, p)
            return resp
        await asyncio.sleep(1.0)  # slows down guessing
        resp = page(LOGIN_HTML.replace("{error}", "Wrong PIN"))
        resp.status_code = 401
        return resp

    @app.post("/logout")
    async def logout():
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE)
        return resp

    @app.get("/api/ping")
    async def ping():
        return {"app": "stallsync", "version": __version__}

    @app.get("/favicon.ico")
    @app.get("/icon.png")
    async def favicon():
        from .icon import png_bytes

        return Response(png_bytes(64), media_type="image/png", headers={"Cache-Control": "max-age=86400"})

    # ---- pages ----------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    async def dashboard():
        return page((web / "dashboard.html").read_text(encoding="utf-8"))

    @app.get("/up", response_class=HTMLResponse)
    async def upload_page():
        return page((web / "upload.html").read_text(encoding="utf-8"))

    # ---- state ----------------------------------------------------------
    def settings_payload() -> dict:
        return {
            "config": cfg.snapshot(),
            "crop_modes": list(CROP_MODES),
            "presets": list(PRESETS),
            "slots": imaging.sheet_slots(cfg.product()),
        }

    def products_info() -> dict:
        out = {}
        for k, v in cfg.get("products").items():
            lay = compute_layout(v)
            out[k] = {"label": v.get("label", k), "size_in": v.get("size_in"), "price": v.get("price", 0),
                      "slots": lay["count"], "sheet": v["sheet"].get("preset"), "sheet_in": lay["sheet_in"],
                      "piece_in": lay["piece_in"], "cells": lay["cells"]}
        return out

    @app.get("/api/state")
    async def state():
        db = hub.db
        return JSONResponse({
            "version": __version__,
            "event": cfg.get("event"),
            "event_folder": cfg.event_dir().name,
            "mode": cfg.get("print.mode"),
            "active_product": cfg.get("active_product"),
            "products": products_info(),
            "photos": db.photos(limit=300),
            "jobs": db.jobs(limit=30),
            "devices": db.devices(),
            "queue": hub.queue.state(),
            "stats": db.stats(),
            "report": build_report(db, cfg),
            "urls": hub.urls(),
            "build": build_id(),
            "ftp": {"enabled": cfg.get("sources.ftp.enabled"), "port": cfg.get("sources.ftp.port"),
                    "users": list((cfg.get("sources.ftp.users") or {}).keys())},
            "hot_folders": [str(cfg.resolve(f)) for f in cfg.get("sources.hot_folders", [])],
            "wifi": bool(cfg.get("network.wifi_ssid")),
            "pin": bool(pin()),
            "update": hub.updater.public() if hub.updater else None,
            "data_dir": str(cfg.path.resolve().parent),
        }, headers=NO_CACHE)

    @app.get("/api/photos")
    async def photos(limit: int = 300, status: str | None = None):
        return hub.db.photos(limit=limit, status=status)

    # ---- media ----------------------------------------------------------
    @app.get("/media/sheet/{jid}")
    async def sheet(jid: int):
        j = hub.db.job(jid)
        if not j or not j.get("sheet_path") or not Path(j["sheet_path"]).exists():
            raise HTTPException(404)
        return FileResponse(j["sheet_path"], headers=NO_CACHE)

    @app.get("/media/{kind}/{pid}")
    async def media(kind: str, pid: int):
        p = hub.db.photo(pid)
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
    def submit(data: bytes, source: str, name: str, product: str | None = None):
        with hub.lock:  # never lands in an event that is being closed
            return hub.ingestor.submit_bytes(data, source, name, product)

    @app.post("/api/upload")
    async def upload(files: list[UploadFile] = File(...), device: str = Form("phone"), product: str = Form("")):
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
            prod = product if product in (cfg.get("products") or {}) else None  # chosen in the phone camera
            pid, new = await run_in_threadpool(submit, data, source, name, prod)
            results.append({"name": f.filename, "ok": True, "id": pid, "duplicate": not new})
        return {"results": results}

    @app.get("/api/upload/config")
    async def upload_config():
        return {"max_side": int(cfg.get("sources.upload.max_side", 2400)),
                "quality": float(cfg.get("sources.upload.jpeg_quality", 90)) / 100,
                "event": cfg.get("event.name"),
                "enabled": bool(cfg.get("sources.upload.enabled", True)),
                "https_port": int(cfg.get("server.https_port", 8443) or 0),
                "frame": frame_info(),
                "frames": [frame_info(k) for k in (cfg.get("products") or {})],
                "active_product": cfg.get("active_product")}

    def frame_info(pid: str | None = None) -> dict:
        """Shape of the photo on a product (default: the active one), for the camera's guide frame."""
        p = cfg.product(pid) if pid else cfg.product()
        b = float(p.get("border_in") or 0)
        w, h = (max(0.1, float(v) - 2 * b) for v in p["size_in"])
        area = p.get("photo_area") or [0, 0, 1, 1]
        return {"id": p.get("id") or pid or cfg.get("active_product"),
                "aspect": (w * area[2]) / (h * area[3]), "label": p.get("label", ""), "size_in": p.get("size_in"),
                "match_orientation": bool(p.get("match_orientation", True))}

    # ---- photo actions ---------------------------------------------------
    def need_photo(pid: int) -> dict:
        p = hub.db.photo(pid)
        if not p:
            raise HTTPException(404, "photo not found")
        return p

    @app.post("/api/photos/{pid}/print")
    async def print_photo(pid: int, body: dict | None = None):
        p = need_photo(pid)
        if not p.get("processed_path") or p["status"] == "processing":
            raise HTTPException(409, "photo is still being processed")
        copies = int((body or {}).get("copies", 1))
        await run_in_threadpool(hub.queue.add, pid, copies)
        return {"ok": True}

    @app.post("/api/photos/{pid}/reject")
    async def reject(pid: int):
        need_photo(pid)
        hub.queue.remove_photo(pid)
        hub.db.update_photo(pid, status="rejected")
        bus.publish("photo", photo=hub.db.photo(pid))
        return {"ok": True}

    @app.post("/api/photos/{pid}/restore")
    async def restore(pid: int):
        p = need_photo(pid)
        hub.db.update_photo(pid, status="printed" if p.get("prints") else "ready")
        bus.publish("photo", photo=hub.db.photo(pid))
        return {"ok": True}

    @app.post("/api/photos/{pid}/crop")
    async def crop(pid: int, body: dict):
        p = need_photo(pid)
        c = body.get("crop")
        if c is not None:
            if len(c) != 4 or any(not (0 <= float(v) <= 1.0001) for v in c):
                raise HTTPException(400, "crop must be [x, y, w, h] between 0 and 1")
            c = [float(v) for v in c]
        hub.db.update_photo(pid, crop=c)
        if p["status"] == "error":
            hub.db.update_photo(pid, status="ready")
        hub.ingestor.reprocess(pid, print_copies=int(body.get("print_copies", 0)))
        return {"ok": True}

    @app.post("/api/photos/{pid}/product")
    async def set_product(pid: int, body: dict):
        """Print this photo as another product (e.g. 4x6 instead of a magnet)."""
        p = need_photo(pid)
        prod = str(body.get("product", ""))
        if prod not in (cfg.get("products") or {}):
            raise HTTPException(400, "unknown product")
        if prod == p["product"]:
            return {"ok": True}
        was_waiting = hub.queue.remove_photo(pid)
        fields = {"product": prod, "crop": None}  # an old manual crop has the wrong shape now
        if was_waiting or p["status"] in ("error",):
            fields["status"] = "printed" if p.get("prints") else "ready"
        hub.db.update_photo(pid, **fields)
        hub.ingestor.reprocess(pid, print_copies=int(body.get("print_copies", 0)))
        return {"ok": True}

    @app.get("/api/photos/{pid}/look.jpg")
    async def photo_look(pid: int, adj: str = "", size: int = 640):
        """The finished piece with a colour look applied (small; for the photo editor)."""
        import json as _json

        p = need_photo(pid)
        if not p.get("orig_path"):
            raise HTTPException(409, "photo is still arriving")
        try:
            look = imaging.clean_adjust(_json.loads(adj)) if adj else hub.ingestor.look_for(p)
        except ValueError:
            raise HTTPException(400, "bad adjust")
        try:
            product = cfg.product(p["product"])
        except KeyError:
            product = cfg.product()
        small = dict(product)
        small["dpi"] = max(40, min(int(product["dpi"]), int(max(120, min(size, 1000)) / max(product["size_in"]))))

        def render() -> bytes:
            img = imaging.process_photo(Path(p["orig_path"]), small, look, cfg.get("event", {}),
                                        cfg.path.resolve().parent, manual_crop=p.get("crop"))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=85)
            return buf.getvalue()

        return Response(await run_in_threadpool(render), media_type="image/jpeg", headers=NO_CACHE)

    def pick_photos(body: dict) -> list[dict]:
        scope = body.get("scope")
        if scope in ("waiting", "unprinted"):
            keep = {"ready", "error", "queued"} if scope == "unprinted" else {"ready", "error"}
            return [p for p in hub.db.photos(limit=5000)
                    if p["status"] in keep or (p["status"] == "processing" and p.get("processed_path") and not p.get("prints"))]
        ids = [int(i) for i in (body.get("ids") or [])][:500]
        return [p for p in (hub.db.photo(i) for i in ids) if p]

    @app.post("/api/photos/adjust")
    async def photos_adjust(body: dict):
        """Colour look for one photo, the selected photos or all waiting photos.
        adjust = null goes back to the event's default look. make_default also saves it for new photos."""
        look = imaging.clean_adjust(body.get("adjust"))
        if body.get("make_default") and look is not None:
            await run_in_threadpool(cfg.update, {"adjust": look})
            bus.publish("settings", settings=settings_payload())
        copies = int(body.get("print_copies", 0) or 0)
        photos = pick_photos(body)
        crop = None
        if "crop" in body and len(photos) == 1:  # the editor saves colour and crop together
            crop = body["crop"]
            if crop is not None:
                if len(crop) != 4 or any(not (0 <= float(v) <= 1.0001) for v in crop):
                    raise HTTPException(400, "crop must be [x, y, w, h] between 0 and 1")
                crop = [float(v) for v in crop]
            hub.db.update_photo(photos[0]["id"], crop=crop)
        n = 0
        for p in photos:
            hub.db.update_photo(p["id"], adjust=look)
            if p["status"] == "error":
                hub.db.update_photo(p["id"], status="ready")
            hub.ingestor.reprocess(p["id"], print_copies=copies)
            n += 1
        return {"ok": True, "count": n}

    @app.post("/api/photos/bulk")
    async def photos_bulk(body: dict):
        """One action on many photos: print, reject, restore or product."""
        action = body.get("action")
        done = 0
        for p in pick_photos(body):
            if action == "print":
                if p.get("processed_path") and p["status"] not in ("processing", "received", "rejected"):
                    await run_in_threadpool(hub.queue.add, p["id"], int(body.get("copies", 1) or 1))
                    done += 1
            elif action == "reject":
                hub.queue.remove_photo(p["id"])
                hub.db.update_photo(p["id"], status="rejected")
                bus.publish("photo", photo=hub.db.photo(p["id"]))
                done += 1
            elif action == "restore" and p["status"] == "rejected":
                hub.db.update_photo(p["id"], status="printed" if p.get("prints") else "ready")
                bus.publish("photo", photo=hub.db.photo(p["id"]))
                done += 1
            elif action == "product":
                prod = str(body.get("product", ""))
                if prod not in (cfg.get("products") or {}):
                    raise HTTPException(400, "unknown product")
                if prod != p["product"] and p["status"] not in ("processing", "received"):
                    was = hub.queue.remove_photo(p["id"])
                    fields = {"product": prod, "crop": None}
                    if was or p["status"] == "error":
                        fields["status"] = "printed" if p.get("prints") else "ready"
                    hub.db.update_photo(p["id"], **fields)
                    hub.ingestor.reprocess(p["id"])
                    done += 1
            else:
                raise HTTPException(400, "unknown action")
        return {"ok": True, "count": done}

    @app.post("/api/photos/reprocess_waiting")
    async def reprocess_waiting():
        """Apply new frame / colour / text settings to photos not printed yet."""
        n = 0
        for p in hub.db.photos(limit=2000):
            if p["status"] in ("ready", "error"):
                hub.db.update_photo(p["id"], status="ready")
                hub.ingestor.reprocess(p["id"])
                n += 1
        return {"ok": True, "count": n}

    # ---- queue / printers ---------------------------------------------------
    @app.post("/api/queue/{action}")
    async def queue_action(action: str, body: dict | None = None):
        q = hub.queue
        if action == "flush":
            b = body or {}
            q.flush(b.get("product"), None if b.get("sheet") is None else int(b["sheet"]))
        elif action == "pause":
            q.pause()
        elif action == "resume":
            q.resume()
        else:
            raise HTTPException(404)
        return q.state()

    @app.get("/api/sheet/preview.jpg")
    async def pending_sheet(product: str, sheet: int = 0):
        """The sheet being filled, as it will print (live preview on the Live page)."""
        if product not in (cfg.get("products") or {}):
            raise HTTPException(404)
        data = await run_in_threadpool(hub.queue.preview_sheet, product, max(0, sheet))
        return Response(data, media_type="image/jpeg", headers=NO_CACHE)

    @app.post("/api/sheet/remove")
    async def sheet_remove(body: dict):
        """Take one piece off the sheet being filled (it goes back to Waiting)."""
        pid = await run_in_threadpool(hub.queue.remove_slot, str(body.get("product", "")), int(body.get("index", -1)))
        if pid is None:
            raise HTTPException(409, "that piece is not on the sheet any more")
        return hub.queue.state()

    @app.post("/api/sheet/clear")
    async def sheet_clear(body: dict):
        sheet = body.get("sheet")
        await run_in_threadpool(hub.queue.clear_sheet, str(body.get("product", "")), None if sheet is None else int(sheet))
        return hub.queue.state()

    @app.post("/api/printer/{action}")
    async def printer_action(action: str, body: dict):
        name = str(body.get("name", ""))
        if name not in hub.queue.printers:
            raise HTTPException(404, "no such printer in the settings")
        if action == "pause":
            hub.queue.pause_printer(name)
        elif action == "resume":
            hub.queue.resume_printer(name)
        else:
            raise HTTPException(404)
        return hub.queue.state()

    @app.post("/api/jobs/{jid}/{action}")
    async def job_action(jid: int, action: str):
        if action == "retry":
            hub.queue.retry(jid)
        elif action == "cancel":
            hub.queue.cancel(jid)
        else:
            raise HTTPException(404)
        return {"ok": True}

    @app.get("/api/printers")
    async def printers():
        b = hub.queue.backend()
        return {"backend": b.name, "printers": await run_in_threadpool(b.list_printers),
                "default": await run_in_threadpool(b.default_printer),
                "selected": cfg.get("print.printers")}

    @app.get("/api/printers/caps")
    async def printer_caps(name: str = ""):
        """Paper types and trays the printer's driver offers."""
        b = hub.queue.backend()
        try:
            return await run_in_threadpool(b.caps, name)
        except Exception as e:  # noqa: BLE001
            log.warning("caps failed: %s", e)
            return {"media": [], "bins": [], "can_open_preferences": False}

    @app.post("/api/printers/preferences")
    async def printer_preferences(body: dict):
        b = hub.queue.backend()
        if not hasattr(b, "open_preferences"):
            raise HTTPException(409, "printer preferences open on the Windows laptop")
        try:
            await run_in_threadpool(b.open_preferences, str(body.get("name", "")))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, str(e))
        return {"ok": True}

    @app.post("/api/print/test")
    async def print_test(body: dict):
        product = body.get("product") or None
        if product and product not in (cfg.get("products") or {}):
            raise HTTPException(400, "unknown product")
        hub.queue.print_test(str(body.get("printer", "")), product)
        return {"ok": True}

    # ---- settings --------------------------------------------------------
    @app.get("/api/settings")
    async def get_settings():
        return settings_payload()

    @app.post("/api/settings")
    async def set_settings(changes: dict):
        old_pin = pin()
        old_name = cfg.get("event.name")
        timer_was = bool(cfg.get("print.batch_timer", True))
        full_was = bool(cfg.get("print.auto_print_full", False))
        if "event" in changes and "folder" in (changes["event"] or {}):
            raise HTTPException(400, "Use Events to change the event folder")
        try:
            await run_in_threadpool(cfg.update, changes)
        except ConfigError as e:
            raise HTTPException(400, str(e))
        if cfg.get("event.name") != old_name:
            hub.db.set_meta("event_name", str(cfg.get("event.name")))
        hub.queue.sync_printers()
        if cfg.get("print.batch_timer", True) and not timer_was:
            hub.queue.restart_timers()
        if cfg.get("print.auto_print_full", False) and not full_was:
            hub.queue.print_full_sheets()
        bus.publish("settings", settings=settings_payload())
        resp = JSONResponse(settings_payload())
        if pin() and pin() != old_pin:
            set_auth_cookie(resp, pin())  # this browser stays logged in with the new PIN
        return resp

    @app.post("/api/products/check")
    async def check_product(product: dict):
        return {"problems": product_problems(normalize_product(product))}

    @app.get("/api/sheets")
    async def sheets():
        return {"presets": preset_list()}

    @app.post("/api/products/preview")
    async def preview_product(product: dict):
        """Live preview for the Products page: how many pieces fit and where."""
        try:
            p = normalize_product(product)
        except Exception as e:  # noqa: BLE001
            return {"problems": [str(e)], "layout": None}
        probs = product_problems(p)
        try:
            lay = compute_layout(p)
        except Exception:  # noqa: BLE001
            lay = None
        return {"problems": probs, "layout": lay, "product": p}

    def check_pid(pid: str) -> str:
        import re

        if not re.fullmatch(r"[a-z0-9][a-z0-9_]{0,40}", pid or ""):
            raise HTTPException(400, "product id: small letters, digits and _ only")
        return pid

    @app.put("/api/products/{pid}")
    async def save_product(pid: str, product: dict):
        check_pid(pid)
        try:
            await run_in_threadpool(cfg.set_product, pid, product)
        except ConfigError as e:
            raise HTTPException(400, str(e))
        hub.queue.publish_state()
        bus.publish("settings", settings=settings_payload())
        return {"ok": True, "product": cfg.product(pid)}

    @app.delete("/api/products/{pid}")
    async def delete_product(pid: str):
        try:
            await run_in_threadpool(cfg.delete_product, pid)
        except ConfigError as e:
            raise HTTPException(400, str(e))
        bus.publish("settings", settings=settings_payload())
        return {"ok": True}

    # ---- cameras (FTP logins) ------------------------------------------------
    @app.put("/api/ftp/users")
    async def ftp_users(body: dict):
        users = body.get("users") or {}
        import re

        clean = {}
        for k, v in users.items():
            k, v = str(k).strip(), str(v).strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", k) or not v:
                raise HTTPException(400, f"camera login '{k}': use letters/digits, and a password")
            clean[k] = v
        try:
            await run_in_threadpool(cfg.update, {"sources": {"ftp": {"users": clean}}})
        except ConfigError as e:
            raise HTTPException(400, str(e))
        await run_in_threadpool(hub.reload_ftp_users)
        return {"ok": True, "users": list(clean)}

    # ---- updates -----------------------------------------------------------
    @app.get("/api/update")
    async def update_status():
        return hub.updater.public() if hub.updater else {"state": "off"}

    @app.post("/api/update/check")
    async def update_check():
        if not hub.updater:
            raise HTTPException(409, "updates are not available in this mode")
        return await run_in_threadpool(hub.updater.check)

    @app.post("/api/update/install")
    async def update_install():
        from .updater import UpdateError

        if not hub.updater:
            raise HTTPException(409, "updates are not available in this mode")
        try:
            hub.updater.install()
        except UpdateError as e:
            raise HTTPException(400, str(e))
        return hub.updater.public()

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

    # ---- events -----------------------------------------------------------
    @app.get("/api/events")
    async def events():
        return {"current": cfg.event_dir().name,
                "events": await run_in_threadpool(list_events, hub.events_root(), cfg.event_dir())}

    @app.post("/api/events")
    async def new_event(body: dict):
        name = str(body.get("name", "")).strip()
        if not name:
            raise HTTPException(400, "Type a name for the event")
        root = hub.events_root()
        base = f"{dt.date.today():%Y-%m-%d}_{safe_name(name, 40)}"
        folder, n = root / base, 2
        while folder.exists():
            folder, n = root / f"{base}_{n}", n + 1
        await run_in_threadpool(hub.switch_event, folder, name)
        return {"ok": True, "folder": folder.name}

    @app.post("/api/events/switch")
    async def switch_event(body: dict):
        name = Path(str(body.get("folder", ""))).name  # a folder name only, never a path
        folder = hub.events_root() / name
        if not name or not (folder / "stallsync.db").is_file():
            raise HTTPException(404, "event not found")
        if folder.resolve() == cfg.event_dir().resolve():
            return {"ok": True}
        await run_in_threadpool(hub.switch_event, folder, None)
        return {"ok": True}

    # ---- report -----------------------------------------------------------
    @app.get("/api/report")
    async def report():
        return build_report(hub.db, cfg)

    @app.get("/api/report.csv")
    async def report_download():
        data = await run_in_threadpool(report_csv, hub.db, cfg)
        fname = f"stallsync_{cfg.event_dir().name}.csv"
        return Response(data.encode("utf-8"), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{fname}"', **NO_CACHE})

    # ---- QR codes --------------------------------------------------------
    def qr_png(text: str) -> Response:
        img = qrcode.make(text, box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return Response(buf.getvalue(), media_type="image/png", headers=NO_CACHE)

    @app.get("/qr/upload.png")
    async def qr_upload():
        return qr_png(hub.urls()["upload"])

    @app.get("/qr/camera.png")
    async def qr_camera():
        url = hub.urls().get("camera")
        if not url:
            raise HTTPException(404, "live camera is off (server.https_port is 0)")
        return qr_png(url)

    @app.get("/qr/wifi.png")
    async def qr_wifi():
        ssid = cfg.get("network.wifi_ssid") or ""
        pw = cfg.get("network.wifi_password") or ""
        esc = lambda s: "".join("\\" + c if c in '\\;,:"' else c for c in s)  # noqa: E731
        return qr_png(f"WIFI:T:{'WPA' if pw else 'nopass'};S:{esc(ssid)};P:{esc(pw)};;")

    # ---- live updates ----------------------------------------------------
    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        if not authed(sock.cookies):
            await sock.close(code=4401)
            return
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
