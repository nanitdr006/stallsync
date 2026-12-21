"""Start StallSync: python -m stallsync [--config config.yaml]"""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import __version__, imaging
from .config import Config, ConfigError, app_dir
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
            "local": f"http://127.0.0.1:{port}/",
        }

    def start_background(self) -> None:
        self._start_event_services()
        try:
            from .ftp_server import start_ftp

            incoming = self.cfg.path.resolve().parent / "ftp_incoming"
            self.ftp = start_ftp(self.cfg, self, incoming)
        except OSError as e:
            log.error("FTP server could not start (port %s busy?): %s", self.cfg.get("sources.ftp.port"), e)

    def stop(self) -> None:
        if self.ftp:
            try:
                self.ftp.close_all()
            except Exception:  # noqa: BLE001
                pass
        if self.watcher:
            self.watcher.stop()
        self.queue.stop()
        self.ingestor.shutdown()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="stallsync", description="Offline live photo-to-print hub")
    ap.add_argument("--config", default=str(app_dir() / "config.yaml"), help="path to config.yaml")
    ap.add_argument("--no-browser", action="store_true", help="do not open the dashboard in a browser")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    try:
        cfg = Config(args.config)
    except ConfigError as e:
        print(f"\n  Problem in {args.config}:\n  {e}\n")
        sys.exit(2)

    hub = Hub(cfg)
    log_file = cfg.event_dir() / "stallsync.log"
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    logging.getLogger().addHandler(fh)

    hub.start_background()

    from .server import create_app

    app = create_app(hub)
    port = int(cfg.get("server.port", 8080))
    urls = hub.urls()
    line = "=" * 64
    print(f"\n{line}\n  StallSync {__version__}  -  event: {cfg.get('event.name')}\n{line}")
    print(f"  Dashboard (this laptop) : {urls['local']}")
    for ip in urls["ips"]:
        print(f"  Phones upload page      : http://{ip}:{port}/up")
    if cfg.get("sources.ftp.enabled"):
        print(f"  Camera FTP              : {urls['ips'][0]}  port {cfg.get('sources.ftp.port')}  "
              f"users: {', '.join(cfg.get('sources.ftp.users') or {})}")
    for f in cfg.get("sources.hot_folders", []):
        print(f"  Hot folder (tethering)  : {cfg.resolve(f)}")
    print(f"  Event files             : {cfg.event_dir()}")
    print(f"{line}\n  Keep this window open. Press Ctrl+C to stop.\n")

    if cfg.get("server.open_browser", True) and not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(urls["local"])).start()

    import uvicorn

    try:
        uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning", ws_ping_interval=20)
    finally:
        hub.stop()


if __name__ == "__main__":
    main()
