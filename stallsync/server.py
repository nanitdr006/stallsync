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
import time
from html import escape as html_escape
from pathlib import Path

import qrcode
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, designs, imaging, sizelib
from .config import CROP_MODES, PRESETS, ConfigError, normalize_product, product_problems, resource_dir
from .layout import compute_layout, mixed_sheet_in, place_cells, preset_list
from .printqueue import MIX, MIXED_LABEL
from .ingest import safe_name
from .report import build_report, list_events, report_csv, set_event_meta

log = logging.getLogger("stallsync.server")

MAX_UPLOAD = 60 * 1024 * 1024
NO_CACHE = {"Cache-Control": "no-store"}
# files whose link carries ?v=<build>: the link changes with every version, so the browser may keep them
IMMUTABLE = "public, max-age=31536000, immutable"
GZIP_TYPES = (".js", ".css", ".html", ".svg", ".json")


class FastText:
    """Gzip only what shrinks (pages, scripts, styles, JSON state), never photos, PDFs or
    the websocket: JPEG and PNG are already compressed, and zipping them only costs time."""

    def __init__(self, app):
        from starlette.middleware.gzip import GZipMiddleware
        self.app = app
        self.zipped = GZipMiddleware(app, minimum_size=1024, compresslevel=6)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if (path.endswith(GZIP_TYPES) or path in ("/", "/up", "/c", "/login")
                    or path in ("/api/state", "/api/settings", "/api/photos", "/api/designs", "/api/report")):
                return await self.zipped(scope, receive, send)
        return await self.app(scope, receive, send)
COOKIE = "stallsync_auth"
# reachable without the dashboard PIN (phones / customers)
PUBLIC_EXACT = {"/up", "/c", "/api/upload", "/api/upload/config", "/login", "/favicon.ico", "/icon.png", "/api/ping"}
PUBLIC_PREFIX = ("/static/", "/api/customer/")
# control from far away: these check the stall's access code themselves
REMOTE_PUBLIC = {"/remote", "/remote/enter", "/api/remote/summary", "/api/remote/ticket"}
# never from far away: the stall's own link, code, updates and folders stay in the stall's hands
REMOTE_LOCAL_ONLY = {"/api/remote", "/api/remote/new_code", "/api/update/install", "/api/internet", "/api/open_folder", "/api/ai/download", "/api/ai/remove"}


def remote_public(path: str) -> bool:
    return path in REMOTE_PUBLIC or path.startswith("/api/remote/thumb/")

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


REMOTE_HTML = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><link rel="icon" href="/icon.png">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Dear Moments - {name}</title><link rel="stylesheet" href="/static/style.css"></head>
<body class="login-page">
<form method="post" action="/remote" class="login-card">
<img src="/static/brand/logo.png" alt="Dear Moments" class="login-logo">
<p><b>{name}</b><br><span class="muted small">Watch and control this stall from far away</span></p>
<label class="field"><span>Access code</span>
<input name="code" id="code" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="XXXX-XXXX-XXXX" class="pin-input" autofocus></label>
<p class="problem">{error}</p>
<button class="primary big">Open the stall</button>
<p class="muted small">The code is on the stall's laptop: Manage → Locations.</p>
</form>
<script>if (location.hash.length > 8) { document.getElementById("code").value = decodeURIComponent(location.hash.slice(1)); history.replaceState(null, "", "/remote"); }</script>
</body></html>"""


def open_in_explorer(path: Path) -> bool:
    """Show a folder in the file manager of this computer (File Explorer on Windows)."""
    import subprocess
    import sys

    try:
        if sys.platform == "win32":
            import os

            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            return False
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("could not open %s: %s", path, e)
        return False


def create_app(hub, public_only: bool = False) -> FastAPI:
    """`hub` is the running stallsync.main.Hub. Use hub.db / hub.queue / hub.ingestor
    at call time: they are replaced when the operator switches events.

    public_only=True makes the app for the customers' internet link: it answers only the
    customer page, its pictures and its upload, with limits per phone; everything else is 404."""
    cfg, bus = hub.cfg, hub.bus

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        bus.attach(asyncio.get_running_loop())
        yield

    app = FastAPI(title="Dear Moments", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)
    web = resource_dir() / "web"
    app.mount("/static", StaticFiles(directory=str(web)), name="static")
    app.add_middleware(FastText)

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

    from .remote import REMOTE_COOKIE, Gate, clean_code, show_code

    gate = getattr(hub, "remote_gate", None)
    if gate is None:
        gate = hub.remote_gate = Gate(cfg, secret)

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
        if (path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIX) or remote_public(path)
                or authed(request.cookies) or gate.ok(request.cookies)):
            resp = await call_next(request)
            if path.startswith("/static/"):
                # versioned links are kept for good (instant loading); others are checked (cheap: 304)
                ok = resp.status_code == 200 and request.query_params.get("v")
                resp.headers["Cache-Control"] = IMMUTABLE if ok else "no-cache"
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
    async def dashboard(request: Request):
        html = (web / "dashboard.html").read_text(encoding="utf-8")
        if public_only or (gate.ok(request.cookies) and pin() and not authed(request.cookies)):
            # opened from far away: the page says which stall it controls
            html = html.replace("<head>", f'<head><meta name="remote-stall" content="{html_escape(stall_name())}">', 1)
        return page(html)

    @app.get("/up", response_class=HTMLResponse)
    async def upload_page():
        return page((web / "upload.html").read_text(encoding="utf-8"))

    @app.get("/c", response_class=HTMLResponse)
    async def customer_page():
        return page((web / "customer.html").read_text(encoding="utf-8"))

    # ---- state ----------------------------------------------------------
    def settings_payload() -> dict:
        conf = cfg.snapshot()
        conf.pop("remote", None)
        conf.pop("locations", None)
        if isinstance(conf.get("customer", {}).get("internet"), dict):
            conf["customer"]["internet"].pop("token", None)
        return {
            "config": conf,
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
                      "piece_in": lay["piece_in"], "cells": lay["cells"], "design": v.get("design") or "",
                      "photo_aspect": piece_photo_aspect(k, v), "mix": bool(v.get("mix")),
                      "align": v["sheet"].get("align", "top"), "frame_in": v.get("frame_in") or [0, 0, 0, 0]}
        if any(v.get("mix") for v in cfg.get("products").values()):
            spec = cfg.get("mixed_sheet") or {}
            out[MIX] = {"label": MIXED_LABEL, "size_in": None, "price": 0, "slots": None, "mixed": True,
                        "sheet": spec.get("preset"), "sheet_in": list(mixed_sheet_in(spec)), "piece_in": None, "cells": [],
                        "design": "", "align": spec.get("align", "top"),
                        "sizes": [k for k, v in cfg.get("products").items() if v.get("mix")]}
        return out

    def queue_key_ok(key: str) -> bool:
        return key in (cfg.get("products") or {}) or (key == MIX and key in products_info())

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
            "jobs": db.jobs(limit=30, shown_only=True),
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
            "internet": hub.internet.info(),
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

    def pdf_name(what: str) -> str:
        ev = safe_name(cfg.get("event.name") or "", 40) or "event"
        return f"DearMoments-{ev}-{what}.pdf"

    @app.get("/api/jobs/{jid}/sheet.pdf")
    async def job_pdf(jid: int):
        """A printed (or failed) sheet as a PDF of its real paper size: same pixels that went to the printer."""
        pdf = await run_in_threadpool(hub.queue.sheet_pdf, jid)
        if not pdf:
            raise HTTPException(404, "This sheet has no picture yet")
        return FileResponse(pdf, media_type="application/pdf", filename=pdf_name(f"sheet-{jid}"), headers=NO_CACHE)

    @app.get("/api/sheet/pdf")
    async def waiting_pdf(product: str, sheet: int = 0):
        """A sheet that is still filling, at full quality, as a PDF (nothing is printed)."""
        if not queue_key_ok(product):
            raise HTTPException(404)
        try:
            data = await run_in_threadpool(hub.queue.pending_sheet_pdf, product, max(0, sheet))
        except KeyError:
            raise HTTPException(404, "This sheet is empty")
        pid = safe_name(product, 30)
        return Response(data, media_type="application/pdf", headers={
            **NO_CACHE, "Content-Disposition": f'attachment; filename="{pdf_name(f"{pid}-waiting-{sheet + 1}")}"'})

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
        return {"max_side": int(cfg.get("sources.upload.max_side", 0) or 0),
                "quality": float(cfg.get("sources.upload.jpeg_quality", 95)) / 100,
                "event": cfg.get("event.name"),
                "enabled": bool(cfg.get("sources.upload.enabled", True)),
                "https_port": int(cfg.get("server.https_port", 8443) or 0),
                "frame": frame_info(),
                "frames": [frame_info(k) for k in (cfg.get("products") or {})],
                "active_product": cfg.get("active_product")}

    def piece_photo_aspect(pid: str, p: dict, design_id: str | None = None) -> float:
        """Width/height of the photo part of a piece (its design's window, or the photo area)."""
        did = design_id if design_id is not None else (p.get("design") or "")
        dz = designs.get_design(did) if did and did != "none" else None
        pw, ph = (float(v) for v in p["size_in"])
        if dz:
            return designs.photo_aspect(dz, pw, ph)
        return imaging.photo_aspect(p)

    def frame_info(pid: str | None = None) -> dict:
        """Shape of the photo on a product (default: the active one), for the camera's guide frame."""
        p = cfg.product(pid) if pid else cfg.product()
        return {"id": p.get("id") or pid or cfg.get("active_product"),
                "aspect": piece_photo_aspect(p["id"], p), "label": p.get("label", ""), "size_in": p.get("size_in"),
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

    # ---- eye check: the photo at full size, and where the faces are ---------------
    @app.get("/api/photos/{pid}/full.jpg")
    async def photo_full(pid: int):
        p = need_photo(pid)
        src = Path(p.get("orig_path") or "")
        if not src.is_file():
            raise HTTPException(409, "photo is still arriving")
        if src.suffix.lower() in (".jpg", ".jpeg"):
            return FileResponse(src, media_type="image/jpeg", headers=NO_CACHE)  # the browser turns it by its EXIF
        out = hub.dirs["previews"] / f"full_{pid:05d}.jpg"
        if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
            def make():
                im = imaging.open_oriented(src).convert("RGB")
                im.save(out, "JPEG", quality=93)
            await run_in_threadpool(make)
        return FileResponse(out, media_type="image/jpeg", headers=NO_CACHE)

    @app.get("/api/photos/{pid}/faces")
    async def photo_faces(pid: int):
        """Faces as parts of the photo ([x, y, w, h], 0..1), biggest first, to jump to each one."""
        p = need_photo(pid)
        src = Path(p.get("orig_path") or "")
        if not src.is_file():
            raise HTTPException(409, "photo is still arriving")
        return {"faces": await run_in_threadpool(imaging.find_faces, src)}

    # ---- background blur model ---------------------------------------------
    @app.get("/api/ai")
    async def ai_info():
        from . import portrait

        return portrait.info()

    @app.post("/api/ai/download")
    async def ai_download():
        from . import portrait

        portrait.start_download()
        return portrait.info()

    @app.post("/api/ai/remove")
    async def ai_remove():
        from . import portrait

        portrait.remove_best()
        return portrait.info()

    @app.get("/api/photos/{pid}/look.jpg")
    async def photo_look(pid: int, adj: str = "", size: int = 640, design: str | None = None, texts: str = "",
                         name: str | None = None, crop: str = "", rotate: str = ""):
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

        q = dict(p)
        if design is not None:
            q["design"] = design
        if name is not None:
            q["name"] = name
        if texts:
            try:
                q["texts"] = clean_texts(_json.loads(texts))
            except ValueError:
                raise HTTPException(400, "bad texts")
        dz = hub.ingestor.design_for(q, product)
        manual = p.get("crop")
        if crop == "auto":  # preview of "Auto crop" before it is saved
            manual = None
        elif crop:
            try:
                c = [float(v) for v in _json.loads(crop)]
                if len(c) != 4 or any(not (0 <= v <= 1.0001) for v in c):
                    raise ValueError
                manual = c
            except (ValueError, TypeError):
                raise HTTPException(400, "bad crop")
        turn = p.get("rotate") or 0
        if rotate != "":
            try:
                turn = float(rotate)
            except ValueError:
                raise HTTPException(400, "bad rotate")

        def render() -> bytes:
            img = imaging.process_photo(Path(p["orig_path"]), small, look, cfg.get("event", {}),
                                        cfg.path.resolve().parent, manual_crop=manual, design=dz, rotate=turn,
                                        values={"name": q.get("name") or "", "texts": q.get("texts") or {}})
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

    def clean_texts(t) -> dict:
        if not isinstance(t, dict):
            return {}
        return {str(k)[:12]: str(v)[:120] for k, v in list(t.items())[:8] if v is not None}

    def clean_design_id(v) -> str:
        v = str(v or "")
        if v in ("", "none") or designs.get_design(v):
            return v
        raise HTTPException(400, "unknown design")

    @app.post("/api/photos/adjust")
    async def photos_adjust(body: dict):
        """Colour look for one photo, the selected photos or all waiting photos.
        adjust = null goes back to the event's default look. make_default also saves it for new photos.
        Optional: design ('' = the size's design, 'none', or a design id), texts {id: words}, name."""
        look = imaging.clean_adjust(body.get("adjust"))
        keep_look = body.get("keep_look") is True  # only change the design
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
        if "rotate" in body and len(photos) == 1:  # turned in the crop window
            hub.db.update_photo(photos[0]["id"], rotate=imaging.clean_rotate(body.get("rotate")))
        extra = {}
        if "design" in body:
            extra["design"] = clean_design_id(body.get("design"))
        if "texts" in body:
            extra["texts"] = clean_texts(body.get("texts"))
        if "name" in body:
            extra["name"] = str(body.get("name") or "")[:60]
        n = 0
        for p in photos:
            fields = dict(extra)
            if "design" in fields and fields["design"] != (p.get("design") or "") and "crop" not in body:
                fields["crop"] = None  # the photo window has another shape now
            if not keep_look:
                fields["adjust"] = look
            if fields:
                hub.db.update_photo(p["id"], **fields)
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
            if q.paused:  # pressing Print means "print now": a paused queue would hold the sheet back
                q.resume()
            await run_in_threadpool(q.flush, b.get("product"), None if b.get("sheet") is None else int(b["sheet"]))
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
        if not queue_key_ok(product):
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

    @app.post("/api/sheet/move")
    async def sheet_move(body: dict):
        """Put a piece of a waiting sheet anywhere on the paper (x, y in inches from the top left)."""
        key = str(body.get("product", ""))
        if not queue_key_ok(key):
            raise HTTPException(404)
        try:
            ok = hub.queue.move_piece(key, int(body.get("sheet", 0)), int(body["slot"]), float(body["x"]), float(body["y"]))
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "slot, x and y are needed")
        if not ok:
            raise HTTPException(409, "that piece is not on the sheet any more")
        return hub.queue.state()

    @app.post("/api/sheet/nudge")
    async def sheet_nudge(body: dict):
        """Arrows: move one piece (slot) or every piece of the sheet by dx, dy inches."""
        key = str(body.get("product", ""))
        if not queue_key_ok(key):
            raise HTTPException(404)
        slot = body.get("slot")
        try:
            ok = hub.queue.nudge_pieces(key, int(body.get("sheet", 0)), float(body.get("dx", 0)), float(body.get("dy", 0)),
                                        None if slot is None else int(slot))
        except (TypeError, ValueError):
            raise HTTPException(400, "bad move")
        if not ok:
            raise HTTPException(409, "nothing to move on this sheet")
        return hub.queue.state()

    @app.post("/api/sheet/reset_places")
    async def sheet_reset_places(body: dict):
        key = str(body.get("product", ""))
        if not queue_key_ok(key):
            raise HTTPException(404)
        sheet = body.get("sheet")
        hub.queue.reset_places(key, None if sheet is None else int(sheet))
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
        elif action == "delete":
            if not await run_in_threadpool(hub.queue.delete_job, jid):
                raise HTTPException(409, "Only printed, cancelled or failed sheets can be deleted. Cancel it first.")
        elif action == "reprint":  # the same sheet again (not counted again in sales)
            try:
                new = await run_in_threadpool(hub.queue.reprint, jid)
            except ValueError as e:
                raise HTTPException(409, str(e))
            if new is None:
                raise HTTPException(404, "sheet not found")
            return {"ok": True, "id": new}
        else:
            raise HTTPException(404)
        return {"ok": True}

    @app.post("/api/jobs/delete_all")
    async def jobs_delete_all():
        """Take every printed / cancelled sheet off the Recent sheets list (sales totals stay)."""
        n = 0
        for j in hub.db.jobs(limit=100_000, shown_only=True):
            if j["status"] in ("done", "cancelled") and await run_in_threadpool(hub.queue.delete_job, j["id"], False):
                n += 1
        bus.publish("jobs_deleted", count=n)
        return {"ok": True, "count": n}

    @app.post("/api/open_folder")
    async def open_folder(body: dict | None = None):
        """Open the hot folder (or the data folder) in Windows File Explorer on this laptop."""
        which = (body or {}).get("which", "hotfolder")
        if which == "hotfolder":
            folders = [cfg.resolve(f) for f in cfg.get("sources.hot_folders", []) or []]
            target = folders[0] if folders else cfg.resolve("hotfolder")
        elif which == "sheets":
            target = cfg.event_dir() / "sheets"
        else:
            target = cfg.path.resolve().parent
        target.mkdir(parents=True, exist_ok=True)
        ok = await run_in_threadpool(open_in_explorer, target)
        return {"ok": ok, "path": str(target)}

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
        changes = {k: v for k, v in changes.items() if k not in ("remote", "locations")}
        if public_only and isinstance(changes.get("server"), dict):  # from far away: the PIN stays as the stall set it
            changes["server"] = {k: v for k, v in changes["server"].items() if k != "dashboard_pin"}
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
        if "customer" in changes:
            hub.internet.apply()
        if "mixed_sheet" in changes or "products" in changes:
            await run_in_threadpool(hub.queue.rebucket)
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
        example = None
        if lay and lay["count"] > 2:  # how a part-full sheet looks with the chosen placement
            n = max(1, min(lay["count"] - 1, (lay["count"] + 2) // 3))
            example = {"n": n, "cells": place_cells(lay, n, p["sheet"].get("align", "top"))}
        try:  # where the photo sits on one piece (fractions), for the drawing of the white space
            pw, ph = (float(v) for v in p["size_in"])
            k = 300
            x0, y0, x1, y1 = imaging.photo_window({**p, "dpi": k}, int(round(pw * k)), int(round(ph * k)))
            window = [x0 / (pw * k), y0 / (ph * k), (x1 - x0) / (pw * k), (y1 - y0) / (ph * k)]
        except Exception:  # noqa: BLE001
            window = [0, 0, 1, 1]
        return {"problems": probs, "layout": lay, "product": p, "example": example, "window": window}

    @app.get("/api/sizes/library")
    async def size_library():
        return sizelib.library()

    @app.get("/api/sizes/library/{entry}")
    async def size_from_library(entry: str):
        p = sizelib.product_from(entry)
        if not p:
            raise HTTPException(404, "no such ready-made size")
        return {"product": normalize_product(p)}

    @app.post("/api/mixed/preview")
    async def mixed_preview(body: dict):
        """Sample of the mixed sheet: two pieces of each chosen size, packed as they would print."""
        from .config import normalize_mixed
        from .layout import align_placed, pack_mixed

        spec = normalize_mixed(body.get("sheet") or cfg.get("mixed_sheet") or {})
        prods = cfg.get("products") or {}
        chosen = [k for k in (body.get("sizes") or []) if k in prods]
        sizes, labels = [], []
        for k in chosen:
            for _ in range(int(body.get("each", 2))):
                sizes.append(tuple(prods[k]["size_in"]))
                labels.append(k)
        packed = pack_mixed(spec, sizes) if sizes else []
        too_big = [prods[k].get("label", k) for k in chosen if not pack_mixed(spec, [tuple(prods[k]["size_in"])])]
        first = align_placed(spec, packed[0], spec.get("align", "top")) if packed else []
        return {"sheet_in": list(mixed_sheet_in(spec)), "margin_in": spec.get("margin_in", 0), "sheets": len(packed),
                "pieces": [{"product": labels[p["i"]], "box": p["box"]} for p in first], "too_big": too_big, "spec": spec}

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
        await run_in_threadpool(hub.queue.rebucket)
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

    def event_folder(body: dict) -> Path:
        name = Path(str(body.get("folder", ""))).name  # a folder name only, never a path
        folder = hub.events_root() / name
        if not name or name in (".", "..") or not (folder / "stallsync.db").is_file():
            raise HTTPException(404, "event not found")
        return folder

    @app.post("/api/events/edit")
    async def edit_event(body: dict):
        """Rename an event and change the date printed on its photos ({date})."""
        folder = event_folder(body)
        name = str(body.get("name", "")).strip()[:80]
        if not name:
            raise HTTPException(400, "Type a name for the event")
        date_text = str(body.get("date_text", "") or "").strip()[:40]
        if folder.resolve() == cfg.event_dir().resolve():
            await run_in_threadpool(cfg.update, {"event": {"name": name, "date_text": date_text}})
            hub.db.set_meta("event_name", name)
            hub.db.set_meta("event_date", date_text)
            bus.publish("settings", settings=settings_payload())
            bus.publish("event_switched", event=cfg.get("event"))
        else:
            await run_in_threadpool(set_event_meta, folder / "stallsync.db", {"event_name": name, "event_date": date_text})
        return {"ok": True}

    @app.post("/api/events/delete")
    async def delete_event(body: dict):
        """Delete an event that is not open: its photos, sheets and sales on this laptop."""
        folder = event_folder(body)
        if folder.resolve() == cfg.event_dir().resolve():
            raise HTTPException(409, "This event is open now. Open another event first, then delete this one.")
        if body.get("confirm") != "DELETE":
            raise HTTPException(400, "Type DELETE to confirm")
        root = hub.events_root().resolve()
        if folder.resolve().parent != root:
            raise HTTPException(400, "not an event folder")

        def remove() -> None:
            shutil.rmtree(folder)

        try:
            await run_in_threadpool(remove)
        except OSError as e:
            raise HTTPException(409, f"Some files could not be deleted (open in another program?): {e}")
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

    # ---- designs, fonts and pictures ------------------------------------
    def design_catalog() -> dict:
        # a photo's own studio design is listed only in its own event (so the editor can show it)
        mine = f"ph-{event_tag()}-"
        listed = [d for d in designs.list_designs() if not d.get("hidden") or d["id"].startswith(mine)]
        return {"designs": listed, "fonts": designs.font_list(), "assets": designs.asset_list(),
                "decor_types": list(designs.DECOR_TYPES)}

    def piece_in(product_id: str | None) -> tuple[float, float]:
        try:
            p = cfg.product(product_id) if product_id else cfg.product()
        except KeyError:
            p = cfg.product()
        return tuple(float(v) for v in p["size_in"])  # type: ignore[return-value]

    @app.get("/api/designs")
    async def designs_list():
        return await run_in_threadpool(design_catalog)

    @app.post("/api/designs")
    async def designs_save(body: dict):
        d = await run_in_threadpool(designs.save_design, body)
        bus.publish("designs", **design_catalog())
        reprocess_design_users(d["id"])
        return d

    @app.delete("/api/designs/{did}")
    async def designs_delete(did: str):
        used = [k for k, v in (cfg.get("products") or {}).items() if v.get("design") == did]
        if used:
            raise HTTPException(409, "This design is used by: " + ", ".join(cfg.get("products")[k]["label"] for k in used)
                                + ". Choose another design for those sizes first.")
        try:
            designs.delete_design(did)
        except ValueError as e:
            raise HTTPException(400, str(e))
        bus.publish("designs", **design_catalog())
        return {"ok": True}

    def reprocess_design_users(did: str) -> int:
        """After a design is edited, photos not printed yet that use it get the new look."""
        n = 0
        prods = {k for k, v in (cfg.get("products") or {}).items() if v.get("design") == did}
        for p in hub.db.photos(limit=3000):
            uses = p.get("design") == did or (not p.get("design") and p.get("product") in prods)
            if uses and p["status"] in ("ready", "error") and not p.get("prints"):
                hub.db.update_photo(p["id"], status="ready")
                hub.ingestor.reprocess(p["id"])
                n += 1
        return n

    def studio_edit(body: dict) -> dict | None:
        """A live photo edited in the studio: turn, crop and colour sent with the preview."""
        if not body.get("photo_id") or not any(k in body for k in ("rotate", "crop", "adjust")):
            return None
        crop = body.get("crop")
        if crop is not None:
            try:
                crop = [float(v) for v in crop]
            except (TypeError, ValueError):
                raise HTTPException(400, "bad crop")
            if len(crop) != 4 or any(not (0 <= v <= 1.0001) for v in crop) or min(crop[2], crop[3]) <= 0:
                raise HTTPException(400, "crop must be [x, y, w, h] between 0 and 1")
        return {"rotate": imaging.clean_rotate(body.get("rotate")), "crop": crop,
                "look": imaging.clean_adjust(body.get("adjust")) if body.get("adjust") else None}

    async def editor_inputs(body: dict):
        d = designs.clean_design(body.get("design") or {})
        size = piece_in(body.get("product"))
        if body.get("swap"):  # the piece turned to match a landscape photo
            size = (size[1], size[0])
        photo = None
        pid = body.get("photo_id")
        if pid:
            p = hub.db.photo(int(pid))
            src = p and (p.get("orig_path"))
            if src and Path(src).exists():
                photo = await run_in_threadpool(imaging.open_oriented, Path(src), 1400)
        p = hub.db.photo(int(pid)) if pid else None
        values = {"name": str(body.get("name") if body.get("name") is not None else (p or {}).get("name") or ""),
                  "texts": clean_texts(body.get("texts") or (p or {}).get("texts") or {}),
                  "event": cfg.get("event.name") or "", "date": cfg.get("event.date_text") or ""}
        return d, size, photo, values

    @app.post("/api/designs/preview.jpg")
    async def designs_preview(body: dict):
        """Live preview while editing: the design on one piece, with a photo or the sample picture."""
        d, size, photo, values = await editor_inputs(body)
        mx = max(200, min(int(body.get("max_px") or 700), 1400))
        skip = str(body.get("skip") or "") or None
        data = await run_in_threadpool(designs.preview_jpeg, d, size, photo, values, mx, 85, skip, studio_edit(body))
        return Response(data, media_type="image/jpeg", headers=NO_CACHE)

    def event_tag() -> str:
        return hashlib.sha1(cfg.event_dir().name.encode("utf-8")).hexdigest()[:6]

    @app.post("/api/photos/{pid}/studio")
    async def photo_studio_save(pid: int, body: dict):
        """Done in the studio: the photo gets its own design (frame, words, stickers) plus the turn,
        crop and colour made there, and goes back to Live photos (optionally onto the sheet)."""
        p = need_photo(pid)
        d = dict(body.get("design") or {})
        d.update({"id": f"ph-{event_tag()}-{pid}", "name": f"Photo #{pid}", "hidden": True, "customer": False})
        saved = await run_in_threadpool(designs.save_design, d)
        fields = {"design": saved["id"], "rotate": imaging.clean_rotate(body.get("rotate"))}
        edit = studio_edit({**body, "photo_id": pid}) or {}
        fields["crop"] = edit.get("crop")
        if "adjust" in body:
            fields["adjust"] = imaging.clean_adjust(body.get("adjust"))
        if "texts" in body:
            fields["texts"] = clean_texts(body.get("texts"))
        if "name" in body:
            fields["name"] = str(body.get("name") or "")[:60]
        if p["status"] == "error":
            fields["status"] = "ready"
        hub.db.update_photo(pid, **fields)
        bus.publish("designs", **design_catalog())
        hub.ingestor.reprocess(pid, print_copies=max(0, min(50, int(body.get("print_copies", 0) or 0))))
        return {"ok": True, "design": saved["id"]}

    @app.get("/api/designs/doodle/{kind}.png")
    async def designs_doodle(kind: str):
        data = designs.doodle_png(kind)
        if data is None:
            raise HTTPException(404, "no such doodle")
        return Response(data, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})

    @app.post("/api/designs/part.png")
    async def designs_part(body: dict):
        """One element of a design alone, on a see-through piece: the editor drags it over the rest."""
        d, size, photo, values = await editor_inputs(body)
        key = str(body.get("key") or "")
        if key not in designs.element_keys(d):
            raise HTTPException(404, "no such element")
        mx = max(200, min(int(body.get("max_px") or 700), 1400))
        data = await run_in_threadpool(designs.part_png, d, size, photo, values, mx, key, studio_edit(body))
        return Response(data, media_type="image/png", headers=NO_CACHE)

    @app.post("/api/designs/boxes")
    async def designs_boxes(body: dict):
        """Where every element of a design is drawn, for clicking, handles and snapping."""
        d, size, _photo, values = await editor_inputs(body)
        return await run_in_threadpool(designs.element_boxes, d, size, values, 360)

    @app.get("/api/designs/{did}/thumb.jpg")
    @app.get("/api/customer/thumb/{did}.jpg")
    async def design_thumb(did: str, product: str = "", px: int = 360):
        data = await run_in_threadpool(designs.thumb, did, piece_in(product or None), max(120, min(px, 800)))
        if data is None:
            raise HTTPException(404, "design not found")
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

    @app.post("/api/designs/apply")
    async def designs_apply(body: dict):
        """Use a design for every photo of a size ('' = no design)."""
        prod = str(body.get("product", ""))
        if prod not in (cfg.get("products") or {}):
            raise HTTPException(400, "unknown product")
        did = clean_design_id(body.get("design"))
        if did == "none":
            did = ""
        await run_in_threadpool(cfg.update, {"products": {prod: {"design": did}}})
        n = 0
        for p in hub.db.photos(limit=3000):
            if p.get("product") == prod and not p.get("design") and p["status"] in ("ready", "error") and not p.get("prints"):
                hub.db.update_photo(p["id"], status="ready", crop=None)
                hub.ingestor.reprocess(p["id"])
                n += 1
        bus.publish("settings", settings=settings_payload())
        return {"ok": True, "updated": n}

    @app.post("/api/designs/frame")
    async def designs_from_frame(file: UploadFile = File(...), name: str = Form("")):
        """A PNG frame with a see-through hole becomes a design (the photo shows through the hole)."""
        data = await file.read()
        try:
            ref = designs.save_asset(file.filename or "frame.png", data)
            d = await run_in_threadpool(designs.design_from_overlay, name or Path(file.filename or "My frame").stem, ref)
        except ValueError as e:
            raise HTTPException(400, str(e))
        bus.publish("designs", **design_catalog())
        return d

    @app.post("/api/designs/assets")
    async def designs_asset(file: UploadFile = File(...)):
        data = await file.read()
        if len(data) > 25 * 1024 * 1024:
            raise HTTPException(400, "picture too big")
        try:
            ref = designs.save_asset(file.filename or "picture.png", data)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"ref": ref, "assets": designs.asset_list()}

    @app.get("/api/designs/asset")
    async def designs_asset_file(ref: str):
        p = designs.asset_path(ref)
        if not p:
            raise HTTPException(404, "picture not found")
        return FileResponse(p)

    @app.get("/api/fonts/{name}")
    async def font_file(name: str):
        p = designs.font_path(name)
        if not p:
            raise HTTPException(404, "font not found")
        return FileResponse(p, media_type="font/ttf", headers={"Cache-Control": "max-age=86400"})

    @app.post("/api/fonts")
    async def font_upload(file: UploadFile = File(...)):
        data = await file.read()
        if len(data) > 20 * 1024 * 1024:
            raise HTTPException(400, "font file too big")
        try:
            fid = await run_in_threadpool(designs.save_font, file.filename or "", data)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"id": fid, "fonts": designs.font_list()}

    @app.delete("/api/fonts/{name}")
    async def font_delete(name: str):
        try:
            designs.delete_font(name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"fonts": designs.font_list()}

    @app.post("/api/print/gap_logo")
    async def gap_logo_upload(file: UploadFile = File(...)):
        """Your own logo for the gaps between pieces."""
        data = await file.read()
        try:
            ref = designs.save_asset(file.filename or "logo.png", data)
        except ValueError as e:
            raise HTTPException(400, str(e))
        await run_in_threadpool(cfg.update, {"print": {"gap_logo": {"image": ref}}})
        bus.publish("settings", settings=settings_payload())
        hub.queue.publish_state()
        return {"ref": ref}

    # ---- customers: QR page to send photos from the gallery ------------------
    def customer_products() -> list[dict]:
        allowed = cfg.get("customer.products") or []
        out = []
        for k, v in (cfg.get("products") or {}).items():
            if allowed and k not in allowed:
                continue
            out.append({"id": k, "label": v.get("label", k), "size_in": v.get("size_in"), "price": v.get("price", 0),
                        "design": v.get("design") or "", "aspect": piece_photo_aspect(k, v)})
        return out

    def customer_designs() -> list[dict]:
        allowed = cfg.get("customer.designs") or []
        out = []
        for d in designs.list_designs():
            if d.get("hidden") or (allowed and d["id"] not in allowed) or (not allowed and not d.get("customer", True)):
                continue
            out.append({"id": d["id"], "name": d["name"], "tags": d.get("tags", []),
                        "texts": [{"id": t["id"], "label": t["label"], "placeholder": t["placeholder"],
                                   "name_field": "{name}" in t["content"], "content": t["content"]}
                                  for t in d["texts"] if t.get("editable", True)]})
        return out

    @app.get("/api/customer/config")
    async def customer_config():
        c = cfg.get("customer") or {}
        return {"enabled": bool(c.get("enabled", True)) and bool(cfg.get("sources.upload.enabled", True)),
                "title": c.get("title") or "Send your photos", "message": c.get("message") or "",
                "ask_name": bool(c.get("ask_name", True)), "event": cfg.get("event.name") or "",
                "products": customer_products(), "designs": customer_designs(),
                "allow_no_design": bool(c.get("allow_no_design", True)),
                "max_photos": int(c.get("max_photos", 20) or 20), "max_copies": int(c.get("max_copies", 10) or 10),
                "currency": cfg.get("report.currency") or "",
                "active_product": cfg.get("active_product"),
                "max_side": int(cfg.get("sources.upload.max_side", 0) or 0),
                "quality": float(cfg.get("sources.upload.jpeg_quality", 95)) / 100}

    @app.post("/api/customer/upload")
    async def customer_upload(file: UploadFile = File(...), name: str = Form(""), product: str = Form(""),
                              design: str = Form(""), texts: str = Form(""), copies: int = Form(1), order: str = Form("")):
        import json as _json

        c = cfg.get("customer") or {}
        if not c.get("enabled", True) or not cfg.get("sources.upload.enabled", True):
            raise HTTPException(403, "Sending photos is turned off at this stall")
        allowed = {p["id"] for p in customer_products()}
        if product not in allowed:
            product = cfg.get("active_product") if cfg.get("active_product") in allowed else next(iter(allowed), "")
        okd = {d["id"] for d in customer_designs()}
        if design and design != "none" and design not in okd:
            design = ""
        if design == "none" and not c.get("allow_no_design", True):
            design = ""
        try:
            tx = clean_texts(_json.loads(texts)) if texts else {}
        except ValueError:
            tx = {}
        data = await file.read()
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "file too big")
        fname = file.filename or "photo.jpg"
        if not hub.ingestor.accepts(fname):
            if (file.content_type or "").lower().startswith("image/"):
                fname = Path(fname).stem + ".jpg"
            else:
                raise HTTPException(400, "not a photo")
        who = safe_name(name, 24) or "customer"
        extra = {"name": str(name or "")[:60], "wanted": max(1, min(int(copies or 1), int(c.get("max_copies", 10) or 10))),
                 "design": design, "texts": tx}

        def go():
            with hub.lock:
                return hub.ingestor.submit_bytes(data, "customer:" + who, fname, product, extra)

        pid, new = await run_in_threadpool(go)
        if new:
            bus.publish("alert", level="info", message=f"New photo from {name or 'a customer'} (#{pid})")
        return {"ok": True, "id": pid, "duplicate": not new}

    @app.post("/api/customer/preview")
    async def customer_preview(file: UploadFile = File(...), product: str = Form(""), design: str = Form(""),
                               texts: str = Form(""), name: str = Form("")):
        """The customer's own photo in the chosen design (small), before they send it."""
        import json as _json

        okd = {d["id"] for d in customer_designs()}
        data = await file.read()
        if len(data) > 15 * 1024 * 1024:
            raise HTTPException(413, "photo too big for a preview")
        try:
            tx = clean_texts(_json.loads(texts)) if texts else {}
        except ValueError:
            tx = {}
        allowed = {p["id"]: p for p in customer_products()}
        prod = product if product in allowed else next(iter(allowed), None)
        if not prod:
            raise HTTPException(400, "no sizes")
        dz = designs.get_design(design) if design in okd else None
        if not dz:
            pdes = cfg.product(prod).get("design") or ""
            dz = designs.get_design(pdes) if pdes and design != "none" else None

        def go() -> bytes:
            src = imaging.open_oriented(io.BytesIO(data), 1000)
            size = piece_in(prod)
            if dz is None:
                w, h = size
                ratio = w / h
                if (src.width > src.height) != (w > h) and w != h and cfg.product(prod).get("match_orientation"):
                    ratio = 1 / ratio
                box = imaging.crop_box(src.width, src.height, ratio, (0.5, 0.45))
                im = src.crop(box)
                im.thumbnail((600, 600))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=85)
                return buf.getvalue()
            return designs.preview_jpeg(dz, size, src, {"name": name[:60], "texts": tx, "event": cfg.get("event.name") or "",
                                                         "date": cfg.get("event.date_text") or ""}, 600)

        try:
            out = await run_in_threadpool(go)
        except Exception:  # noqa: BLE001
            raise HTTPException(400, "This photo could not be read")
        return Response(out, media_type="image/jpeg", headers=NO_CACHE)

    @app.get("/api/poster.png")
    async def poster_png(link: str = ""):
        return Response(await run_in_threadpool(poster_bytes, "PNG", link), media_type="image/png", headers=NO_CACHE)

    def poster_image(link: str = ""):
        from . import poster

        cur = cfg.get("report.currency") or ""
        prices = [(v.get("label", k), f"{cur}{v.get('price')}") for k, v in (cfg.get("products") or {}).items()
                  if v.get("price") and (not cfg.get("customer.products") or k in cfg.get("customer.products"))]
        wifi = (cfg.get("network.wifi_ssid") or "", cfg.get("network.wifi_password") or "")
        url = customer_link(link)
        on_net = url.startswith("https://") and url == hub.internet.public_url()
        return poster.render(url, None if on_net or not wifi[0] else wifi, cfg.get("customer.poster_title") or "",
                             cfg.get("event.name") or "", prices, internet=on_net)

    def poster_bytes(fmt: str, link: str = "") -> bytes:
        buf = io.BytesIO()
        poster_image(link).save(buf, fmt, dpi=(150, 150))
        return buf.getvalue()

    @app.post("/api/poster/print")
    async def poster_print(body: dict | None = None):
        printer = str((body or {}).get("printer") or (cfg.get("print.printers") or [""])[0])
        link = str((body or {}).get("link") or "")

        def go():
            path = hub.dirs["sheets"] / "customer_poster.png"
            poster_image(link).save(path, "PNG", dpi=(150, 150))
            hub.queue.backend().print_image(path, printer, "Dear Moments poster", "fit",
                                            paper={"preset": "A4", "code": 9, "w_in": 8.27, "h_in": 11.69})

        try:
            await run_in_threadpool(go)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"Could not print the poster: {e}")
        return {"ok": True}

    def customer_link(link: str = "") -> str:
        """The customer page address: the internet link when it is up (or asked for), else the stall Wi-Fi one."""
        net = hub.internet.public_url()
        if link == "wifi" or not net:
            if link == "internet":
                raise HTTPException(404, "The internet link is not on")
            return hub.urls()["customer"]
        return net

    @app.get("/qr/customer.png")
    async def qr_customer(link: str = "wifi"):
        return qr_png(customer_link(link))

    @app.get("/api/internet")
    async def internet_info():
        return hub.internet.info()

    @app.post("/api/internet")
    async def internet_set(body: dict):
        """Switch the customers' internet link on/off and choose quick link or your own tunnel."""
        cur = dict(cfg.get("customer.internet") or {})
        for k in ("enabled", "mode", "token", "url"):
            if k in body:
                cur[k] = body[k]
        cur["enabled"] = bool(cur.get("enabled"))
        cur["mode"] = "token" if cur.get("mode") == "token" else "quick"
        cur["token"] = str(cur.get("token") or "").strip()[:4000]
        cur["url"] = re.sub(r"^https?://", "", str(cur.get("url") or "").strip()).strip("/")[:200]
        if cur["enabled"] and cur["mode"] == "token" and not (cur["token"] and cur["url"]):
            raise HTTPException(400, "For your own link, paste the tunnel token and its address")
        await run_in_threadpool(cfg.update, {"customer": {"internet": cur}})
        hub.internet.apply(force=bool(body.get("restart")))
        bus.publish("settings", settings=settings_payload())
        return hub.internet.info()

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

    # ---- control from far away: the stall side --------------------------------
    def stall_name() -> str:
        return str((cfg.get("remote") or {}).get("name") or cfg.get("event.name") or "Dear Moments stall")[:60]

    def remote_who(request: Request) -> str:
        return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")

    async def need_code(request: Request) -> None:
        """The stall's access code in the X-Stall-Code header (asked by your laptop's Locations page)."""
        who = remote_who(request)
        if not gate.enabled():
            raise HTTPException(404, "control from far away is off")
        if gate.blocked(who):
            raise HTTPException(429, "too many wrong codes")
        if not gate.check_code(request.headers.get("x-stall-code", "")):
            gate.failed(who)
            await asyncio.sleep(1.0)
            raise HTTPException(401, "wrong access code")

    def remote_cookie(resp: Response) -> Response:
        resp.set_cookie(REMOTE_COOKIE, gate.cookie_value(), max_age=60 * 60 * 24 * 14, httponly=True,
                        samesite="lax", secure=public_only)
        return resp

    @app.get("/remote", response_class=HTMLResponse)
    async def remote_page(request: Request):
        if not gate.enabled():
            raise HTTPException(404)
        if gate.ok(request.cookies):
            return RedirectResponse("/", status_code=303)
        return page(REMOTE_HTML.replace("{name}", html_escape(stall_name())).replace("{error}", ""))

    @app.post("/remote")
    async def remote_login(request: Request, code: str = Form("")):
        if not gate.enabled():
            raise HTTPException(404)
        who = remote_who(request)
        if not gate.blocked(who) and gate.check_code(code):
            return remote_cookie(RedirectResponse("/", status_code=303))
        gate.failed(who)
        await asyncio.sleep(1.0)  # slows down guessing
        msg = "Too many wrong codes: wait 10 minutes" if gate.blocked(who) else "Wrong access code"
        resp = page(REMOTE_HTML.replace("{name}", html_escape(stall_name())).replace("{error}", msg))
        resp.status_code = 401
        return resp

    @app.post("/api/remote/ticket")
    async def remote_ticket(request: Request):
        await need_code(request)
        return {"ticket": gate.ticket()}

    @app.get("/remote/enter")
    async def remote_enter(t: str = ""):
        if not gate.use_ticket(t):
            return RedirectResponse("/remote", status_code=303)
        return remote_cookie(RedirectResponse("/", status_code=303))

    @app.get("/api/remote/summary")
    async def remote_summary(request: Request):
        await need_code(request)
        db = hub.db
        q = hub.queue.state()
        recent = [{"id": p["id"], "status": p["status"], "created": p.get("created")}
                  for p in db.photos(limit=8) if p.get("thumb_path")]
        return {"app": "dearmoments", "version": __version__, "name": stall_name(),
                "event": cfg.get("event.name"), "time": time.time(), "stats": db.stats(),
                "on_sheets": sum(b.get("pending", 0) for b in q.get("buckets", [])),
                "jobs_waiting": q.get("jobs_waiting", 0), "paused": q.get("paused", False),
                "printers": [{k: p.get(k) for k in ("name", "label", "ok", "paused", "text", "busy")} for p in q.get("printers", [])],
                "backend": q.get("backend"), "recent": recent}

    @app.get("/api/remote/thumb/{pid}")
    async def remote_thumb(pid: int, request: Request):
        await need_code(request)
        p = hub.db.photo(pid)
        if not p or not p.get("thumb_path") or not Path(p["thumb_path"]).exists():
            raise HTTPException(404)
        return FileResponse(p["thumb_path"], headers={"Cache-Control": "private, max-age=300"})

    def remote_info() -> dict:
        s = cfg.get("remote") or {}
        base = hub.internet.url.rstrip("/") if hub.internet.state == "online" and hub.internet.url else ""
        code = show_code(s.get("code") or "")
        return {"enabled": bool(s.get("enabled")), "name": stall_name(), "own_name": s.get("name") or "",
                "code": code, "link": base, "invite": f"{base}/remote#{code}" if base and code else "",
                "internet": hub.internet.info()}

    @app.get("/api/remote")
    async def remote_get():
        return remote_info()

    @app.post("/api/remote")
    async def remote_set(body: dict):
        """Switch control from far away on or off for this stall, and name it."""
        from .remote import new_code

        cur = dict(cfg.get("remote") or {})
        if "name" in body:
            cur["name"] = str(body.get("name") or "").strip()[:60]
        if "enabled" in body:
            cur["enabled"] = bool(body["enabled"])
        if cur.get("enabled") and len(clean_code(cur.get("code"))) < 8 or body.get("new_code"):
            cur["code"] = new_code()  # a new code logs every far-away window out
        await run_in_threadpool(cfg.update, {"remote": cur})
        await run_in_threadpool(hub.internet.apply)
        return remote_info()

    # ---- control from far away: your laptop's list of stalls --------------------
    from .remote import StallError, parse_invite, stall_summary, stall_thumb, stall_ticket

    def locations() -> list[dict]:
        return [dict(x) for x in (cfg.get("locations") or []) if isinstance(x, dict) and x.get("id")]

    def location(lid: str) -> dict:
        loc = next((x for x in locations() if x["id"] == lid), None)
        if not loc:
            raise HTTPException(404, "No such stall")
        return loc

    @app.get("/api/locations")
    async def locations_list():
        return {"locations": [{"id": x["id"], "name": x.get("name") or "", "url": x.get("url") or "",
                               "has_code": bool(x.get("code"))} for x in locations()]}

    @app.post("/api/locations")
    async def locations_save(body: dict):
        """Add a stall or change it: a name, and its invite (link#code) or the link and code apart."""
        items = locations()
        lid = str(body.get("id") or "")
        old = next((x for x in items if x["id"] == lid), None) if lid else None
        url, code = parse_invite(body.get("invite") or "")
        if body.get("url"):
            url = parse_invite(body["url"])[0] or url
        if body.get("code"):
            code = clean_code(body["code"])
        url = url or (old or {}).get("url", "")
        code = code or (old or {}).get("code", "")
        if not url:
            raise HTTPException(400, "Paste the stall's invite (its link with the code), or its link")
        if len(code) < 8:
            raise HTTPException(400, "Type the stall's access code (12 letters and numbers)")
        name = str(body.get("name") or (old or {}).get("name") or "").strip()[:60] or f"Stall {len(items) + 1}"
        entry = {"id": lid or secrets.token_hex(4), "name": name, "url": url, "code": code}
        items = [entry if x["id"] == entry["id"] else x for x in items] if old else items + [entry]
        await run_in_threadpool(cfg.update, {"locations": items})
        return await locations_list()

    @app.post("/api/locations/delete")
    async def locations_delete(body: dict):
        lid = str(body.get("id") or "")
        await run_in_threadpool(cfg.update, {"locations": [x for x in locations() if x["id"] != lid]})
        return await locations_list()

    @app.get("/api/locations/{lid}/status")
    async def location_status(lid: str):
        loc = location(lid)
        try:
            return {"ok": True, **(await run_in_threadpool(stall_summary, loc["url"], loc["code"]))}
        except StallError as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/locations/{lid}/open")
    async def location_open(lid: str):
        loc = location(lid)
        try:
            return {"url": await run_in_threadpool(stall_ticket, loc["url"], loc["code"])}
        except StallError as e:
            raise HTTPException(409, str(e))

    @app.get("/api/locations/{lid}/thumb/{pid}")
    async def location_thumb(lid: str, pid: int):
        loc = location(lid)
        try:
            data, ctype = await run_in_threadpool(stall_thumb, loc["url"], loc["code"], pid)
        except StallError as e:
            raise HTTPException(404, str(e))
        return Response(data, media_type=ctype or "image/jpeg", headers={"Cache-Control": "private, max-age=300"})

    # ---- live updates ----------------------------------------------------
    @app.websocket("/ws")
    async def ws(sock: WebSocket):
        # over the internet only a browser let in with the stall's access code gets live updates
        if not (gate.ok(sock.cookies) if public_only else (authed(sock.cookies) or gate.ok(sock.cookies))):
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

    if public_only:
        from .internet import RateLimit

        limits = {"/api/customer/upload": RateLimit(80, 600), "/api/customer/preview": RateLimit(40, 600)}
        any_req = RateLimit(900, 600)

        @app.middleware("http")
        async def public_filter(request: Request, call_next):
            """Outermost: the internet sees the customer page and nothing else."""
            path = request.url.path
            who = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")
            if gate.ok(request.cookies):  # let in with the stall's access code: the whole dashboard
                if path in REMOTE_LOCAL_ONLY or path.startswith("/api/locations"):
                    return JSONResponse({"detail": "Only at the stall itself"}, status_code=403)
                resp = await call_next(request)
                resp.headers["X-Robots-Tag"] = "noindex"
                return resp
            if path in ("/", "/index.html"):  # customers come with /c; the dashboard asks for the stall's code
                return RedirectResponse("/remote" if gate.enabled() else "/c", status_code=302)
            ok = (path in ("/c", "/favicon.ico", "/icon.png") or path.startswith("/api/customer/")
                  or path.startswith("/static/brand/") or path.startswith("/static/") and gate.enabled()
                  or remote_public(path))
            if not ok:
                return JSONResponse({"detail": "Not found"}, status_code=404)
            if not any_req.allow(who) or (path in limits and not limits[path].allow(who)):
                return JSONResponse({"detail": "Too many photos at once. Please wait a few minutes."}, status_code=429)
            resp = await call_next(request)
            resp.headers["X-Robots-Tag"] = "noindex"
            return resp

    return app
