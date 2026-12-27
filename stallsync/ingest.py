"""Getting photos in: hot folders (USB tethering, Syncthing), FTP, HTTP upload."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from . import imaging

log = logging.getLogger("stallsync.ingest")

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(s: str, limit: int = 60) -> str:
    return _SAFE.sub("_", s).strip("._")[:limit] or "photo"


def is_temp_name(name: str) -> bool:
    low = name.lower()
    return (
        low.startswith((".", "~", "_tmp"))
        or low.endswith((".tmp", ".part", ".partial", ".crdownload", ".download", ".filepart"))
        or ".syncthing." in low
    )


class Ingestor:
    def __init__(self, cfg, db, bus, queue, dirs: dict[str, Path]):
        self.cfg = cfg
        self.db = db
        self.bus = bus
        self.queue = queue
        self.dirs = dirs
        for d in dirs.values():
            d.mkdir(parents=True, exist_ok=True)
        self.pool = ThreadPoolExecutor(max_workers=int(cfg.get("processing.workers", 3)), thread_name_prefix="process")
        self._photo_locks: dict[int, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def accepts(self, name: str) -> bool:
        exts = [e.lower() for e in self.cfg.get("sources.extensions", [])]
        return Path(name).suffix.lower() in exts and not is_temp_name(Path(name).name)

    # ---- receive ---------------------------------------------------------
    def submit_bytes(self, data: bytes, source: str, name: str, product: str | None = None,
                     extra: dict | None = None) -> tuple[int | None, bool]:
        """Returns (photo_id, is_new). product: print size chosen on the phone (else the active one).
        extra: design / texts / name / wanted chosen by a customer."""
        sha1 = hashlib.sha1(data).hexdigest()
        pid = self.db.add_photo(sha1, source, name, product or self.cfg.get("active_product"))
        if pid is not None and extra:
            self.db.update_photo(pid, **{k: v for k, v in extra.items() if k in ("design", "texts", "name", "wanted")})
        if pid is None:
            dup = self.db.one("SELECT id FROM photos WHERE sha1=?", (sha1,))
            return (dup["id"] if dup else None), False
        dest = self._orig_path(pid, source, name)
        tmp = dest.with_name(dest.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        self._registered(pid, dest, source)
        return pid, True

    def submit_file(self, path: Path, source: str, move: bool = False) -> tuple[int | None, bool]:
        path = Path(path)
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        sha1 = h.hexdigest()
        pid = self.db.add_photo(sha1, source, path.name, self.cfg.get("active_product"))
        if pid is None:
            if move:
                path.unlink(missing_ok=True)
            dup = self.db.one("SELECT id FROM photos WHERE sha1=?", (sha1,))
            return (dup["id"] if dup else None), False
        dest = self._orig_path(pid, source, path.name)
        if move:
            shutil.move(str(path), dest)
        else:
            shutil.copy2(path, dest)
        self._registered(pid, dest, source)
        return pid, True

    def _orig_path(self, pid: int, source: str, name: str) -> Path:
        ext = Path(name).suffix.lower() or ".jpg"
        return self.dirs["originals"] / f"{pid:05d}_{safe_name(source, 24)}_{safe_name(Path(name).stem, 40)}{ext}"

    def _registered(self, pid: int, dest: Path, source: str) -> None:
        self.db.update_photo(pid, orig_path=str(dest))
        self.db.device_seen(source)
        log.info("photo %s received from %s", pid, source)
        self.bus.publish("photo", photo=self.db.photo(pid))
        self.bus.publish("devices", devices=self.db.devices())
        self.pool.submit(self._process_safe, pid, True, 0)

    # ---- processing ------------------------------------------------------
    def look_for(self, photo: dict) -> dict:
        """The photo's own colour look, or the event's default."""
        return photo.get("adjust") or self.cfg.get("adjust", {}) or {}

    def design_for(self, photo: dict, product: dict) -> dict | None:
        """The photo's own design, else its product's ('none' = no design)."""
        from . import designs

        did = photo.get("design") or product.get("design") or ""
        return designs.get_design(did) if did and did != "none" else None

    def reprocess(self, pid: int, print_copies: int = 0) -> None:
        self.pool.submit(self._process_safe, pid, False, print_copies)

    def _photo_lock(self, pid: int) -> threading.Lock:
        with self._locks_guard:
            lock = self._photo_locks.get(pid)
            if lock is None:
                if len(self._photo_locks) > 500:  # forget idle locks now and then
                    for k in [k for k, v in self._photo_locks.items() if not v.locked()]:
                        del self._photo_locks[k]
                lock = self._photo_locks[pid] = threading.Lock()
            return lock

    def _process_safe(self, pid: int, first: bool, print_copies: int) -> None:
        try:
            with self._photo_lock(pid):  # one photo is never processed twice at the same time
                self.process(pid, first, print_copies)
        except Exception as e:  # noqa: BLE001
            log.exception("processing photo %s failed", pid)
            self.db.update_photo(pid, status="error", error=str(e))
            self.bus.publish("photo", photo=self.db.photo(pid))
            self.bus.publish("alert", level="error", message=f"Photo {pid} could not be processed: {e}")

    def process(self, pid: int, first: bool = True, print_copies: int = 0) -> None:
        photo = self.db.photo(pid)
        if not photo:
            return
        try:
            product = self.cfg.product(photo["product"])
        except KeyError:
            product = self.cfg.product()
        if photo["status"] != "queued":
            self.db.update_photo(pid, status="processing")
            self.bus.publish("photo", photo=self.db.photo(pid))
        img = imaging.process_photo(
            Path(photo["orig_path"]), product, self.look_for(photo), self.cfg.get("event", {}),
            self.cfg.path.resolve().parent, manual_crop=photo.get("crop"), rotate=photo.get("rotate") or 0,
            design=self.design_for(photo, product), values={"name": photo.get("name") or "", "texts": photo.get("texts") or {}},
        )
        processed = self.dirs["processed"] / f"{pid:05d}.jpg"
        thumb = self.dirs["thumbs"] / f"{pid:05d}.jpg"
        imaging.save_outputs(img, processed, thumb, int(product["dpi"]))
        fields = {"processed_path": str(processed), "thumb_path": str(thumb), "error": None}
        if photo["status"] != "queued":
            fields["status"] = "printed" if photo["status"] == "printed" else "ready"
            if photo["status"] == "rejected":
                fields["status"] = "rejected"
        if not photo.get("processed_at"):
            fields["processed_at"] = time.time()
        self.db.update_photo(pid, **fields)
        self.bus.publish("photo", photo=self.db.photo(pid))
        customer = str(photo.get("source") or "").startswith("customer:")
        if first and self.cfg.get("print.mode") == "auto" and (not customer or self.cfg.get("customer.auto_print")):
            self.queue.add(pid, int(photo.get("wanted") or self.cfg.get("print.copies", 1)))
        elif print_copies:
            self.queue.add(pid, print_copies)

    def shutdown(self, wait: bool = False) -> None:
        self.pool.shutdown(wait=wait, cancel_futures=not wait)


class _Handler(FileSystemEventHandler):
    def __init__(self, watcher: "HotFolderWatcher"):
        self.w = watcher

    def on_created(self, event):
        if not event.is_directory:
            self.w.candidate(event.src_path)

    def on_modified(self, event):
        if not event.is_directory:
            self.w.candidate(event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            self.w.candidate(event.dest_path)


class HotFolderWatcher:
    """Watches folders (tethering software output, Syncthing folders) for new photos.

    A file is taken only once its size has stopped changing and it can be opened,
    so half-written files are never processed."""

    STABLE_SEC = 0.35
    GIVE_UP_SEC = 180

    def __init__(self, ingestor: Ingestor, folders: list[Path], recursive: bool, since: float):
        self.ing = ingestor
        self.folders = [Path(f).resolve() for f in folders]
        self.recursive = recursive
        self.since = since
        self.pending: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.observer = Observer()
        self.running = False

    def start(self) -> None:
        handler = _Handler(self)
        for f in self.folders:
            f.mkdir(parents=True, exist_ok=True)
            self.observer.schedule(handler, str(f), recursive=self.recursive)
            log.info("watching hot folder %s", f)
        self.observer.start()
        self.running = True
        threading.Thread(target=self._loop, daemon=True, name="hotfolder").start()
        threading.Thread(target=self._initial_scan, daemon=True, name="hotfolder-scan").start()

    def stop(self) -> None:
        self.running = False
        self.observer.stop()
        try:
            self.observer.join(5)
        except RuntimeError:
            pass

    def _initial_scan(self) -> None:
        """Pick up photos that arrived while the app was closed (only since the event started)."""
        for root in self.folders:
            it = root.rglob("*") if self.recursive else root.glob("*")
            for p in it:
                try:
                    if p.is_file() and p.stat().st_mtime >= self.since:
                        self.candidate(str(p))
                except OSError:
                    pass

    def candidate(self, path: str) -> None:
        if not self.ing.accepts(path):
            return
        with self.lock:
            st = self.pending.get(path)
            if st is None:
                self.pending[path] = {"first": time.time(), "size": -1, "mtime": -1, "since": time.time()}

    def source_for(self, path: Path) -> str:
        for root in self.folders:
            try:
                rel = path.resolve().relative_to(root)
            except ValueError:
                continue
            parts = rel.parts
            return "folder:" + (parts[0] if len(parts) > 1 else root.name)
        return "folder"

    def _loop(self) -> None:
        while self.running:
            time.sleep(0.15)
            now = time.time()
            ready = []
            with self.lock:
                for path, st in list(self.pending.items()):
                    try:
                        s = os.stat(path)
                    except FileNotFoundError:
                        del self.pending[path]  # renamed or deleted (e.g. temp file)
                        continue
                    except OSError:
                        continue
                    if s.st_size != st["size"] or s.st_mtime != st["mtime"]:
                        st.update(size=s.st_size, mtime=s.st_mtime, since=now)
                    elif s.st_size > 0 and now - st["since"] >= self.STABLE_SEC:
                        ready.append(path)
                        del self.pending[path]
                        continue
                    if now - st["first"] > self.GIVE_UP_SEC:
                        log.warning("gave up waiting for %s to finish writing", path)
                        del self.pending[path]
            for path in ready:
                try:
                    with open(path, "rb"):
                        pass  # Windows: fails while the writer still holds the file
                except OSError:
                    self.candidate(path)
                    continue
                try:
                    self.ing.submit_file(Path(path), self.source_for(Path(path)))
                except Exception:  # noqa: BLE001
                    log.exception("could not ingest %s", path)
