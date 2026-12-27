"""SQLite storage for one event (lives inside the event folder)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha1 TEXT UNIQUE,
    source TEXT,
    orig_name TEXT,
    orig_path TEXT,
    processed_path TEXT,
    thumb_path TEXT,
    status TEXT,            -- received, processing, ready, queued, printed, rejected, error
    error TEXT,
    product TEXT,
    crop TEXT,              -- JSON [x, y, w, h] 0..1 of the rotated original, null = auto
    adjust TEXT,            -- JSON colour look for this photo, null = the event's default look
    design TEXT,            -- design id, '' or null = the product's design, 'none' = no design
    texts TEXT,             -- JSON {text id: words} for this photo's design
    name TEXT,              -- customer name (fills {name})
    wanted INTEGER,         -- pieces the customer asked for
    prints INTEGER DEFAULT 0,
    created REAL,
    processed_at REAL,
    printed_at REAL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product TEXT,
    photo_ids TEXT,         -- JSON list, one entry per slot on the sheet
    sheet_path TEXT,
    status TEXT,            -- pending, printing, done, error, cancelled
    error TEXT,
    printer TEXT,
    created REAL,
    finished REAL
);
CREATE TABLE IF NOT EXISTS devices (
    source TEXT PRIMARY KEY,
    last_seen REAL,
    count INTEGER DEFAULT 0
);
"""


class DB:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.executescript(SCHEMA)
            # upgrade databases made by Phase 1
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(jobs)")}
            if "printer" not in cols:
                self.conn.execute("ALTER TABLE jobs ADD COLUMN printer TEXT")
            if "deleted" not in cols:  # v3.7: printed sheets can be taken off the list (sales keep them)
                self.conn.execute("ALTER TABLE jobs ADD COLUMN deleted INTEGER DEFAULT 0")
            for col, kind in (("boxes", "TEXT"), ("reprint_of", "INTEGER")):
                if col not in cols:  # v3.8: pieces placed by hand on the sheet; reprints
                    self.conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {kind}")
            pcols = {r[1] for r in self.conn.execute("PRAGMA table_info(photos)")}
            if "adjust" not in pcols:  # v3.1: colour look per photo
                self.conn.execute("ALTER TABLE photos ADD COLUMN adjust TEXT")
            for col, kind in (("design", "TEXT"), ("texts", "TEXT"), ("name", "TEXT"), ("wanted", "INTEGER"),
                              ("rotate", "REAL")):  # v3.8: photo turned in the crop window
                if col not in pcols:  # v3.3: designs and customer orders
                    self.conn.execute(f"ALTER TABLE photos ADD COLUMN {col} {kind}")
        if self.meta("event_start") is None:
            self.set_meta("event_start", str(time.time()))

    def close(self) -> None:
        with self.lock:
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            self.conn.close()

    # ---- generic -----------------------------------------------------
    def q(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql: str, args=()) -> dict | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args=()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            return cur.lastrowid

    def meta(self, key: str):
        r = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return r["value"] if r else None

    def set_meta(self, key: str, value: str) -> None:
        self.x("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, value))

    # ---- photos ------------------------------------------------------
    def add_photo(self, sha1: str, source: str, orig_name: str, product: str) -> int | None:
        """Insert a new photo. Returns None if this exact file was already received."""
        with self.lock:
            try:
                return self.x(
                    "INSERT INTO photos(sha1, source, orig_name, status, product, created) "
                    "VALUES(?, ?, ?, 'received', ?, ?)",
                    (sha1, source, orig_name, product, time.time()),
                )
            except sqlite3.IntegrityError:
                return None

    @staticmethod
    def _decode(r: dict | None) -> dict | None:
        if r:
            for k in ("crop", "adjust", "texts"):
                if r.get(k):
                    try:
                        r[k] = json.loads(r[k])
                    except (TypeError, ValueError):
                        r[k] = None
        return r

    def photo(self, pid: int) -> dict | None:
        return self._decode(self.one("SELECT * FROM photos WHERE id=?", (pid,)))

    def update_photo(self, pid: int, **fields) -> None:
        for k in ("crop", "adjust", "texts"):
            if k in fields and fields[k] is not None and not isinstance(fields[k], str):
                fields[k] = json.dumps(fields[k])
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE photos SET {cols} WHERE id=?", (*fields.values(), pid))

    def photos(self, limit: int = 300, status: str | None = None) -> list[dict]:
        if status:
            rows = self.q("SELECT * FROM photos WHERE status=? ORDER BY id DESC LIMIT ?", (status, limit))
        else:
            rows = self.q("SELECT * FROM photos ORDER BY id DESC LIMIT ?", (limit,))
        return [self._decode(r) for r in rows]

    # ---- devices -----------------------------------------------------
    def device_seen(self, source: str) -> None:
        self.x(
            "INSERT INTO devices(source, last_seen, count) VALUES(?, ?, 1) "
            "ON CONFLICT(source) DO UPDATE SET last_seen=excluded.last_seen, count=count+1",
            (source, time.time()),
        )

    def devices(self) -> list[dict]:
        return self.q("SELECT * FROM devices ORDER BY last_seen DESC")

    # ---- jobs --------------------------------------------------------
    def add_job(self, product: str, photo_ids: list[int], boxes: list | None = None,
                reprint_of: int | None = None) -> int:
        """boxes: where each piece goes on the sheet ([x, y, w, h] inches, same order as photo_ids),
        or None for the size's normal arrangement."""
        return self.x(
            "INSERT INTO jobs(product, photo_ids, status, created, boxes, reprint_of) VALUES(?, ?, 'pending', ?, ?, ?)",
            (product, json.dumps(photo_ids), time.time(), json.dumps(boxes) if boxes else None, reprint_of),
        )

    @staticmethod
    def _job_row(r: dict) -> dict:
        r["photo_ids"] = json.loads(r["photo_ids"])
        try:
            r["boxes"] = json.loads(r["boxes"]) if r.get("boxes") else None
        except ValueError:
            r["boxes"] = None
        return r

    def job(self, jid: int) -> dict | None:
        r = self.one("SELECT * FROM jobs WHERE id=?", (jid,))
        return self._job_row(r) if r else None

    def update_job(self, jid: int, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), jid))

    def jobs(self, limit: int = 30, status: str | None = None, shown_only: bool = False) -> list[dict]:
        """Sheets, newest first. shown_only leaves out sheets deleted from the list
        (they still count in the sales report)."""
        hide = " AND COALESCE(deleted, 0)=0" if shown_only else ""
        if status:
            rows = self.q(f"SELECT * FROM jobs WHERE status=?{hide} ORDER BY id DESC LIMIT ?", (status, limit))
        else:
            rows = self.q(f"SELECT * FROM jobs WHERE 1=1{hide} ORDER BY id DESC LIMIT ?", (limit,))
        return [self._job_row(r) for r in rows]

    def stats(self) -> dict:
        s = self.one(
            "SELECT COUNT(*) AS received,"
            " SUM(status='printed') AS printed_photos,"
            " SUM(status='rejected') AS rejected,"
            " SUM(status IN ('ready')) AS waiting,"
            " AVG(CASE WHEN processed_at IS NOT NULL THEN processed_at-created END) AS avg_process_sec,"
            " AVG(CASE WHEN printed_at IS NOT NULL THEN printed_at-created END) AS avg_to_print_sec"
            " FROM photos"
        ) or {}
        j = self.one("SELECT COUNT(*) AS sheets FROM jobs WHERE status='done'") or {}
        s.update(j)
        return {k: (v or 0) for k, v in s.items()}
