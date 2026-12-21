"""Print queue: fills sheets with pieces, waits up to batch_wait_sec, prints, recovers from errors."""
from __future__ import annotations

import collections
import logging
import threading
import time
from pathlib import Path

from . import imaging
from .printing import PrinterError, make_backend

log = logging.getLogger("stallsync.queue")


class PrintQueue:
    def __init__(self, cfg, db, bus, sheets_dir: Path):
        self.cfg = cfg
        self.db = db
        self.bus = bus
        self.sheets_dir = Path(sheets_dir)
        self.sheets_dir.mkdir(parents=True, exist_ok=True)
        self.cond = threading.Condition()
        self.pending: list[int] = []  # photo id per slot of the sheet being filled
        self.pending_product: str | None = None
        self.first_added: float | None = None
        self.jobs: collections.deque[int] = collections.deque()
        self.paused = False
        self.pause_reason = ""
        self.running = False
        self._backend = None
        self._backend_kind = None
        self.printer_ok = True
        self.printer_text = ""
        self._threads: list[threading.Thread] = []

    # ---- backend -------------------------------------------------------
    def backend(self):
        kind = self.cfg.get("print.backend", "auto")
        if self._backend is None or kind != self._backend_kind:
            self._backend = make_backend(kind)
            self._backend_kind = kind
        return self._backend

    def printer_status(self) -> tuple[bool, str]:
        try:
            return self.backend().status(self.cfg.get("print.printer", ""))
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    # ---- public API ----------------------------------------------------
    def start(self) -> None:
        self.running = True
        self._recover()
        for target in (self._worker, self._status_loop):
            t = threading.Thread(target=target, daemon=True, name=target.__name__)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self.running = False
        with self.cond:
            self.cond.notify_all()

    def add(self, photo_id: int, copies: int = 1) -> None:
        copies = max(1, min(int(copies), 50))
        product = self.cfg.product()
        with self.cond:
            if self.pending and self.pending_product != product["id"]:
                self._flush_locked()  # product changed: print what we have with the old layout
            self.pending_product = product["id"]
            self.pending.extend([photo_id] * copies)
            self.db.update_photo(photo_id, status="queued", product=product["id"])
            slots = imaging.sheet_slots(product)
            while len(self.pending) >= slots:
                self._make_job(product["id"], self.pending[:slots])
                self.pending = self.pending[slots:]
            self.first_added = (self.first_added or time.time()) if self.pending else None
            self.cond.notify_all()
        self.bus.publish("photo", photo=self.db.photo(photo_id))
        self.publish_state()

    def flush(self) -> None:
        """Print the half-filled sheet now."""
        with self.cond:
            self._flush_locked()
            self.cond.notify_all()
        self.publish_state()

    def remove_photo(self, photo_id: int) -> None:
        with self.cond:
            self.pending = [p for p in self.pending if p != photo_id]
            if not self.pending:
                self.first_added = None
        self.publish_state()

    def pause(self, reason: str = "Paused by operator") -> None:
        with self.cond:
            self.paused = True
            self.pause_reason = reason
        self.publish_state()

    def resume(self) -> None:
        with self.cond:
            self.paused = False
            self.pause_reason = ""
            self.cond.notify_all()
        self.publish_state()

    def retry(self, job_id: int) -> None:
        job = self.db.job(job_id)
        if not job or job["status"] not in ("error",):
            return
        self.db.update_job(job_id, status="pending", error=None)
        with self.cond:
            self.jobs.appendleft(job_id)
        self.resume()

    def cancel(self, job_id: int) -> None:
        job = self.db.job(job_id)
        if not job or job["status"] not in ("error", "pending"):
            return
        with self.cond:
            if job_id in self.jobs:
                self.jobs.remove(job_id)
        self.db.update_job(job_id, status="cancelled")
        for pid in set(job["photo_ids"]):
            p = self.db.photo(pid)
            if p and p["status"] == "queued":
                self.db.update_photo(pid, status="ready")
                self.bus.publish("photo", photo=self.db.photo(pid))
        self.publish_state()

    def state(self) -> dict:
        product = self.cfg.product()
        with self.cond:
            wait = float(self.cfg.get("print.batch_wait_sec", 15))
            left = None
            if self.first_added:
                left = max(0.0, wait - (time.time() - self.first_added))
            return {
                "pending": len(self.pending),
                "slots": imaging.sheet_slots(product),
                "seconds_left": left,
                "jobs_waiting": len(self.jobs),
                "paused": self.paused,
                "pause_reason": self.pause_reason,
                "printer_ok": self.printer_ok,
                "printer_text": self.printer_text,
                "backend": self.backend().name,
            }

    def publish_state(self) -> None:
        self.bus.publish("queue", queue=self.state())

    # ---- internals -----------------------------------------------------
    def _flush_locked(self) -> None:
        if self.pending:
            self._make_job(self.pending_product or self.cfg.get("active_product"), list(self.pending))
            self.pending = []
            self.first_added = None

    def _make_job(self, product_id: str, ids: list[int]) -> None:
        jid = self.db.add_job(product_id, ids)
        self.jobs.append(jid)
        self.bus.publish("job", job=self.db.job(jid))

    def _recover(self) -> None:
        """After a crash/restart: continue pending jobs, flag interrupted ones."""
        for j in reversed(self.db.jobs(limit=500)):
            if j["status"] == "pending":
                self.jobs.append(j["id"])
            elif j["status"] == "printing":
                self.db.update_job(j["id"], status="error", error="Interrupted by restart - check the printer, then Retry or Cancel")
        in_jobs = set()
        for j in self.db.jobs(limit=500):
            if j["status"] in ("pending", "error", "printing"):
                in_jobs.update(j["photo_ids"])
        for p in self.db.photos(limit=1000, status="queued"):
            if p["id"] not in in_jobs:
                self.pending.append(p["id"])
                self.pending_product = p["product"]
        if self.pending:
            self.first_added = time.time()

    def _status_loop(self) -> None:
        last = None
        while self.running:
            ok, text = self.printer_status()
            self.printer_ok, self.printer_text = ok, text
            if (ok, text) != last:
                last = (ok, text)
                self.publish_state()
            time.sleep(4)

    def _worker(self) -> None:
        while self.running:
            job_id = None
            with self.cond:
                wait = float(self.cfg.get("print.batch_wait_sec", 15))
                if self.pending and self.first_added and time.time() - self.first_added >= wait:
                    self._flush_locked()
                if self.jobs and not self.paused:
                    job_id = self.jobs.popleft()
                else:
                    self.cond.wait(timeout=0.25)
                    continue
            self.publish_state()
            try:
                self._run_job(job_id)
            except Exception:  # noqa: BLE001
                log.exception("job %s crashed", job_id)

    def _run_job(self, job_id: int) -> None:
        job = self.db.job(job_id)
        if not job or job["status"] != "pending":
            return
        try:
            product = self.cfg.product(job["product"])
        except KeyError:
            product = self.cfg.product()
        self.db.update_job(job_id, status="printing")
        self.bus.publish("job", job=self.db.job(job_id))
        try:
            pieces = []
            for pid in job["photo_ids"]:
                p = self.db.photo(pid)
                pieces.append(Path(p["processed_path"]) if p and p.get("processed_path") else None)
            sheet = imaging.compose_sheet(pieces, product)
            path = self.sheets_dir / f"sheet_{job_id:05d}.jpg"
            dpi = int(product["dpi"])
            sheet.save(path, "JPEG", quality=95, dpi=(dpi, dpi), subsampling=0)
            self.db.update_job(job_id, sheet_path=str(path))

            backend = self.backend()
            printer = self.cfg.get("print.printer", "")
            ok, text = backend.status(printer)
            if not ok:
                raise PrinterError(text)
            backend.print_image(path, printer, f"StallSync sheet {job_id}", self.cfg.get("print.scale", "fill"))
        except Exception as e:  # noqa: BLE001
            log.error("print job %s failed: %s", job_id, e)
            self.db.update_job(job_id, status="error", error=str(e))
            self.pause(f"Printer problem: {e}")
            self.bus.publish("alert", level="error", message=f"Sheet {job_id} not printed: {e}")
            self.bus.publish("job", job=self.db.job(job_id))
            return
        now = time.time()
        self.db.update_job(job_id, status="done", finished=now)
        for pid in set(job["photo_ids"]):
            p = self.db.photo(pid)
            if not p:
                continue
            self.db.update_photo(pid, status="printed", printed_at=p.get("printed_at") or now,
                                 prints=(p.get("prints") or 0) + job["photo_ids"].count(pid))
            self.bus.publish("photo", photo=self.db.photo(pid))
        self.bus.publish("job", job=self.db.job(job_id))
        self.publish_state()
