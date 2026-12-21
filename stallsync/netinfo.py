"""Find this laptop's local IP addresses (works with no internet)."""
from __future__ import annotations

import socket


def local_ips() -> list[str]:
    ips: list[str] = []
    # 1) the address used for the default route (no packet is sent)
    for probe in ("192.168.1.1", "10.255.255.255", "8.8.8.8"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((probe, 1))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
        except OSError:
            pass
    # 2) every address of this host name
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    # private LAN addresses first
    ips.sort(key=lambda ip: 0 if ip.startswith(("192.168.", "10.", "172.")) else 1)
    return ips or ["127.0.0.1"]
