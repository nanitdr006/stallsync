"""FTP server so Canon (and other) cameras can send photos over Wi-Fi without a cable."""
from __future__ import annotations

import logging
import threading
from pathlib import Path

from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler
from pyftpdlib.servers import ThreadedFTPServer

log = logging.getLogger("stallsync.ftp")


def start_ftp(cfg, hub, incoming: Path) -> ThreadedFTPServer | None:
    ftp_cfg = cfg.get("sources.ftp", {})
    if not ftp_cfg.get("enabled"):
        return None
    auth = DummyAuthorizer()
    for user, password in (ftp_cfg.get("users") or {}).items():
        home = incoming / str(user)
        home.mkdir(parents=True, exist_ok=True)
        auth.add_user(str(user), str(password), str(home), perm="elradfmwMT")

    class Handler(FTPHandler):
        authorizer = auth
        banner = "Dear Moments ready"
        passive_ports = list(range(int(ftp_cfg["passive_ports"][0]), int(ftp_cfg["passive_ports"][1]) + 1))
        timeout = 120
        # bigger buffers = faster transfers from the camera
        ac_in_buffer_size = 262144
        ac_out_buffer_size = 262144

        def on_login(self, username):
            log.info("camera '%s' logged in from %s", username, self.remote_ip)

        def on_file_received(self, file):
            ingestor = hub.ingestor  # looked up each time: the event can change while running
            if not ingestor.accepts(file):
                log.info("FTP: ignoring %s (not a photo type we print)", file)
                return
            try:
                with hub.lock:
                    hub.ingestor.submit_file(Path(file), f"ftp:{self.username}", move=True)
            except Exception:  # noqa: BLE001
                log.exception("FTP: could not ingest %s", file)

        def on_incomplete_file_received(self, file):
            Path(file).unlink(missing_ok=True)

    server = ThreadedFTPServer(("0.0.0.0", int(ftp_cfg.get("port", 2121))), Handler)
    server.max_cons = 32
    threading.Thread(target=server.serve_forever, kwargs={"handle_exit": False}, daemon=True, name="ftp").start()
    log.info("FTP server on port %s for cameras: %s", ftp_cfg.get("port"), ", ".join(ftp_cfg.get("users") or {}))
    return server


def reload_users(server, cfg, incoming: Path) -> None:
    """Apply camera logins changed on the dashboard, without restarting the FTP server."""
    if server is None:
        return
    auth = server.handler.authorizer
    users = {str(k): str(v) for k, v in (cfg.get("sources.ftp.users") or {}).items()}
    for name in list(auth.user_table):
        if name not in users or auth.user_table[name]["pwd"] != users[name]:
            auth.remove_user(name)
    for name, password in users.items():
        if not auth.has_user(name):
            home = incoming / name
            home.mkdir(parents=True, exist_ok=True)
            auth.add_user(name, password, str(home), perm="elradfmwMT")
    log.info("FTP logins now: %s", ", ".join(users) or "none")
