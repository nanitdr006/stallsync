"""Start Dear Moments: python -m stallsync [--config config.yaml]"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import APP_NAME, __version__, imaging
from .config import Config, ConfigError
from .db import DB
from .events import EventBus
from .ingest import HotFolderWatcher, Ingestor
from .netinfo import local_ips
from .printqueue import PrintQueue

log = logging.getLogger("stallsync")


class Hub:
    """Everything that runs on the laptop, wired together.

    The parts that belong to one event (database, queue, watcher) can be swapped
    while the app runs: see switch_event()."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.bus = EventBus()
        self.lock = threading.RLock()
        self.watcher: HotFolderWatcher | None = None
        self.ftp = None
        self.ftp_incoming = cfg.path.resolve().parent / "ftp_incoming"
        self.updater = None  # set by main()
        from . import designs
        from .config import resource_dir

        designs.configure(cfg.path.resolve().parent, resource_dir())  # designs, fonts, pictures
        from . import portrait

        portrait.setup(cfg.path.resolve().parent)  # background blur model (built in, or the better one in models/)
        from .internet import InternetLink

        self.internet = InternetLink(self, cfg.path.resolve().parent / "tools")  # customers on mobile data
        self._ensure_sample_templates()
        self._open_event()

    # ---- one event -------------------------------------------------------
    def _open_event(self) -> None:
        ev = self.cfg.event_dir()
        self.dirs = {
            "originals": ev / "originals",
            "processed": ev / "processed",
            "thumbs": ev / "thumbs",
            "previews": ev / "previews",
            "sheets": ev / "sheets",
        }
        for d in self.dirs.values():
            d.mkdir(parents=True, exist_ok=True)
        self.db = DB(ev / "stallsync.db")
        if self.db.meta("event_name") is None:
            self.db.set_meta("event_name", str(self.cfg.get("event.name") or ev.name))
        self.queue = PrintQueue(self.cfg, self.db, self.bus, self.dirs["sheets"])
        self.ingestor = Ingestor(self.cfg, self.db, self.bus, self.queue, self.dirs)

    def _start_event_services(self) -> None:
        self.queue.start()
        folders = [self.cfg.resolve(f) for f in self.cfg.get("sources.hot_folders", [])]
        if folders:
            since = float(self.db.meta("event_start") or time.time())
            self.watcher = HotFolderWatcher(self.ingestor, folders, bool(self.cfg.get("sources.recursive", True)), since)
            self.watcher.start()

    def _close_event(self) -> None:
        if self.watcher:
            self.watcher.stop()
            self.watcher = None
        self.queue.stop(wait=15)
        self.ingestor.shutdown(wait=True)
        self.db.close()

    def events_root(self) -> Path:
        return self.cfg.event_dir().parent

    def switch_event(self, folder: Path, name: str | None = None) -> None:
        """Close the current event and open another (a new folder starts a new event)."""
        folder = Path(folder).resolve()
        with self.lock:
            self._close_event()
            base = self.cfg.path.resolve().parent
            try:
                rel = str(folder.relative_to(base)).replace("\\", "/")
            except ValueError:
                rel = str(folder)
            changes = {"event": {"folder": rel}}
            if name:
                changes["event"]["name"] = name
            self.cfg.update(changes)
            self._open_event()
            if name:
                self.db.set_meta("event_name", name)
            elif self.db.meta("event_name"):
                self.cfg.update({"event": {"name": self.db.meta("event_name")}})
            if name:
                self.db.set_meta("event_date", "")
                self.cfg.update({"event": {"date_text": ""}})
            elif self.db.meta("event_date") is not None:  # each event keeps its own printed date
                self.cfg.update({"event": {"date_text": self.db.meta("event_date")}})
            self._start_event_services()
        log.info("switched to event %s", folder)
        self.bus.publish("event_switched", event=self.cfg.get("event"))

    # ---- whole app -------------------------------------------------------
    def _ensure_sample_templates(self) -> None:
        base = self.cfg.path.resolve().parent
        for pid, p in self.cfg.get("products").items():
            t = p.get("template") or ""
            if t and Path(t).name.startswith("sample_frame") and not (base / t).exists():
                imaging.make_sample_frame(base / t, p)
                log.info("created sample frame %s", t)

    def urls(self) -> dict:
        port = int(self.cfg.get("server.port", 8080))
        ips = local_ips()
        return {
            "ips": ips,
            "dashboard": f"http://{ips[0]}:{port}/",
            "upload": f"http://{ips[0]}:{port}/up",
            "customer": f"http://{ips[0]}:{port}/c",
            "customer_internet": self.internet.public_url(),
            "camera": (f"https://{ips[0]}:{self.cfg.get('server.https_port')}/up#camera"
                       if self.cfg.get("server.https_port") else ""),
            "local": f"http://127.0.0.1:{port}/",
        }

    def start_background(self) -> None:
        self._start_event_services()
        try:
            from .ftp_server import start_ftp

            self.ftp = start_ftp(self.cfg, self, self.ftp_incoming)
        except OSError as e:
            log.error("FTP server could not start (port %s busy?): %s", self.cfg.get("sources.ftp.port"), e)
        self.internet.apply()

    def reload_ftp_users(self) -> None:
        from .ftp_server import reload_users

        reload_users(self.ftp, self.cfg, self.ftp_incoming)

    def stop(self) -> None:
        try:
            self.internet.shutdown()
        except Exception:  # noqa: BLE001
            pass
        if self.ftp:
            try:
                self.ftp.close_all()
            except Exception:  # noqa: BLE001
                pass
        if self.watcher:
            self.watcher.stop()
        self.queue.stop()
        self.ingestor.shutdown()


# ---------------------------------------------------------------------------
# desktop helpers
# ---------------------------------------------------------------------------
def show_error(title: str, message: str) -> None:
    log.error("%s: %s", title, message)
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
            return
        except Exception:  # noqa: BLE001
            pass
    print(f"\n  {title}\n  {message}\n", file=sys.stderr)


def stallsync_running(port: int) -> bool:
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.load(r).get("app") == "stallsync"
    except Exception:  # noqa: BLE001
        return False


def port_free(port: int) -> bool:
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def open_dashboard(url: str) -> None:
    """Open the dashboard: as its own window with Microsoft Edge when possible."""
    if sys.platform == "win32":
        import os
        import subprocess

        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
            edge = Path(base or "") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if base and edge.exists():
                try:
                    subprocess.Popen([str(edge), f"--app={url}", "--window-size=1440,900"], close_fds=True)
                    return
                except OSError:
                    break
    webbrowser.open(url)


def setup_logging(data: Path, console: bool) -> None:
    from logging.handlers import RotatingFileHandler

    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    data.mkdir(parents=True, exist_ok=True)
    fh = RotatingFileHandler(data / "stallsync.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if console:
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S"))
        root.addHandler(sh)


def run_tray(hub, server, url: str) -> bool:
    """System-tray icon (Windows). Returns False if a tray is not available here."""
    try:
        import pystray

        from .icon import make_icon
    except Exception:  # noqa: BLE001
        return False

    def open_folder(*_):
        import os

        os.startfile(str(hub.cfg.path.resolve().parent))  # type: ignore[attr-defined]

    def quit_app(icon, *_):
        server.should_exit = True
        icon.stop()

    upload = hub.urls()["upload"]
    menu = pystray.Menu(
        pystray.MenuItem("Open dashboard", lambda *_: open_dashboard(url), default=True),
        pystray.MenuItem(f"Phones: {upload}", None, enabled=False),
        pystray.MenuItem("Open data folder", open_folder),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(f"Quit {APP_NAME}", quit_app),
    )
    icon = pystray.Icon("DearMoments", make_icon(64), f"{APP_NAME} {__version__}", menu)
    hub.tray = icon
    icon.run()
    return True


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------
def start_https(app, cfg, hub):
    """Second web server on HTTPS (same app) so phones may use the live camera. None if off."""
    port = int(cfg.get("server.https_port", 8443) or 0)
    if not port or not port_free(port):
        if port:
            log.warning("HTTPS port %s is busy: live camera off", port)
        return None
    try:
        import uvicorn

        from .tls import ensure_cert

        pair = ensure_cert(cfg.path.resolve().parent / "tls", hub.urls().get("ips"))
        if not pair:
            return None
        srv = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, log_level="warning", ws_ping_interval=20,
                                            log_config=None, ssl_certfile=str(pair[0]), ssl_keyfile=str(pair[1])))
        srv.install_signal_handlers = lambda: None
        threading.Thread(target=srv.run, daemon=True, name="https").start()
        return srv
    except Exception:  # noqa: BLE001
        log.exception("HTTPS (live camera) could not start")
        return None


def main(argv: list[str] | None = None) -> None:
    from .config import data_dir

    ap = argparse.ArgumentParser(prog="stallsync", description="Offline live photo-to-print hub")
    ap.add_argument("--config", default=None, help="path to config.yaml (default: the data folder)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the dashboard")
    ap.add_argument("--console", action="store_true", help="no tray icon; log to this window (Ctrl+C stops)")
    ap.add_argument("--smoke-test", metavar="RESULT_JSON", help="run a self-test and write the result (used by the build)")
    args = ap.parse_args(argv)

    frozen = getattr(sys, "frozen", False)
    if sys.stdout is None or sys.stderr is None:  # windowed .exe: there is no console
        sys.stdout = sys.stderr = open(os.devnull, "w")  # noqa: SIM115

    if args.smoke_test:
        from .selftest import smoke_test

        code = smoke_test(args.smoke_test)
        # end at once: the test's servers and workers are daemon threads, and letting the
        # interpreter tear them down mid-work can crash it after the result is written
        logging.shutdown()
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except Exception:  # noqa: BLE001
                pass
        os._exit(code)

    cfg_path = Path(args.config) if args.config else data_dir() / "config.yaml"
    use_tray = frozen and sys.platform == "win32" and not args.console
    setup_logging(cfg_path.parent, console=not use_tray)
    log.info("%s %s starting (data: %s)", APP_NAME, __version__, cfg_path.parent)
    try:
        cfg = Config(cfg_path)
    except (ConfigError, OSError) as e:
        show_error(f"{APP_NAME} could not start", f"Problem in {cfg_path}:\n\n{e}")
        sys.exit(2)

    port = int(cfg.get("server.port", 8080))
    local = f"http://127.0.0.1:{port}/"
    if stallsync_running(port):  # double-clicked again: just show the dashboard
        open_dashboard(local)
        return
    if not port_free(port):
        show_error(f"{APP_NAME} could not start",
                   f"Port {port} is used by another program.\n\nClose it, or change server.port in\n{cfg_path}")
        sys.exit(3)

    hub = Hub(cfg)
    hub.start_background()

    import uvicorn

    from .server import create_app
    from .updater import Updater

    app = create_app(hub)
    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=port, log_level="warning",
                                           ws_ping_interval=20, log_config=None))

    def request_exit() -> None:
        server.should_exit = True
        if https is not None:
            https.should_exit = True
        tray = getattr(hub, "tray", None)
        if tray is not None:
            tray.stop()

    https = start_https(app, cfg, hub)

    hub.updater = Updater(cfg, hub.bus, __version__, on_exit=request_exit)
    if cfg.get("update.auto_check", True):
        hub.updater.check_in_background(8)

    urls = hub.urls()
    if not use_tray:
        line = "=" * 64
        print(f"\n{line}\n  {APP_NAME} {__version__}  -  event: {cfg.get('event.name')}\n{line}")
        print(f"  Dashboard (this laptop) : {local}")
        for ip in urls["ips"]:
            print(f"  Phones upload page      : http://{ip}:{port}/up")
        if https is not None:
            print(f"  Phones live camera      : https://{urls['ips'][0] if urls['ips'] else 'LAPTOP-IP'}:{cfg.get('server.https_port')}/up#camera")
        print(f"  Data folder             : {cfg_path.parent}")
        print(f"{line}\n  Keep this window open. Press Ctrl+C to stop.\n")

    def open_when_ready() -> None:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        if cfg.get("server.open_browser", True) and not args.no_browser:
            open_dashboard(local)

    threading.Thread(target=open_when_ready, daemon=True).start()
    try:
        if use_tray:
            t = threading.Thread(target=server.run, daemon=True, name="web")
            t.start()
            if not run_tray(hub, server, local):
                t.join()
            else:
                server.should_exit = True
                t.join(10)
        else:
            server.run()
    finally:
        hub.stop()
        log.info("%s stopped", APP_NAME)


if __name__ == "__main__":
    main()
