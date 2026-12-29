"""Customers on their own mobile data: a public internet link to the customer page only.

How it works
------------
* A second, small web server on this laptop (127.0.0.1 only) serves just the customer page and its
  upload: no dashboard, no settings, no other photos (``create_app(hub, public_only=True)``).
* Cloudflare's free ``cloudflared`` program connects that server to the internet with an https link.
  Customers' phones reach it over mobile data or any Wi-Fi; the laptop needs internet for this
  (a phone on USB tethering, a dongle or venue Wi-Fi) while it stays on the stall network too.
* Two kinds of link:
    - quick:  free, no account; a new random https://….trycloudflare.com address each time it starts.
    - token:  your own Cloudflare tunnel (free account): the same address every event, so a printed
              poster keeps working. Paste the tunnel token and its address in the dashboard.
* cloudflared is downloaded once from Cloudflare's GitHub releases (about 50 MB) when first needed,
  or taken from the PATH / the tools folder if it is already there.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

log = logging.getLogger("stallsync.internet")

RELEASE = "https://github.com/cloudflare/cloudflared/releases/latest/download/"
QUICK_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
CONNECTED = re.compile(r"Registered tunnel connection|Connection [0-9a-f-]+ registered", re.I)


def asset_name() -> str | None:
    import platform

    arch = platform.machine().lower()
    if sys.platform == "win32":
        return "cloudflared-windows-386.exe" if arch in ("x86", "i386", "i686") else "cloudflared-windows-amd64.exe"
    if sys.platform.startswith("linux"):
        return {"aarch64": "cloudflared-linux-arm64", "arm64": "cloudflared-linux-arm64",
                "armv7l": "cloudflared-linux-arm"}.get(arch, "cloudflared-linux-amd64")
    return None  # macOS: install with Homebrew (brew install cloudflared), found on the PATH


class InternetLink:
    def __init__(self, hub, tools_dir: Path):
        self.hub = hub
        self.cfg = hub.cfg
        self.tools = tools_dir
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.server = None
        self.port = 0
        self.state = "off"        # off | downloading | starting | online | error
        self.url = ""
        self.error = ""
        self.progress = 0.0
        self.wanted = False
        self._gen = 0

    # ---- settings ---------------------------------------------------------
    def settings(self) -> dict:
        return self.cfg.get("customer.internet") or {}

    def public_url(self) -> str:
        """The customer page address on the internet, or '' when the link is not up."""
        return (self.url.rstrip("/") + "/c") if self.state == "online" and self.url else ""

    def info(self) -> dict:
        s = self.settings()
        return {"enabled": bool(s.get("enabled")), "mode": s.get("mode") or "quick", "state": self.state,
                "url": self.public_url(), "error": self.error, "progress": round(self.progress, 2),
                "installed": bool(self.binary()), "own_url": s.get("url") or "",
                "has_token": bool(s.get("token"))}

    def publish(self) -> None:
        self.hub.bus.publish("internet", internet=self.info())

    # ---- cloudflared ----------------------------------------------------
    def binary(self) -> str | None:
        name = "cloudflared.exe" if sys.platform == "win32" else "cloudflared"
        local = self.tools / name
        if local.exists() and local.stat().st_size > 1_000_000:
            return str(local)
        return shutil.which("cloudflared")

    def download(self) -> str:
        asset = asset_name()
        if not asset:
            raise RuntimeError("Install cloudflared first (macOS: brew install cloudflared)")
        self.tools.mkdir(parents=True, exist_ok=True)
        dest = self.tools / ("cloudflared.exe" if sys.platform == "win32" else "cloudflared")
        tmp = dest.with_name(dest.name + ".part")
        self.state, self.progress, self.error = "downloading", 0.0, ""
        self.publish()
        req = urllib.request.Request(RELEASE + asset, headers={"User-Agent": "DearMoments"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                got, last = 0, 0.0
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if total and time.time() - last > 0.5:
                        self.progress, last = got / total, time.time()
                        self.publish()
        except OSError as e:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"Could not download the internet link program: {e}. "
                               "Is this laptop connected to the internet?") from e
        if tmp.stat().st_size < 1_000_000:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("The download was incomplete. Try again.")
        if sys.platform != "win32":
            tmp.chmod(0o755)
        os.replace(tmp, dest)
        self.progress = 1.0
        log.info("cloudflared downloaded to %s", dest)
        return str(dest)

    # ---- local customer-only server ----------------------------------------
    def _ensure_server(self) -> int:
        if self.server is not None and self.server.started:
            return self.port
        import socket

        import uvicorn

        from .server import create_app

        want = int(self.settings().get("port") or 8091)
        own = (self.settings().get("mode") or "quick") == "token"
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", want))
            except OSError:
                if own:  # your own tunnel is set up for exactly this port
                    raise RuntimeError(f"Port {want} on this laptop is busy; close the program using it")
                s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        srv = uvicorn.Server(uvicorn.Config(create_app(self.hub, public_only=True), host="127.0.0.1", port=port,
                                            log_level="warning", log_config=None, proxy_headers=False))
        srv.install_signal_handlers = lambda: None
        threading.Thread(target=srv.run, daemon=True, name="customer-internet").start()
        for _ in range(100):
            if srv.started:
                break
            time.sleep(0.05)
        self.server, self.port = srv, port
        return port

    # ---- start / stop -------------------------------------------------------
    def apply(self, force: bool = False) -> None:
        """Start or stop to match the settings (at start-up and after settings change).
        A running link is only restarted when its own settings changed (a quick link would get a new address)."""
        s = self.settings()
        on = (bool(s.get("enabled")) and bool((self.cfg.get("customer") or {}).get("enabled", True))) \
            or bool((self.cfg.get("remote") or {}).get("enabled"))  # control from far away uses the same link
        sig = (on, s.get("mode") or "quick", str(s.get("token") or ""), int(s.get("port") or 8091), str(s.get("url") or ""))
        if not force and sig == getattr(self, "_applied", None) and (not on or self.state != "error"):
            return
        self._applied = sig
        if on:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        with self.lock:
            self.wanted = True
            self._gen += 1
            gen = self._gen
            self._kill()
        threading.Thread(target=self._run, args=(gen,), daemon=True, name="internet-link").start()

    def stop(self) -> None:
        with self.lock:
            self.wanted = False
            self._gen += 1
            self._kill()
            self.state, self.url, self.error = "off", "", ""
        self.publish()

    def shutdown(self) -> None:
        self.stop()
        if self.server is not None:
            self.server.should_exit = True

    def _kill(self) -> None:
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.terminate()
                p.wait(5)
            except Exception:  # noqa: BLE001
                try:
                    p.kill()
                except Exception:  # noqa: BLE001
                    pass

    def _command(self, exe: str, port: int) -> list[str]:
        s = self.settings()
        base = [exe, "tunnel", "--no-autoupdate"]
        if (s.get("mode") or "quick") == "token":
            token = str(s.get("token") or "").strip()
            if not token:
                raise RuntimeError("Paste your Cloudflare tunnel token, or choose the free quick link")
            # the tunnel's public hostname points to http://localhost:<port> in the Cloudflare dashboard
            return base + ["run", "--token", token]
        return base + ["--url", f"http://127.0.0.1:{port}"]

    def _run(self, gen: int) -> None:
        backoff = 3.0
        while self.wanted and gen == self._gen:
            try:
                exe = self.binary() or self.download()
                if gen != self._gen:
                    return
                port = self._ensure_server()
                self.state, self.url, self.error = "starting", "", ""
                self.publish()
                cmd = self._command(exe, port)
                flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
                with self.lock:
                    if gen != self._gen:
                        return
                    self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                                 encoding="utf-8", errors="replace", creationflags=flags)
                    proc = self.proc
                self._watch(proc, gen)
            except Exception as e:  # noqa: BLE001
                log.warning("internet link: %s", e)
                if gen == self._gen:
                    self.state, self.error = "error", str(e)
                    self.publish()
                if "token" in str(e).lower() and "paste" in str(e).lower():
                    return
            if not self.wanted or gen != self._gen:
                return
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)

    def _watch(self, proc: subprocess.Popen, gen: int) -> None:
        s = self.settings()
        own = (s.get("mode") or "quick") == "token"
        tail: list[str] = []
        for line in proc.stdout:  # type: ignore[union-attr]
            if gen != self._gen:
                break
            line = line.strip()
            if line:
                tail = (tail + [line])[-12:]
                log.debug("cloudflared: %s", line)
            m = QUICK_URL.search(line)
            if m and not own:
                self.url = m.group(0)
            if CONNECTED.search(line) and (self.url or own):
                if own:
                    self.url = "https://" + re.sub(r"^https?://", "", str(s.get("url") or "")).strip("/")
                if self.state != "online":
                    self.state, self.error = "online", ""
                    log.info("internet link online: %s", self.public_url())
                    self.publish()
                    self.hub.bus.publish("alert", level="info",
                                         message="Customers can now send photos over mobile data")
        code = proc.wait()
        if gen == self._gen and self.wanted:
            reason = next((t for t in reversed(tail) if "ERR" in t or "error" in t.lower()), tail[-1] if tail else "")
            self.state, self.url = "error", ""
            self.error = friendly_error(reason, code)
            self.publish()


def friendly_error(line: str, code: int | None) -> str:
    low = line.lower()
    if any(k in low for k in ("no such host", "dial tcp", "network is unreachable", "i/o timeout",
                              "failed to request quick tunnel", "connection refused", "context deadline")):
        return "This laptop has no internet. Connect a phone by USB tethering (or venue Wi-Fi); it retries by itself."
    if "token" in low or "unauthorized" in low or "invalid" in low:
        return "Cloudflare did not accept the tunnel token. Copy it again from the Cloudflare dashboard."
    return f"The internet link stopped ({line[-160:] or f'code {code}'}). Retrying…"


# ---- simple per-address limits for the public server ---------------------------
class RateLimit:
    """At most `count` requests per `window` seconds per client address."""

    def __init__(self, count: int, window: float):
        self.count, self.window = count, window
        self.hits: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def allow(self, who: str) -> bool:
        now = time.time()
        with self.lock:
            if len(self.hits) > 5000:
                self.hits = {k: v for k, v in self.hits.items() if v and v[-1] > now - self.window}
            h = [t for t in self.hits.get(who, []) if t > now - self.window]
            if len(h) >= self.count:
                self.hits[who] = h
                return False
            h.append(now)
            self.hits[who] = h
            return True
