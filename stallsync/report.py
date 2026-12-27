"""Sales report for one event: pieces printed, money, per product and per device."""
from __future__ import annotations

import csv
import datetime as dt
import io
import sqlite3
from pathlib import Path


def _price(cfg, product_id: str) -> float:
    p = (cfg.get("products") or {}).get(product_id) or {}
    try:
        return float(p.get("price") or 0)
    except (TypeError, ValueError):
        return 0.0


MIX = "_mix"  # the shared mixed sheet (see printqueue.py)


def build_report(db, cfg) -> dict:
    products = cfg.get("products") or {}
    photos = {p["id"]: p for p in db.q("SELECT id, source, product, status, prints FROM photos")}
    done = [j for j in db.jobs(limit=1_000_000, status="done") if not j.get("reprint_of")]  # reprints are not sold again
    per_product: dict[str, dict] = {}
    per_source: dict[str, dict] = {}
    per_printer: dict[str, int] = {}
    hourly: dict[int, int] = {}
    for j in done:
        if j.get("finished"):
            hour = int(j["finished"] // 3600 * 3600)
            hourly[hour] = hourly.get(hour, 0) + len(j["photo_ids"])
        # a mixed sheet holds several sizes: each piece counts for its own size and price
        mixed = j["product"] == MIX
        seen = set()
        for photo_id in j["photo_ids"]:
            pid = ((photos.get(photo_id) or {}).get("product") or j["product"]) if mixed else j["product"]
            row = per_product.setdefault(pid, {"product": pid, "label": products.get(pid, {}).get("label", pid),
                                               "price": _price(cfg, pid), "pieces": 0, "sheets": 0, "amount": 0.0})
            if pid not in seen:
                row["sheets"] += 1
                seen.add(pid)
            row["pieces"] += 1
            row["amount"] += row["price"]
        per_printer[j.get("printer") or "Default printer"] = per_printer.get(j.get("printer") or "Default printer", 0) + 1
        for photo_id in j["photo_ids"]:
            src = (photos.get(photo_id) or {}).get("source") or "unknown"
            s = per_source.setdefault(src, {"source": src, "photos": 0, "pieces": 0})
            s["pieces"] += 1
    for p in photos.values():
        s = per_source.setdefault(p["source"] or "unknown", {"source": p["source"] or "unknown", "photos": 0, "pieces": 0})
        s["photos"] += 1
    rows = sorted(per_product.values(), key=lambda r: -r["pieces"])
    return {
        "currency": cfg.get("report.currency", ""),
        "event": cfg.get("event.name"),
        "photos_received": len(photos),
        "photos_printed": sum(1 for p in photos.values() if p["prints"]),
        "rejected": sum(1 for p in photos.values() if p["status"] == "rejected"),
        "sheets": len(done),
        "pieces": sum(r["pieces"] for r in rows),
        "amount": round(sum(r["amount"] for r in rows), 2),
        "products": rows,
        "sources": sorted(per_source.values(), key=lambda r: -r["pieces"]),
        "printers": [{"printer": k, "sheets": v} for k, v in sorted(per_printer.items(), key=lambda kv: -kv[1])],
        "hourly": [{"t": h, "pieces": n} for h, n in sorted(hourly.items())],
    }


def report_csv(db, cfg) -> str:
    """One row per photo; opens in Excel (UTF-8 with BOM)."""
    products = cfg.get("products") or {}
    done = [j for j in db.jobs(limit=1_000_000, status="done") if not j.get("reprint_of")]  # reprints are not sold again
    pieces: dict[int, int] = {}
    for j in done:
        for pid in j["photo_ids"]:
            pieces[pid] = pieces.get(pid, 0) + 1
    out = io.StringIO()
    w = csv.writer(out)
    cur = cfg.get("report.currency", "")
    w.writerow(["Photo", "Time", "Source", "Product", "Status", "Pieces printed", f"Price ({cur})", f"Amount ({cur})"])
    total_pieces = 0
    total = 0.0
    for p in reversed(db.photos(limit=1_000_000)):
        n = pieces.get(p["id"], 0)
        price = _price(cfg, p["product"])
        total_pieces += n
        total += n * price
        when = dt.datetime.fromtimestamp(p["created"]).strftime("%Y-%m-%d %H:%M:%S") if p["created"] else ""
        w.writerow([p["id"], when, p["source"], products.get(p["product"], {}).get("label", p["product"]),
                    p["status"], n, f"{price:g}", f"{n * price:g}"])
    w.writerow([])
    w.writerow(["TOTAL", "", "", "", "", total_pieces, "", f"{total:g}"])
    return "\ufeff" + out.getvalue()


def list_events(root: Path, current: Path) -> list[dict]:
    """Every event folder (one with a stallsync.db) under the events folder."""
    events = []
    if not root.is_dir():
        return events
    current = current.resolve()
    for d in root.iterdir():
        dbf = d / "stallsync.db"
        if not dbf.is_file():
            continue
        info = {"folder": d.name, "name": d.name, "date_text": "", "started": None, "photos": 0, "sheets": 0,
                "current": d.resolve() == current}
        try:
            con = sqlite3.connect(f"file:{dbf.as_posix()}?mode=ro", uri=True, timeout=2)
            try:
                meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
                info["name"] = meta.get("event_name") or d.name
                info["date_text"] = meta.get("event_date") or ""
                info["started"] = float(meta["event_start"]) if meta.get("event_start") else None
                info["photos"] = con.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
                info["sheets"] = con.execute("SELECT COUNT(*) FROM jobs WHERE status='done'").fetchone()[0]
            finally:
                con.close()
        except sqlite3.Error:
            pass
        events.append(info)
    events.sort(key=lambda e: e["started"] or 0, reverse=True)
    return events


def set_event_meta(dbf: Path, values: dict) -> None:
    """Write name / date of an event that is not open now (straight into its database)."""
    con = sqlite3.connect(str(dbf), timeout=5)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        for k, v in values.items():
            con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (k, v))
        con.commit()
    finally:
        con.close()
