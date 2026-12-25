"""Print queue.

* Pieces (magnets) are collected per product until a sheet is full, or until
  `batch_wait_sec` has passed; then the sheet becomes a print job.
* Every printer has its own worker. A free printer takes the next job, so two
  printers print twice as many sheets.
* If a printer fails, only that printer is paused and the sheet goes back to the
  front of the queue, so another printer (or the same one after Resume) prints it.
"""
from __future__ import annotations

import collections
import logging
import threading
import time
from pathlib import Path

from . import imaging
from .printing import PrinterError, make_backend

log = logging.getLogger("stallsync.queue")


class PrinterSlot:
    def __init__(self, name: str):
        self.name = name  # "" = system default printer
        self.paused = False
        self.reason = ""
        self.ok = True
        self.text = ""
        self.busy_job: int | None = None
        self.removed = False
        self.thread: threading.Thread | None = None

    def public(self, default_name: str) -> dict:
        label = self.name or (f"Default printer ({default_name})" if default_name else "Default printer")
        return {"name": self.name, "label": label, "ok": self.ok, "text": self.text,
                "paused": self.paused, "reason": self.reason, "busy_job": self.busy_job}


class PrintQueue:
    def __init__(self, cfg, db, bus, sheets_dir: Path):
        self.cfg = cfg
        self.db = db
        self.bus = bus
        self.sheets_dir = Path(sheets_dir)
        self.sheets_dir.mkdir(parents=True, exist_ok=True)
        self.cond = threading.Condition()
        self.pending: dict[str, list[int]] = {}  # product id -> photo id per slot of the sheet being filled
        self.first_added: dict[str, float] = {}
        self.jobs: collections.deque[int] = collections.deque()
        self.paused = False
        self.pause_reason = ""
        self.running = False
        self.printers: dict[str, PrinterSlot] = {}
        self._backend = None
        self._backend_kind = None
        self._default_name = ""
        self._threads: list[threading.Thread] = []

    # ---- backend -------------------------------------------------------
    def backend(self):
        kind = self.cfg.get("print.backend", "auto")
        if self._backend is None or kind != self._backend_kind:
            self._backend = make_backend(kind)
            self._backend_kind = kind
        return self._backend

    def paper_for(self, product: dict) -> dict | None:
        """Paper the printer should use for this product's sheet (None = driver default)."""
        if self.cfg.get("print.paper", "auto") != "auto":
            return None
        from .layout import compute_layout, paper_code

        lay = compute_layout(product)
        w, h = lay["sheet_in"]
        return {"preset": product["sheet"].get("preset"), "code": paper_code(product["sheet"]),
                "w_in": min(w, h), "h_in": max(w, h)}

    def printer_status(self, name: str) -> tuple[bool, str]:
        try:
            return self.backend().status(name)
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    # ---- lifecycle -----------------------------------------------------
    def start(self) -> None:
        self.running = True
        self._recover()
        for target in (self._ticker, self._status_loop):
            t = threading.Thread(target=target, daemon=True, name=target.__name__)
            t.start()
            self._threads.append(t)
        self.sync_printers()

    def stop(self, wait: float = 0) -> None:
        self.running = False
        with self.cond:
            self.cond.notify_all()
        if wait:
            end = time.time() + wait
            for t in self._threads + [s.thread for s in self.printers.values() if s.thread]:
                t.join(max(0.0, end - time.time()))

    def sync_printers(self) -> None:
        """Start/stop printer workers to match print.printers in the settings."""
        names = list(self.cfg.get("print.printers") or [""])
        with self.cond:
            for name, slot in list(self.printers.items()):
                if name not in names:
                    slot.removed = True
                    del self.printers[name]
            for name in names:
                if name not in self.printers:
                    slot = PrinterSlot(name)
                    self.printers[name] = slot
                    if self.running:
                        slot.thread = threading.Thread(target=self._worker, args=(slot,), daemon=True,
                                                       name=f"printer:{name or 'default'}")
                        slot.thread.start()
            self.cond.notify_all()
        self.publish_state()

    # ---- adding work ---------------------------------------------------
    def add(self, photo_id: int, copies: int = 1) -> None:
        copies = max(1, min(int(copies), 50))
        photo = self.db.photo(photo_id)
        if not photo:
            return
        try:
            product = self.cfg.product(photo.get("product"))
        except KeyError:
            product = self.cfg.product()
        pid = product["id"]
        with self.cond:
            bucket = self.pending.setdefault(pid, [])
            bucket.extend([photo_id] * copies)
            self.db.update_photo(photo_id, status="queued", product=pid)
            slots = max(1, imaging.sheet_slots(product))
            # full sheets print by themselves only when that is switched on; otherwise they
            # wait for "Print" and further photos start the next sheet
            while self.cfg.get("print.auto_print_full", False) and len(bucket) >= slots:
                self._make_job(pid, bucket[:slots])
                del bucket[:slots]
            if bucket:
                self.first_added.setdefault(pid, time.time())
            else:
                self.first_added.pop(pid, None)
            self.cond.notify_all()
        self.bus.publish("photo", photo=self.db.photo(photo_id))
        self.publish_state()

    def _slots(self, product_id: str) -> int:
        try:
            return max(1, imaging.sheet_slots(self.cfg.product(product_id)))
        except KeyError:
            return 1

    def flush(self, product_id: str | None = None, sheet: int | None = None) -> int:
        """Print now: every waiting sheet, the sheets of one product, or one sheet of it.
        Returns the number of sheets sent."""
        n = 0
        with self.cond:
            for pid in list(self.pending):
                if product_id is not None and pid != product_id:
                    continue
                bucket = self.pending.get(pid) or []
                slots = self._slots(pid)
                if sheet is None:
                    while bucket:
                        self._make_job(pid, bucket[:slots])
                        del bucket[:slots]
                        n += 1
                elif 0 <= sheet * slots < len(bucket):
                    self._make_job(pid, bucket[sheet * slots:(sheet + 1) * slots])
                    del bucket[sheet * slots:(sheet + 1) * slots]
                    n += 1
                if not bucket:
                    self.first_added.pop(pid, None)
            self.cond.notify_all()
        self.publish_state()
        return n

    def print_full_sheets(self) -> int:
        """Send every full sheet (when "print full sheets by themselves" is switched on)."""
        n = 0
        with self.cond:
            for pid, bucket in self.pending.items():
                slots = self._slots(pid)
                while len(bucket) >= slots:
                    self._make_job(pid, bucket[:slots])
                    del bucket[:slots]
                    n += 1
                if not bucket:
                    self.first_added.pop(pid, None)
            self.cond.notify_all()
        self.publish_state()
        return n

    def remove_photo(self, photo_id: int) -> bool:
        """Take a photo out of the sheets still being filled. True if it was there."""
        found = False
        with self.cond:
            for pid, bucket in self.pending.items():
                if photo_id in bucket:
                    found = True
                    bucket[:] = [p for p in bucket if p != photo_id]
                    if not bucket:
                        self.first_added.pop(pid, None)
        self.publish_state()
        return found

    def remove_slot(self, product_id: str, index: int) -> int | None:
        """Take one piece off the sheet being filled. Returns the photo id, or None."""
        with self.cond:
            bucket = self.pending.get(product_id) or []
            if not 0 <= index < len(bucket):
                return None
            photo_id = bucket.pop(index)
            if not bucket:
                self.first_added.pop(product_id, None)
            still = any(photo_id in b for b in self.pending.values())
        if not still:
            p = self.db.photo(photo_id)
            if p and p["status"] == "queued" and not self._in_jobs(photo_id):
                self.db.update_photo(photo_id, status="printed" if p.get("prints") else "ready")
                self.bus.publish("photo", photo=self.db.photo(photo_id))
        self.publish_state()
        return photo_id

    def restart_timers(self) -> None:
        """Count down again from now (when the timer is switched back on)."""
        with self.cond:
            for pid in list(self.first_added):
                self.first_added[pid] = time.time()
            self.cond.notify_all()
        self.publish_state()

    def clear_sheet(self, product_id: str, sheet: int | None = None) -> int:
        """Empty one waiting sheet (or all of this product); its photos go back to Waiting."""
        if sheet is None:
            n = 0
            while self.remove_slot(product_id, 0) is not None:
                n += 1
            return n
        slots = self._slots(product_id)
        with self.cond:
            count = max(0, min(slots, len(self.pending.get(product_id) or []) - sheet * slots))
        n = 0
        for _ in range(count):
            if self.remove_slot(product_id, sheet * slots) is not None:
                n += 1
        return n

    def _in_jobs(self, photo_id: int) -> bool:
        return any(photo_id in (self.db.job(j) or {}).get("photo_ids", []) for j in list(self.jobs))

    def pending_sheet_pdf(self, product_id: str, sheet: int = 0) -> bytes:
        """A waiting sheet at full print quality, as a PDF (not printed, nothing changes)."""
        from . import pdfsheet

        product = self.cfg.product(product_id)
        slots = self._slots(product_id)
        with self.cond:
            ids = list(self.pending.get(product_id) or [])[sheet * slots:(sheet + 1) * slots]
        if not ids:
            raise KeyError("empty sheet")
        pieces = []
        for pid in ids:
            p = self.db.photo(pid)
            path = p and p.get("processed_path")
            pieces.append(Path(path) if path and Path(path).exists() else None)
        img = imaging.compose_sheet(pieces, product, label=self.cfg.get("event.name", ""),
                                    gap_logo=self.gap_logo(product_id))
        if self.cfg.get("print.mirror"):
            img = imaging.ImageOps.mirror(img)
        return pdfsheet.image_to_pdf(img, int(product["dpi"]), f"{product.get('label', '')} sheet {sheet + 1}")

    def preview_sheet(self, product_id: str, sheet: int = 0, max_px: int = 1000) -> bytes:
        """JPEG of one waiting sheet, exactly as it will print (small)."""
        import io

        product = self.cfg.product(product_id)
        slots = self._slots(product_id)
        with self.cond:
            ids = list(self.pending.get(product_id) or [])[sheet * slots:(sheet + 1) * slots]
        small = dict(product)
        lay_w, lay_h = (float(v) for v in imaging.compute_layout(product)["sheet_in"])
        small["dpi"] = max(30, min(int(product["dpi"]), int(max_px / max(lay_w, lay_h))))
        pieces = []
        for pid in ids:
            p = self.db.photo(pid)
            path = p and (p.get("thumb_path") or p.get("processed_path"))
            pieces.append(Path(path) if path and Path(path).exists() else None)
        sheet = imaging.compose_sheet(pieces, small, gap_logo=self.gap_logo(product_id))
        if self.cfg.get("print.mirror"):
            sheet = imaging.ImageOps.mirror(sheet)
        buf = io.BytesIO()
        sheet.save(buf, "JPEG", quality=85)
        return buf.getvalue()

    def gap_logo(self, product_id: str) -> dict | None:
        """Logo between the pieces of this size's sheets, if switched on."""
        from . import designs

        g = self.cfg.get("print.gap_logo") or {}
        if not g.get("enabled"):
            return None
        if g.get("products") and product_id not in g["products"]:
            return None
        im = designs.load_asset(g.get("image") or "b:mark.png")
        if im is None:
            return None
        return {"image": im, "size": g.get("size", 0.8), "margins": bool(g.get("margins"))}

    def printer_options(self, name: str) -> dict:
        return dict((self.cfg.get("print.printer_options") or {}).get(name or "", {}) or {})

    def print_test(self, printer: str, product_id: str | None = None) -> None:
        """Print a calibration sheet (boxes where the pieces go + a 100 mm ruler) in the background."""
        product = self.cfg.product(product_id) if product_id else self.cfg.product()

        def run():
            name = printer or "Default printer"
            try:
                sheet = imaging.calibration_sheet(product)
                path = self.sheets_dir / "test_sheet.jpg"
                sheet.save(path, "JPEG", quality=imaging.PRINT_JPEG_QUALITY, dpi=(int(product["dpi"]),) * 2, subsampling=0)
                self.backend().print_image(path, printer, "Dear Moments test sheet", self.cfg.get("print.scale", "fill"),
                                           paper=self.paper_for(product), options=self.printer_options(printer))
                self.bus.publish("alert", level="info", message=f"Test sheet sent to {name}. Measure the 100 mm line.")
            except Exception as e:  # noqa: BLE001
                log.exception("test print failed")
                self.bus.publish("alert", level="error", message=f"Test sheet on {name} failed: {e}")

        threading.Thread(target=run, daemon=True, name="test-print").start()

    # ---- operator controls ---------------------------------------------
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

    def pause_printer(self, name: str, reason: str = "Paused by operator") -> None:
        with self.cond:
            slot = self.printers.get(name)
            if slot:
                slot.paused, slot.reason = True, reason
        self.publish_state()

    def resume_printer(self, name: str) -> None:
        with self.cond:
            slot = self.printers.get(name)
            if slot:
                slot.paused, slot.reason = False, ""
            self.cond.notify_all()
        self.publish_state()

    def retry(self, job_id: int) -> None:
        job = self.db.job(job_id)
        if not job or job["status"] != "error":
            return
        self.db.update_job(job_id, status="pending", error=None)
        with self.cond:
            self.jobs.appendleft(job_id)
            self.cond.notify_all()
        self.bus.publish("job", job=self.db.job(job_id))
        self.publish_state()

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
                self.db.update_photo(pid, status="printed" if p.get("prints") else "ready")
                self.bus.publish("photo", photo=self.db.photo(pid))
        self.bus.publish("job", job=self.db.job(job_id))
        self.publish_state()

    # ---- state for the dashboard ----------------------------------------
    def state(self) -> dict:
        wait = float(self.cfg.get("print.batch_wait_sec", 15))
        timer = bool(self.cfg.get("print.batch_timer", True))
        products = self.cfg.get("products") or {}
        with self.cond:
            buckets = []
            for pid, bucket in self.pending.items():
                if not bucket or pid not in products:
                    continue
                started = self.first_added.get(pid)
                slots = max(1, imaging.sheet_slots(products[pid]))
                buckets.append({
                    "sheets": -(-len(bucket) // slots),  # waiting sheets of this product
                    "full_sheets": len(bucket) // slots,
                    "product": pid,
                    "label": products[pid].get("label", pid),
                    "size_in": products[pid].get("size_in"),
                    "pending": len(bucket),
                    "photo_ids": list(bucket),
                    "slots": imaging.sheet_slots(products[pid]),
                    "seconds_left": (max(0.0, wait - (time.time() - started)) if started and timer else None),
                })
            printers = [s.public(self._default_name) for s in self.printers.values()]
            active = self.cfg.get("active_product")
            act = next((b for b in buckets if b["product"] == active), None)
            return {
                "buckets": buckets,
                # the active product's sheet (kept for simple displays)
                "pending": act["pending"] if act else 0,
                "slots": imaging.sheet_slots(self.cfg.product()),
                "seconds_left": act["seconds_left"] if act else None,
                "jobs_waiting": len(self.jobs),
                "timer": timer,
                "auto_print_full": bool(self.cfg.get("print.auto_print_full", False)),
                "batch_wait_sec": wait,
                "paused": self.paused,
                "pause_reason": self.pause_reason,
                "printers": printers,
                "printer_ok": all(p["ok"] and not p["paused"] for p in printers),
                "printer_text": "; ".join(p["text"] for p in printers if p["text"]),
                "backend": self.backend().name,
            }

    def publish_state(self) -> None:
        self.bus.publish("queue", queue=self.state())

    # ---- internals -----------------------------------------------------
    def _flush_locked(self, pid: str) -> None:
        bucket = self.pending.get(pid)
        if bucket:
            self._make_job(pid, list(bucket))
            bucket.clear()
        self.first_added.pop(pid, None)

    def _make_job(self, product_id: str, ids: list[int]) -> None:
        jid = self.db.add_job(product_id, ids)
        self.jobs.append(jid)
        self.bus.publish("job", job=self.db.job(jid))

    def _recover(self) -> None:
        """After a crash/restart: continue pending jobs, flag interrupted ones, refill sheets."""
        for j in reversed(self.db.jobs(limit=1000)):
            if j["status"] == "pending":
                self.jobs.append(j["id"])
            elif j["status"] == "printing":
                self.db.update_job(j["id"], status="error",
                                   error="Interrupted by a restart. Check the printer, then press Retry or Cancel.")
        in_jobs = set()
        for j in self.db.jobs(limit=1000):
            if j["status"] in ("pending", "error", "printing"):
                in_jobs.update(j["photo_ids"])
        for p in reversed(self.db.photos(limit=2000, status="queued")):
            if p["id"] not in in_jobs:
                pid = p["product"] if p["product"] in (self.cfg.get("products") or {}) else self.cfg.get("active_product")
                self.pending.setdefault(pid, []).append(p["id"])
                self.first_added.setdefault(pid, time.time())

    def _ticker(self) -> None:
        """Turns half-full sheets into jobs when their wait time is over."""
        while self.running:
            changed = False
            with self.cond:
                wait = float(self.cfg.get("print.batch_wait_sec", 15))
                timer = bool(self.cfg.get("print.batch_timer", True))
                now = time.time()
                for pid, started in list(self.first_added.items()):
                    if timer and now - started >= wait:
                        self._flush_locked(pid)
                        changed = True
                if changed:
                    self.cond.notify_all()
            if changed:
                self.publish_state()
            time.sleep(0.2)

    def _status_loop(self) -> None:
        last = None
        while self.running:
            try:
                self._default_name = self.backend().default_printer()
            except Exception:  # noqa: BLE001
                self._default_name = ""
            for slot in list(self.printers.values()):
                slot.ok, slot.text = self.printer_status(slot.name)
            snap = [(s.name, s.ok, s.text) for s in self.printers.values()]
            if snap != last:
                last = snap
                self.publish_state()
            for _ in range(20):  # every ~4 s, but stop quickly on shutdown
                if not self.running:
                    return
                time.sleep(0.2)

    def _worker(self, slot: PrinterSlot) -> None:
        while self.running and not slot.removed:
            with self.cond:
                if self.paused or slot.paused or not self.jobs:
                    self.cond.wait(timeout=0.5)
                    continue
                job_id = self.jobs.popleft()
                slot.busy_job = job_id
            self.publish_state()
            try:
                self._run_job(job_id, slot)
            except Exception:  # noqa: BLE001
                log.exception("job %s crashed", job_id)
            finally:
                slot.busy_job = None
                self.publish_state()

    def _run_job(self, job_id: int, slot: PrinterSlot) -> None:
        job = self.db.job(job_id)
        if not job or job["status"] != "pending":
            return
        try:
            product = self.cfg.product(job["product"])
        except KeyError:
            product = self.cfg.product()
        started = time.time()
        self.db.update_job(job_id, status="printing", printer=slot.name)
        self.bus.publish("job", job=self.db.job(job_id))
        try:
            pieces = []
            for pid in job["photo_ids"]:
                p = self.db.photo(pid)
                pieces.append(Path(p["processed_path"]) if p and p.get("processed_path") else None)
            ids = sorted(set(job["photo_ids"]))
            label = (f"{self.cfg.get('event.name', '')}  ·  sheet {job_id}  ·  "
                     + " ".join(f"#{i}" for i in ids[:30]) + (" …" if len(ids) > 30 else ""))
            sheet = imaging.compose_sheet(pieces, product, label=label, gap_logo=self.gap_logo(product["id"]))
            if self.cfg.get("print.mirror"):  # sublimation / transfer paper
                sheet = imaging.ImageOps.mirror(sheet)
            path = self.sheets_dir / f"sheet_{job_id:05d}.jpg"
            dpi = int(product["dpi"])
            sheet.save(path, "JPEG", quality=imaging.PRINT_JPEG_QUALITY, dpi=(dpi, dpi), subsampling=0)
            self.db.update_job(job_id, sheet_path=str(path))
            sheet_ready = time.time()

            backend = self.backend()
            if self.cfg.get("print.check_status", True):
                ok, text = backend.status(slot.name)
                if not ok:
                    raise PrinterError(text)
            copies = max(1, min(20, int(self.cfg.get("print.sheet_copies", 1) or 1)))
            for n in range(copies):
                title = f"Dear Moments sheet {job_id}" + (f" ({n + 1}/{copies})" if copies > 1 else "")
                backend.print_image(path, slot.name, title, self.cfg.get("print.scale", "fill"),
                                    paper=self.paper_for(product), options=self.printer_options(slot.name),
                                    image=sheet)
        except Exception as e:  # noqa: BLE001
            self._failed(job_id, slot, e)
            self._save_pdf(job_id)
            return
        now = time.time()
        log.info("sheet %s sent to %s in %.2f s (sheet made in %.2f s)", job_id, slot.name or "default printer",
                 now - started, sheet_ready - started)
        if self.backend().name != "folder":
            self.bus.publish("alert", level="info",
                             message=f"Sheet {job_id} sent to {slot.name or 'the printer'} in {now - started:.1f} s")
        self.db.update_job(job_id, status="done", finished=now, error=None)
        for pid in set(job["photo_ids"]):
            p = self.db.photo(pid)
            if not p:
                continue
            self.db.update_photo(pid, status="printed", printed_at=p.get("printed_at") or now,
                                 prints=(p.get("prints") or 0) + job["photo_ids"].count(pid))
            self.bus.publish("photo", photo=self.db.photo(pid))
        self.bus.publish("job", job=self.db.job(job_id))
        self._save_pdf(job_id)  # after the printer has the sheet, so printing never waits for it

    def _save_pdf(self, job_id: int) -> Path | None:
        """The sheet as a PDF next to its JPEG (same pixels, real paper size)."""
        from . import pdfsheet

        job = self.db.job(job_id) or {}
        jpg = Path(job.get("sheet_path") or "")
        if not job.get("sheet_path") or not jpg.exists():
            return None
        try:
            return pdfsheet.write_pdf_for(jpg, title=f"{self.cfg.get('event.name', '')} sheet {job_id}".strip())
        except Exception:  # noqa: BLE001
            log.exception("PDF of sheet %s failed", job_id)
            return None

    def sheet_pdf(self, job_id: int) -> Path | None:
        job = self.db.job(job_id) or {}
        jpg = Path(job.get("sheet_path") or "")
        if not job.get("sheet_path") or not jpg.exists():
            return None
        pdf = jpg.with_suffix(".pdf")
        if pdf.exists() and pdf.stat().st_mtime >= jpg.stat().st_mtime:
            return pdf
        return self._save_pdf(job_id)

    def _failed(self, job_id: int, slot: PrinterSlot, err: Exception) -> None:
        name = slot.name or "Default printer"
        log.error("sheet %s failed on %s: %s", job_id, name, err)
        # the sheet goes back to the front of the queue; only this printer pauses
        self.db.update_job(job_id, status="pending", printer=None, error=f"{name}: {err}")
        with self.cond:
            slot.paused, slot.reason = True, str(err)
            self.jobs.appendleft(job_id)
            others = [s for s in self.printers.values() if s is not slot and not s.paused]
            self.cond.notify_all()
        where = "It will print on another printer." if others else "Fix the printer, then press Resume on it."
        self.bus.publish("alert", level="error", message=f"{name}: {err}. Sheet {job_id} is waiting. {where}")
        self.bus.publish("job", job=self.db.job(job_id))
        self.publish_state()
