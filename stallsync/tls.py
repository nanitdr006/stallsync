"""A self-made HTTPS certificate so phones can use the live camera with no internet.

Phone browsers only allow a web page to use the camera over HTTPS. The laptop makes its own
certificate once (kept in <data>/tls/); the first time, each phone shows a warning that has to be
accepted (Advanced -> Proceed), because no internet authority signed it.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import logging
import socket
from pathlib import Path

log = logging.getLogger("stallsync.tls")


def ensure_cert(folder: Path, ips: list[str] | None = None) -> tuple[Path, Path] | None:
    """Return (cert, key), creating them when missing. None if the cryptography package is missing."""
    folder.mkdir(parents=True, exist_ok=True)
    cert, key = folder / "cert.pem", folder / "key.pem"
    if cert.exists() and key.exists():
        return cert, key
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except ImportError:
        log.warning("cryptography is not installed: no HTTPS, so phones get the simple camera only")
        return None
    host = socket.gethostname() or "dearmoments"
    names: list[x509.GeneralName] = [x509.DNSName("localhost"), x509.DNSName(host)]
    for ip in ["127.0.0.1"] + list(ips or []):
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(ip)))
        except ValueError:
            pass
    k = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Dear Moments stall"),
                         x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Dear Moments")])
    now = dt.datetime.now(dt.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(k.public_key())
         .serial_number(x509.random_serial_number())
         .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=825))
         .add_extension(x509.SubjectAlternativeName(names), critical=False)
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
         .sign(k, hashes.SHA256()))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    cert.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    log.info("made an HTTPS certificate for the live camera: %s", cert)
    return cert, key
