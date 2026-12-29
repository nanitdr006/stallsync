"""Control a stall from far away, over the internet.

Two sides, both in the same app:

* **The stall** (the laptop with the camera, phones and printer) switches on *Allow control
  from far away*. It then opens its internet link (the same Cloudflare link customers use on
  mobile data) and makes an **access code**. Anyone with the link *and* the code gets that
  stall's own dashboard: the photos as they arrive, Print on the stall's printer, edits, sheets.
  Nothing else on the link changes: without the code it is still only the customer page.

* **Your laptop** keeps a list of stalls (Manage → Locations): a name, the stall's link and its
  code. It shows each stall's live numbers and newest photos, and **Open** logs you into that
  stall's dashboard in a new window with a one-time ticket, so the code never sits in a URL.

The code is 12 letters/digits (about 60 bits) and every wrong try is slowed down and limited per
address, so it cannot be guessed. Changing the code logs every remote window out at once.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("stallsync.remote")

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: easy to read out on the phone
CODE_LEN = 12
REMOTE_COOKIE = "dm_remote"
TICKET_LIFE = 120  # seconds a one-time login ticket stays valid
HEADER = "X-Stall-Code"
INVITE = re.compile(r"(https?://[^\s#]+)(?:[^\s#]*)?(?:#([A-Za-z0-9-]{8,40}))?")


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))


def clean_code(code: str | None) -> str:
    """'k7qm-2xra pz4n' -> 'K7QM2XRAPZ4N' (spaces, dashes and case do not matter)."""
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper())[:40]


def show_code(code: str) -> str:
    c = clean_code(code)
    return "-".join(c[i:i + 4] for i in range(0, len(c), 4))


def base_url(url: str) -> str:
    """The stall's address without a path: 'https://x.trycloudflare.com/c' -> 'https://x.trycloudflare.com'."""
    u = urllib.parse.urlsplit(str(url or "").strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        return ""
    return f"{u.scheme}://{u.netloc}"


def parse_invite(text: str) -> tuple[str, str]:
    """An invite is the stall's link with the code after '#' (as the stall copies it):
    https://x.trycloudflare.com/remote#K7QM-2XRA-PZ4N. Returns (base url, code)."""
    m = INVITE.search(str(text or ""))
    if not m:
        return "", ""
    return base_url(m.group(1)), clean_code(m.group(2) or "")


class Gate:
    """The stall side: is this browser allowed in, one-time tickets, slowed-down wrong tries."""

    def __init__(self, cfg, secret: bytes):
        self.cfg = cfg
        self.secret = secret
        self.tickets: dict[str, float] = {}
        self.fails: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def settings(self) -> dict:
        return self.cfg.get("remote") or {}

    def enabled(self) -> bool:
        s = self.settings()
        return bool(s.get("enabled")) and len(clean_code(s.get("code"))) >= 8

    def code(self) -> str:
        return clean_code(self.settings().get("code"))

    def check_code(self, given: str) -> bool:
        return self.enabled() and hmac.compare_digest(clean_code(given).encode(), self.code().encode())

    def cookie_value(self) -> str:
        return hmac.new(self.secret, b"remote:" + self.code().encode(), hashlib.sha256).hexdigest()

    def ok(self, cookies) -> bool:
        if not self.enabled():
            return False
        return hmac.compare_digest(str(cookies.get(REMOTE_COOKIE, "")), self.cookie_value())

    # wrong codes: at most 8 tries in 10 minutes per address
    def blocked(self, who: str) -> bool:
        now = time.time()
        with self.lock:
            h = [t for t in self.fails.get(who, []) if t > now - 600]
            self.fails[who] = h
            return len(h) >= 8

    def failed(self, who: str) -> None:
        with self.lock:
            self.fails.setdefault(who, []).append(time.time())
            if len(self.fails) > 2000:
                now = time.time()
                self.fails = {k: v for k, v in self.fails.items() if v and v[-1] > now - 600}

    def ticket(self) -> str:
        t = secrets.token_urlsafe(24)
        now = time.time()
        with self.lock:
            self.tickets = {k: v for k, v in self.tickets.items() if v > now}
            self.tickets[t] = now + TICKET_LIFE
        return t

    def use_ticket(self, t: str) -> bool:
        with self.lock:
            exp = self.tickets.pop(str(t or ""), 0)
        return self.enabled() and exp > time.time()


# ---- your laptop: talk to a stall over the internet ---------------------------------
class StallError(Exception):
    pass


def _call(url: str, code: str, path: str, method: str = "GET", timeout: float = 8.0, raw: bool = False):
    base = base_url(url)
    if not base:
        raise StallError("The stall link is not a web address")
    req = urllib.request.Request(base + path, method=method, data=b"{}" if method == "POST" else None,
                                 headers={HEADER: clean_code(code), "Content-Type": "application/json",
                                          "User-Agent": "DearMoments-Locations"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
            body = r.read(8 * 1024 * 1024)
            return (body, r.headers.get("Content-Type", "")) if raw else json.loads(body.decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise StallError("Wrong access code, or control from far away is off at the stall") from e
        if e.code == 404:
            raise StallError("This link has no stall that allows control from far away (is it switched on there?)") from e
        if e.code == 429:
            raise StallError("Too many wrong codes: wait 10 minutes") from e
        if e.code in (502, 503, 530, 1033):
            raise StallError("The stall is offline (no internet there, or Dear Moments is closed)") from e
        raise StallError(f"The stall answered {e.code}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", e)
        if "Name or service not known" in str(reason) or "getaddrinfo" in str(reason) or "nodename" in str(reason):
            raise StallError("The stall's link is not online: it gets a new address each time its internet "
                             "link starts. Ask the stall for the new invite.") from e
        raise StallError("Can't reach the stall: no internet here or there") from e
    except ValueError as e:
        raise StallError("That address is not a Dear Moments stall") from e


def stall_summary(url: str, code: str) -> dict:
    return _call(url, code, "/api/remote/summary")


def stall_ticket(url: str, code: str) -> str:
    r = _call(url, code, "/api/remote/ticket", method="POST")
    t = str(r.get("ticket") or "")
    if not t:
        raise StallError("The stall did not give a ticket")
    return base_url(url) + "/remote/enter?t=" + urllib.parse.quote(t)


def stall_thumb(url: str, code: str, pid: int) -> tuple[bytes, str]:
    return _call(url, code, f"/api/remote/thumb/{int(pid)}", raw=True, timeout=10)
