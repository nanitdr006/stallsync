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
from .layout import align_placed, compute_layout, mixed_sheet_in, pack_mixed, place_cells
from .printing import PrinterError, make_backend

log = logging.getLogger("stallsync.queue")

MIX = "_mix"  # the shared mixed sheet: pieces of every size marked "mix" print together
MIXED_LABEL = "Mixed sheet"


def _overlaps(boxes: list, W: float, H: float) -> bool:
    """True when two pieces overlap or a piece goes off the paper."""
    eps = 0.005
    for i, (x, y, w, h) in enumerate(boxes):
        if x < -eps or y < -eps or x + w > W + eps or y + h > H + eps:
            return True
        for x2, y2, w2, h2 in boxes[i + 1:]:
            if x < x2 + w2 - eps and x2 < x + w - eps and y < y2 + h2 - eps and y2 < y + h - eps:
                return True
    return False


class PrinterTimeout(PrinterError):
    """The driver did not take the sheet in time."""


def _missing(text: str) -> bool:
    """True when the printer cannot be found at all (not just asleep or busy)."""
    t = (text or "").lower()
    return "no printer" in t or "cannot open" in t or "not found" in t or "invalid printer" in t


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
        self.auto_paused = False  # paused by a failure (not the operator): resumes by itself
        self.skip_until = 0.0  # briefly let other printers take sheets while this one is not ready
        self.paused_at = 0.0
        self.seen_bad = False  # Windows said "not ready" since the failure (so "ready" means fixed)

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
        self.pending: dict[str, list[int]] = {}  # product id (or MIX) -> photo id per piece waiting
        self.sizes: dict[int, tuple[float, float]] = {}  # photo id -> piece size (inches), for mixed sheets
        self.first_added: dict[str, float] = {}
        # pieces moved by hand on a waiting sheet: queue -> sheet number -> slot -> [x, y, w, h] inches
        self.custom: dict[str, dict[int, dict[int, list[float]]]] = {}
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
        from .layout import paper_code

        if product.get("id") == MIX:
            spec = self.mixed_spec()
            w, h = mixed_sheet_in(spec)
            return {"preset": spec.get("preset"), "code": paper_code(spec), "w_in": min(w, h), "h_in": max(w, h)}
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
        if self.running:
            threading.Thread(target=self.warm_up, daemon=True, name="printer-warm-up").start()

    def warm_up(self) -> None:
        """Ask each printer's driver for its settings once now, so the first sheet goes out fast."""
        backend = self.backend()
        if not hasattr(backend, "warm_up"):
            return
        papers = []
        for pid in (self.cfg.get("products") or {}):
            try:
                paper = self.paper_for(self.cfg.product(pid))
            except Exception:  # noqa: BLE001
                continue
            if paper not in papers:
                papers.append(paper)
        for name in list(self.printers):
            for paper in papers[:6]:
                backend.warm_up(name, paper, self.printer_options(name))

    # ---- sheets: which pieces go where ------------------------------------
    def key_for(self, product: dict) -> str:
        """The queue a size's pieces wait in: its own sheets, or the shared mixed sheet."""
        return MIX if product.get("mix") else product["id"]

    def mixed_spec(self) -> dict:
        return dict(self.cfg.get("mixed_sheet") or {})

    def _piece_size(self, photo_id: int) -> tuple[float, float]:
        size = self.sizes.get(photo_id)
        if size is None:
            p = self.db.photo(photo_id) or {}
            try:
                size = tuple(float(v) for v in self.cfg.product(p.get("product")).get("size_in"))
            except (KeyError, TypeError):
                size = (2.0, 2.0)
            self.sizes[photo_id] = size
        return size

    def plan(self, key: str, bucket: list[int] | None = None) -> list[dict]:
        """The waiting sheets of one queue, in order: for each sheet the bucket positions on it
        ("idx"), the piece boxes in inches ("boxes"), and whether it is full. Pieces moved by hand
        keep their place ("custom"); "overlap" says two pieces touch or one is off the paper."""
        live = bucket is None
        out = self._plan(key, bucket)
        if not live:
            return out
        sheet_w, sheet_h = self.sheet_in(key)
        for n, sh in enumerate(out):
            moved = self.custom.get(key, {}).get(n) or {}
            sh["custom"] = False
            for i, box in moved.items():
                if i < len(sh["boxes"]) and abs(box[2] - sh["boxes"][i][2]) < 1e-3 and abs(box[3] - sh["boxes"][i][3]) < 1e-3:
                    sh["boxes"][i] = [box[0], box[1], sh["boxes"][i][2], sh["boxes"][i][3]]
                    sh["custom"] = True
            sh["overlap"] = _overlaps(sh["boxes"], sheet_w, sheet_h) if sh["custom"] else False
        return out

    def sheet_in(self, key: str) -> tuple[float, float]:
        """Paper size (inches, as the sheet is laid out) of this queue's sheets."""
        if key == MIX:
            return tuple(mixed_sheet_in(self.mixed_spec()))
        try:
            return tuple(float(v) for v in compute_layout(self.cfg.product(key))["sheet_in"])
        except KeyError:
            return (8.27, 11.69)

    # ---- moving pieces by hand --------------------------------------------
    def move_piece(self, key: str, sheet: int, slot: int, x: float, y: float) -> bool:
        """Put one piece of a waiting sheet at (x, y) inches from the top-left of the paper."""
        with self.cond:
            plan = self.plan(key)
            if not (0 <= sheet < len(plan) and 0 <= slot < len(plan[sheet]["boxes"])):
                return False
            W, H = self.sheet_in(key)
            _, _, w, h = plan[sheet]["boxes"][slot]
            x = max(0.0, min(W - w, float(x)))
            y = max(0.0, min(H - h, float(y)))
            self.custom.setdefault(key, {}).setdefault(sheet, {})[slot] = [round(x, 4), round(y, 4), w, h]
        self.publish_state()
        return True

    def nudge_pieces(self, key: str, sheet: int, dx: float, dy: float, slot: int | None = None) -> bool:
        """Move one piece, or every piece of the sheet together, by (dx, dy) inches; they stay on the paper."""
        with self.cond:
            plan = self.plan(key)
            if not 0 <= sheet < len(plan):
                return False
            boxes = plan[sheet]["boxes"]
            which = [slot] if slot is not None else list(range(len(boxes)))
            which = [i for i in which if 0 <= i < len(boxes)]
            if not which:
                return False
            W, H = self.sheet_in(key)
            x0 = min(boxes[i][0] for i in which); y0 = min(boxes[i][1] for i in which)
            x1 = max(boxes[i][0] + boxes[i][2] for i in which); y1 = max(boxes[i][1] + boxes[i][3] for i in which)
            dx = max(-x0, min(W - x1, float(dx)))
            dy = max(-y0, min(H - y1, float(dy)))
            mine = self.custom.setdefault(key, {}).setdefault(sheet, {})
            for i in which:
                x, y, w, h = boxes[i]
                mine[i] = [round(x + dx, 4), round(y + dy, 4), w, h]
        self.publish_state()
        return True

    def reset_places(self, key: str, sheet: int | None = None) -> None:
        """Back to the size's own arrangement (one sheet, or every sheet of this queue)."""
        with self.cond:
            if sheet is None:
                self.custom.pop(key, None)
            else:
                (self.custom.get(key) or {}).pop(sheet, None)
        self.publish_state()

    def _sheet_done(self, key: str, sheet: int) -> None:
        """A waiting sheet went to print: the hand-placed sheets after it move up one."""
        mine = self.custom.get(key)
        if not mine:
            return
        self.custom[key] = {(n - 1 if n > sheet else n): v for n, v in mine.items() if n != sheet}

    def _job_for(self, key: str, plan: list[dict], n: int, ids: list[int]) -> None:
        sh = plan[n]
        boxes = [list(b) for b in sh["boxes"]] if sh.get("custom") else None
        self._make_job(key, ids, boxes)

    def _plan(self, key: str, bucket: list[int] | None = None) -> list[dict]:
        bucket = list(self.pending.get(key) or []) if bucket is None else bucket
        if key == MIX:
            spec = self.mixed_spec()
            sizes = [self._piece_size(pid) for pid in bucket]
            packed = pack_mixed(spec, sizes)
            out = []
            for n, placed in enumerate(packed):
                placed = align_placed(spec, placed, spec.get("align", "top"))
                out.append({"idx": [p["i"] for p in placed], "boxes": [p["box"] for p in placed], "full": n < len(packed) - 1})
            if out:  # the last sheet is full when even the smallest mixed size no longer fits
                smallest = min((tuple(p["size_in"]) for p in (self.cfg.get("products") or {}).values() if p.get("mix")),
                               key=lambda v: v[0] * v[1], default=None)
                if smallest:
                    test = pack_mixed(spec, sizes + [smallest])
                    out[-1]["full"] = len(test) > len(packed)
            return out
        try:
            product = self.cfg.product(key)
        except KeyError:
            return []
        lay = compute_layout(product)
        slots = max(1, lay["count"])
        w, h = lay["piece_in"]
        align = product["sheet"].get("align", "top")
        out = []
        for start in range(0, len(bucket), slots):
            idx = list(range(start, min(len(bucket), start + slots)))
            cells = place_cells(lay, len(idx), align)
            out.append({"idx": idx, "boxes": [[x, y, w, h] for x, y in cells], "full": len(idx) >= slots})
        return out

    def _take(self, key: str, idx: list[int]) -> list[int]:
        """Remove these bucket positions and return their photo ids (in sheet order)."""
        bucket = self.pending.get(key) or []
        ids = [bucket[i] for i in idx if 0 <= i < len(bucket)]
        for i in sorted(set(idx), reverse=True):
            if 0 <= i < len(bucket):
                del bucket[i]
        if not bucket:
            self.first_added.pop(key, None)
        return ids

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
        key = self.key_for(product)
        with self.cond:
            self.sizes[photo_id] = tuple(float(v) for v in product["size_in"])
            bucket = self.pending.setdefault(key, [])
            bucket.extend([photo_id] * copies)
            self.db.update_photo(photo_id, status="queued", product=pid)
            # full sheets print by themselves only when that is switched on; otherwise they
            # wait for "Print" and further photos start the next sheet
            if self.cfg.get("print.auto_print_full", False):
                self._print_full_locked(key)
            if bucket:
                self.first_added.setdefault(key, time.time())
            else:
                self.first_added.pop(key, None)
            self.cond.notify_all()
        self.bus.publish("photo", photo=self.db.photo(photo_id))
        self.publish_state()

    def rebucket(self) -> int:
        """After a size is switched to or from the mixed sheet: move its waiting pieces to the
        right queue (they keep their order). Returns how many pieces moved."""
        moved = 0
        with self.cond:
            for key in list(self.pending):
                keep = []
                for photo_id in self.pending[key]:
                    p = self.db.photo(photo_id) or {}
                    try:
                        product = self.cfg.product(p.get("product"))
                    except KeyError:
                        keep.append(photo_id)
                        continue
                    want = self.key_for(product)
                    self.sizes[photo_id] = tuple(float(v) for v in product["size_in"])
                    if want == key:
                        keep.append(photo_id)
                    else:
                        self.pending.setdefault(want, []).append(photo_id)
                        self.first_added.setdefault(want, time.time())
                        moved += 1
                self.pending[key] = keep
                if not keep:
                    self.first_added.pop(key, None)
            self.cond.notify_all()
        self.publish_state()
        return moved

    def _slots(self, product_id: str) -> int:
        try:
            return max(1, imaging.sheet_slots(self.cfg.product(product_id)))
        except KeyError:
            return 1

    def _print_full_locked(self, key: str) -> int:
        n = 0
        while True:
            plan = self.plan(key)
            full = [i for i, sh in enumerate(plan) if sh["full"]]
            if not full:
                return n
            self._job_for(key, plan, full[0], self._take(key, plan[full[0]]["idx"]))
            self._sheet_done(key, full[0])
            n += 1

    def flush(self, product_id: str | None = None, sheet: int | None = None) -> int:
        """Print now: every waiting sheet, the sheets of one queue, or one sheet of it.
        Returns the number of sheets sent."""
        n = 0
        with self.cond:
            for key in list(self.pending):
                if product_id is not None and key != product_id:
                    continue
                plan = self.plan(key)
                if sheet is None:
                    for i, sh in enumerate(plan):  # each sheet's pieces, in the order they are shown
                        bucket = self.pending.get(key) or []
                        self._job_for(key, plan, i, [bucket[j] for j in sh["idx"]])
                        n += 1
                    self.pending[key] = []
                    self.first_added.pop(key, None)
                    self.custom.pop(key, None)
                elif 0 <= sheet < len(plan):
                    self._job_for(key, plan, sheet, self._take(key, plan[sheet]["idx"]))
                    self._sheet_done(key, sheet)
                    n += 1
                if not self.pending.get(key):
                    self.first_added.pop(key, None)
            self.cond.notify_all()
        self.publish_state()
        return n

    def print_full_sheets(self) -> int:
        """Send every full sheet (when "print full sheets by themselves" is switched on)."""
        n = 0
        with self.cond:
            for key in list(self.pending):
                n += self._print_full_locked(key)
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
        """Take one piece (bucket position `index`) off the sheets being filled. Returns the photo id."""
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
        """Empty one waiting sheet (or all of this queue); its photos go back to Waiting."""
        if sheet is None:
            n = 0
            while self.remove_slot(product_id, 0) is not None:
                n += 1
            return n
        with self.cond:
            plan = self.plan(product_id)
            idx = sorted(plan[sheet]["idx"], reverse=True) if 0 <= sheet < len(plan) else []
            (self.custom.get(product_id) or {}).pop(sheet, None)
        n = 0
        for i in idx:  # from the back, so the other positions stay right
            if self.remove_slot(product_id, i) is not None:
                n += 1
        return n

    def _in_jobs(self, photo_id: int) -> bool:
        return any(photo_id in (self.db.job(j) or {}).get("photo_ids", []) for j in list(self.jobs))

    # ---- drawing sheets ------------------------------------------------
    def sheet_dpi(self, key: str, ids: list[int] | None = None) -> int:
        if key != MIX:
            return int(self.cfg.product(key)["dpi"])
        dpis = []
        for pid in set(ids or []):
            p = self.db.photo(pid) or {}
            try:
                dpis.append(int(self.cfg.product(p.get("product"))["dpi"]))
            except (KeyError, TypeError):
                pass
        return max(dpis or [300])

    def draw(self, key: str, ids: list[int], label: str = "", small_px: int | None = None,
             boxes: list[list[float]] | None = None):
        """One sheet with these photos (full quality, or small for a preview)."""
        def piece(pid):
            p = self.db.photo(pid)
            path = p and ((p.get("thumb_path") if small_px else None) or p.get("processed_path"))
            return Path(path) if path and Path(path).exists() else None

        if key == MIX:
            spec = self.mixed_spec()
            if boxes is None:
                sheets = self.plan(MIX, list(ids))
                if len(sheets) > 1:
                    log.warning("mixed sheet: %s pieces do not fit on one sheet any more", len(ids) - len(sheets[0]["idx"]))
                order = sheets[0]["idx"] if sheets else []
                boxes = sheets[0]["boxes"] if sheets else []
                ids = [ids[i] for i in order]
            dpi = self.sheet_dpi(MIX, ids)
            if small_px:
                W, H = mixed_sheet_in(spec)
                dpi = max(30, min(dpi, int(small_px / max(W, H))))
            borders = []
            for pid, box in zip(ids, boxes):
                p = self.db.photo(pid) or {}
                try:
                    prod = self.cfg.product(p.get("product"))
                except KeyError:
                    borders.append((None, False))
                    continue
                pw, ph = (float(v) for v in prod["size_in"])
                borders.append((prod.get("cut_border"), abs(pw - ph) > 1e-6 and (box[2] > box[3]) != (pw > ph)))
            return imaging.compose_mixed([(piece(pid), box) for pid, box in zip(ids, boxes)], spec, dpi, label=label,
                                         borders=borders)
        product = self.cfg.product(key)
        if small_px:
            lay_w, lay_h = (float(v) for v in compute_layout(product)["sheet_in"])
            product["dpi"] = max(30, min(int(product["dpi"]), int(small_px / max(lay_w, lay_h))))
        if boxes:  # pieces placed by hand
            return imaging.compose_sheet([piece(pid) for pid in ids], product, label=label, boxes_in=boxes)
        return imaging.compose_sheet([piece(pid) for pid in ids], product, label=label, gap_logo=self.gap_logo(key))

    def _pending_ids(self, key: str, sheet: int) -> tuple[list[int], list[list[float]]]:
        with self.cond:
            plan = self.plan(key)
            if not 0 <= sheet < len(plan):
                return [], []
            bucket = self.pending.get(key) or []
            boxes = plan[sheet]["boxes"] if key == MIX or plan[sheet].get("custom") else []
            return [bucket[i] for i in plan[sheet]["idx"]], boxes

    def sheet_label(self, key: str) -> str:
        return MIXED_LABEL if key == MIX else self.cfg.product(key).get("label", "")

    def pending_sheet_pdf(self, product_id: str, sheet: int = 0) -> bytes:
        """A waiting sheet at full print quality, as a PDF (not printed, nothing changes)."""
        from . import pdfsheet

        ids, boxes = self._pending_ids(product_id, sheet)
        if not ids:
            raise KeyError("empty sheet")
        img = self.draw(product_id, ids, label=self.cfg.get("event.name", ""), boxes=boxes)
        if self.cfg.get("print.mirror"):
            img = imaging.ImageOps.mirror(img)
        return pdfsheet.image_to_pdf(img, self.sheet_dpi(product_id, ids), f"{self.sheet_label(product_id)} sheet {sheet + 1}")

    def preview_sheet(self, product_id: str, sheet: int = 0, max_px: int = 1000) -> bytes:
        """JPEG of one waiting sheet, exactly as it will print (small)."""
        import io

        ids, boxes = self._pending_ids(product_id, sheet)
        img = self.draw(product_id, ids, small_px=max_px, boxes=boxes or None)
        if self.cfg.get("print.mirror"):
            img = imaging.ImageOps.mirror(img)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        return buf.getvalue()

    def gap_logo(self, product_id: str) -> dict | None:
        """Logo between the pieces of this size's sheets, if switched on."""
        from . import designs

        g = self.cfg.get("print.gap_logo") or {}
        if not g.get("enabled") or product_id == MIX:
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
                slot.paused, slot.reason, slot.auto_paused, slot.skip_until = False, "", False, 0.0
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

    def reprint(self, job_id: int) -> int | None:
        """Print a sheet from Recent sheets again, exactly as it was. Returns the new sheet's number.
        A reprint is not counted again in sales."""
        job = self.db.job(job_id)
        if not job or not job["photo_ids"]:
            return None
        missing = [pid for pid in set(job["photo_ids"]) if not (self.db.photo(pid) or {}).get("processed_path")]
        if missing:
            raise ValueError(f"photo #{missing[0]} of this sheet is gone, so it cannot be printed again")
        with self.cond:
            jid = self._make_job(job["product"], list(job["photo_ids"]), job.get("boxes"),
                                 reprint_of=job.get("reprint_of") or job_id)
            self.cond.notify_all()
        self.publish_state()
        return jid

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

    def delete_job(self, job_id: int, publish: bool = True) -> bool:
        """Take a printed / cancelled / failed sheet off the Recent sheets list and delete its
        picture and PDF. The pieces stay in the sales report. Returns False if it cannot be deleted."""
        job = self.db.job(job_id)
        if not job or job.get("deleted"):
            return False
        if job["status"] == "error":
            self.cancel(job_id)
            job = self.db.job(job_id) or job
        if job["status"] not in ("done", "cancelled"):
            return False
        jpg = Path(job.get("sheet_path") or "")
        for path in ((jpg, jpg.with_suffix(".pdf")) if job.get("sheet_path") else ()):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError as e:  # open in another program: leave it, the sheet is still taken off the list
                log.warning("could not delete %s: %s", path, e)
        self.db.update_job(job_id, deleted=1, sheet_path=None)
        if publish:
            self.bus.publish("job_deleted", id=job_id)
        return True

    # ---- state for the dashboard ----------------------------------------
    def state(self) -> dict:
        wait = float(self.cfg.get("print.batch_wait_sec", 15))
        timer = bool(self.cfg.get("print.batch_timer", True))
        products = self.cfg.get("products") or {}
        with self.cond:
            buckets = []
            for key, bucket in self.pending.items():
                if not bucket or (key not in products and key != MIX):
                    continue
                started = self.first_added.get(key)
                plan = self.plan(key)
                slots = max(1, imaging.sheet_slots(products[key])) if key != MIX else None
                buckets.append({
                    "sheets": len(plan),  # waiting sheets of this size
                    "full_sheets": sum(1 for sh in plan if sh["full"]),
                    "product": key,
                    "label": MIXED_LABEL if key == MIX else products[key].get("label", key),
                    "size_in": None if key == MIX else products[key].get("size_in"),
                    "pending": len(bucket),
                    "photo_ids": list(bucket),
                    "slots": slots,
                    "plan": [{"idx": sh["idx"], "ids": [bucket[i] for i in sh["idx"]],
                              "boxes": [[round(v, 4) for v in b] for b in sh["boxes"]], "full": sh["full"],
                              "custom": bool(sh.get("custom")), "overlap": bool(sh.get("overlap"))} for sh in plan],
                    "seconds_left": (max(0.0, wait - (time.time() - started)) if started and timer else None),
                })
            printers = [s.public(self._default_name) for s in self.printers.values()]
            active = self.cfg.get("active_product")
            try:
                act_key = self.key_for(self.cfg.product())
            except KeyError:
                act_key = active
            act = next((b for b in buckets if b["product"] == act_key), None)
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
        plan = self.plan(pid)
        for i, sh in enumerate(plan):
            bucket = self.pending.get(pid) or []
            self._job_for(pid, plan, i, [bucket[j] for j in sh["idx"]])
        self.pending[pid] = []
        self.first_added.pop(pid, None)
        self.custom.pop(pid, None)

    def _make_job(self, product_id: str, ids: list[int], boxes: list | None = None,
                  reprint_of: int | None = None) -> int:
        jid = self.db.add_job(product_id, ids, boxes=boxes, reprint_of=reprint_of)
        self.jobs.append(jid)
        self.bus.publish("job", job=self.db.job(jid))
        return jid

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
                key = self.key_for(self.cfg.product(pid))
                self.pending.setdefault(key, []).append(p["id"])
                self.first_added.setdefault(key, time.time())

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
                if slot.paused and slot.auto_paused and not slot.ok:
                    slot.seen_bad = True
                if slot.paused and slot.auto_paused and slot.ok and (slot.seen_bad or time.time() - slot.paused_at > 60):
                    with self.cond:
                        slot.paused, slot.auto_paused, slot.reason = False, False, ""
                        self.cond.notify_all()
                    self.bus.publish("alert", level="info",
                                     message=f"{slot.name or 'The printer'} is ready again: waiting sheets print now")
            snap = [(s.name, s.ok, s.text, s.paused) for s in self.printers.values()]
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
                if self.paused or slot.paused or not self.jobs or time.time() < slot.skip_until:
                    self.cond.wait(timeout=0.25)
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

    def _others_ready(self, slot: PrinterSlot) -> bool:
        return any(s is not slot and not s.paused and s.ok and not s.removed for s in self.printers.values())

    def _others(self, slot: PrinterSlot) -> bool:
        """Another printer that can take this printer's sheets (now, or once it is resumed)."""
        return any(s is not slot and not s.removed and not s.auto_paused for s in self.printers.values())

    def _send(self, backend, path: Path, slot: PrinterSlot, product: dict, sheet, title: str) -> None:
        """Hand one sheet to the printer driver. A driver that hangs (printer switched off in the
        middle, a stuck USB port) must not block every later sheet: give up after a while."""
        timeout = float(self.cfg.get("print.send_timeout_sec", 90) or 90)
        box: dict = {}

        def run():
            try:
                backend.print_image(path, slot.name, title, self.cfg.get("print.scale", "fill"),
                                    paper=self.paper_for(product), options=self.printer_options(slot.name), image=sheet)
            except BaseException as e:  # noqa: BLE001
                box["error"] = e

        t = threading.Thread(target=run, daemon=True, name="print-send")
        t.start()
        t.join(timeout)
        if t.is_alive():
            raise PrinterTimeout(f"the printer did not take the sheet within {timeout:.0f} s. Check it is on and "
                                 "connected, look in the Windows print queue, then press Retry")
        if "error" in box:
            raise box["error"]

    def _run_job(self, job_id: int, slot: PrinterSlot) -> None:
        job = self.db.job(job_id)
        if not job or job["status"] != "pending":
            return
        mixed = job["product"] == MIX
        try:
            product = {"id": MIX, "dpi": self.sheet_dpi(MIX, job["photo_ids"])} if mixed else self.cfg.product(job["product"])
        except KeyError:
            product = self.cfg.product()
        backend = self.backend()
        # Is the printer there? Windows often says "Offline" or "Error" for a printer that is only
        # asleep: with several printers another one takes the sheet; with one printer the sheet
        # still goes to Windows, which prints it as soon as the printer wakes up.
        if self.cfg.get("print.check_status", True) and backend.name != "folder":
            ok, text = self.printer_status(slot.name)
            slot.ok, slot.text = ok, text
            if not ok and self._others_ready(slot):
                with self.cond:
                    self.jobs.appendleft(job_id)
                    slot.skip_until = time.time() + 8
                    self.cond.notify_all()
                log.info("sheet %s: %s is not ready (%s), another printer takes it", job_id, slot.name, text)
                return
            if not ok and _missing(text):
                self._failed(job_id, slot, PrinterError(text))
                return
            if not ok:
                self.bus.publish("alert", level="info", message=f"Windows says: {text}. Sheet {job_id} is sent "
                                 "anyway and prints as soon as the printer is ready.")
        started = time.time()
        self.db.update_job(job_id, status="printing", printer=slot.name)
        self.bus.publish("job", job=self.db.job(job_id))
        path = self.sheets_dir / f"sheet_{job_id:05d}.jpg"
        try:
            ids = sorted(set(job["photo_ids"]))
            again = f" (again: sheet {job['reprint_of']})" if job.get("reprint_of") else ""
            label = (f"{self.cfg.get('event.name', '')}  ·  sheet {job_id}{again}  ·  "
                     + " ".join(f"#{i}" for i in ids[:30]) + (" …" if len(ids) > 30 else ""))
            sheet = self.draw(product["id"], job["photo_ids"], label=label, boxes=job.get("boxes"))
            if self.cfg.get("print.mirror"):  # sublimation / transfer paper
                sheet = imaging.ImageOps.mirror(sheet)
            sheet_ready = time.time()
            copies = max(1, min(20, int(self.cfg.get("print.sheet_copies", 1) or 1)))
            tries = max(1, int(self.cfg.get("print.send_tries", 3) or 3))
            for n in range(copies):
                title = f"Dear Moments sheet {job_id}" + (f" ({n + 1}/{copies})" if copies > 1 else "")
                for attempt in range(tries):  # a busy spooler or a printer waking up often works a moment later
                    try:
                        self._send(backend, path, slot, product, sheet, title)
                        break
                    except PrinterTimeout:
                        raise
                    except Exception as e:  # noqa: BLE001
                        if attempt == tries - 1 or not self.running:
                            raise
                        log.warning("sheet %s try %s on %s failed: %s", job_id, attempt + 1, slot.name or "default", e)
                        time.sleep((1.5, 4, 8)[min(attempt, 2)])
        except Exception as e:  # noqa: BLE001
            self._keep_sheet(job_id, path, locals().get("sheet"), product)
            self._failed(job_id, slot, e)
            return
        now = time.time()
        log.info("sheet %s sent to %s in %.2f s (sheet made in %.2f s)", job_id, slot.name or "default printer",
                 now - started, sheet_ready - started)
        if backend.name != "folder":
            self.bus.publish("alert", level="info",
                             message=f"Sheet {job_id} sent to {slot.name or 'the printer'} in {now - started:.1f} s")
        self._keep_sheet(job_id, path, sheet, product)  # saved after the printer has it, so printing never waits
        self.db.update_job(job_id, status="done", finished=now, error=None)
        if not job.get("reprint_of"):  # a reprint does not sell the pieces again
            for pid in set(job["photo_ids"]):
                p = self.db.photo(pid)
                if not p:
                    continue
                self.db.update_photo(pid, status="printed", printed_at=p.get("printed_at") or now,
                                     prints=(p.get("prints") or 0) + job["photo_ids"].count(pid))
                self.bus.publish("photo", photo=self.db.photo(pid))
        self.bus.publish("job", job=self.db.job(job_id))
        self._save_pdf(job_id)

    def _keep_sheet(self, job_id: int, path: Path, sheet, product: dict) -> None:
        if sheet is None:
            return
        try:
            dpi = int(product["dpi"])
            sheet.save(path, "JPEG", quality=imaging.PRINT_JPEG_QUALITY, dpi=(dpi, dpi), subsampling=0)
            self.db.update_job(job_id, sheet_path=str(path))
        except Exception:  # noqa: BLE001
            log.exception("could not save sheet %s", job_id)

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
        with self.cond:
            others = self._others(slot)
            if others and not isinstance(err, PrinterTimeout):
                # another printer takes the sheet; this one waits until Windows says it is ready
                self.db.update_job(job_id, status="pending", printer=None, error=f"{name}: {err}")
                slot.paused, slot.auto_paused, slot.reason = True, True, str(err)
                slot.paused_at, slot.seen_bad = time.time(), False
                self.jobs.appendleft(job_id)
            else:
                # one printer: the sheet is marked failed (Retry on Recent sheets), the printer is
                # NOT paused, so the next sheets still try and nothing waits for a hidden Resume
                self.db.update_job(job_id, status="error", printer=slot.name, error=f"{name}: {err}")
            self.cond.notify_all()
        if others and not isinstance(err, PrinterTimeout):
            msg = f"{name}: {err}. Sheet {job_id} prints on another printer."
        else:
            msg = f"Sheet {job_id} did not print: {name}: {err}. Press Retry on Print queue → Recent sheets."
        self.bus.publish("alert", level="error", message=msg)
        self.bus.publish("job", job=self.db.job(job_id))
        self.publish_state()
