"""One-click updates from GitHub Releases.

The release build (GitHub Actions) attaches DearMoments-Setup-<version>.exe to each
release. Update = download that installer, start it silently, close the app.
The installer replaces the program files only; the data folder (settings, events,
photos) is never touched.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger("stallsync.update")


class UpdateError(RuntimeError):
    pass


def parse_version(v: str) -> tuple[int, int, int]:
    nums = [int(n) for n in re.findall(r"\d+", v or "")[:3]]
    return tuple(nums + [0] * (3 - len(nums)))  # type: ignore[return-value]


def pick_installer(assets: list[dict]) -> dict | None:
    """The installer asset of a release: DearMoments-Setup-x.exe (StallSync-Setup-x.exe before 3.1)."""
    found = {}
    for a in assets or []:
        n = str(a.get("name", "")).lower()
        if n.endswith(".exe"):
            for prefix in ("dearmoments-setup", "stallsync-setup"):
                if n.startswith(prefix):
                    found.setdefault(prefix, a)
    return found.get("dearmoments-setup") or found.get("stallsync-setup")


def fetch_latest(repo: str, current: str, timeout: float = 8.0) -> dict:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": f"DearMoments/{current}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("No release has been published yet.") from e
        raise UpdateError(f"GitHub answered {e.code}. Try again later.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise UpdateError("No internet connection. Connect the laptop to the internet to check for updates.") from e
    return release_info(data, current)


def release_info(data: dict, current: str) -> dict:
    tag = str(data.get("tag_name") or "")
    asset = pick_installer(data.get("assets") or [])
    latest = tag.lstrip("vV")
    return {
        "current": current,
        "latest": latest,
        "newer": bool(asset) and parse_version(latest) > parse_version(current),
        "notes": data.get("body") or "",
        "published": data.get("published_at"),
        "page": data.get("html_url"),
        "installer": asset and {"name": asset["name"], "url": asset["browser_download_url"],
                                "size": asset.get("size"), "digest": asset.get("digest")},
    }


class Updater:
    def __init__(self, cfg, bus, current: str, on_exit=None):
        self.cfg = cfg
        self.bus = bus
        self.current = current
        self.on_exit = on_exit  # called to close StallSync before the installer runs
        self.state = "idle"  # idle, checking, ready, downloading, installing, error
        self.info: dict | None = None
        self.error = ""
        self.progress = 0.0
        self.checked_at = 0.0
        self.lock = threading.Lock()

    def public(self) -> dict:
        return {"state": self.state, "info": self.info, "error": self.error, "progress": self.progress,
                "current": self.current, "checked_at": self.checked_at,
                "can_install": sys.platform == "win32"}

    def _publish(self) -> None:
        self.bus.publish("update", update=self.public())

    def check(self) -> dict:
        repo = self.cfg.get("update.repo") or ""
        self.state, self.error = "checking", ""
        self._publish()
        try:
            self.info = fetch_latest(repo, self.current)
            self.state = "ready"
        except UpdateError as e:
            self.state, self.error = "error", str(e)
        self.checked_at = time.time()
        self._publish()
        return self.public()

    def check_in_background(self, delay: float = 5.0) -> None:
        def run():
            time.sleep(delay)
            self.check()
        threading.Thread(target=run, daemon=True, name="update-check").start()

    def install(self) -> None:
        if sys.platform != "win32":
            raise UpdateError("Updates are installed on the Windows laptop.")
        with self.lock:
            if self.state in ("downloading", "installing"):
                return
            if not self.info or not self.info.get("newer"):
                raise UpdateError("You already have the newest version.")
            self.state, self.progress, self.error = "downloading", 0.0, ""
        self._publish()
        threading.Thread(target=self._download_and_run, daemon=True, name="update-install").start()

    def _download_and_run(self) -> None:
        inst = self.info["installer"]
        dest = Path(tempfile.gettempdir()) / inst["name"]
        try:
            req = urllib.request.Request(inst["url"], headers={"User-Agent": f"DearMoments/{self.current}"})
            h = hashlib.sha256()
            got = 0
            last = 0.0
            with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
                total = int(r.headers.get("Content-Length") or inst.get("size") or 0)
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    if total and time.time() - last > 0.3:
                        self.progress, last = got / total, time.time()
                        self._publish()
            if inst.get("size") and got != int(inst["size"]):
                raise UpdateError("The download was incomplete. Please try again.")
            digest = str(inst.get("digest") or "")
            if digest.startswith("sha256:") and digest.split(":", 1)[1].lower() != h.hexdigest():
                raise UpdateError("The download is damaged (checksum mismatch). Please try again.")
            self.state, self.progress = "installing", 1.0
            self._publish()
            log.info("starting installer %s", dest)
            flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            subprocess.Popen([str(dest), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                              "/UPDATE=1"], creationflags=flags, close_fds=True, cwd=str(dest.parent))
            time.sleep(1.5)
            if self.on_exit:
                self.on_exit()
        except Exception as e:  # noqa: BLE001
            log.exception("update failed")
            self.state, self.error = "error", str(e) if isinstance(e, UpdateError) else f"Update failed: {e}"
            self._publish()
            try:
                os.remove(dest)
            except OSError:
                pass
