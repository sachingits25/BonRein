"""TLS 1.3 for using Bonrein from your phone on your own Wi-Fi (NEEDS_ME #5).

`python -m tracker.tls` (or run_secure.bat) makes, inside data/tls/ (never committed):
  ca.crt / ca.pem   a certificate authority for THIS computer only, to install on your phone once
  server.pem/.key   the server's certificate, signed by it, valid 397 days (the most phones accept)

Two choices keep the authority harmless if the file ever leaked:
  * it carries a name constraint: it can only vouch for this computer's own names and Wi-Fi addresses, so it can
    never be used to fake any other website on a phone that trusts it;
  * its private key is used once and thrown away, never written to disk. A new address or an expired certificate
    means a new authority (install it again), which is a small price for a key nobody can steal.
The server then accepts TLS 1.3 only. Over Wi-Fi only the personal tracker (/me) is served; see security.py.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import socket
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TLS_DIR = ROOT / "data" / "tls"
DAYS = 397


def lan_ips() -> list[str]:
    """This computer's address on the local network (the route to a documentation-only address; no packet is sent)."""
    ips = set()
    for probe in ("192.0.2.1", "10.255.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((probe, 1))
            ips.add(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    return sorted(ip for ip in ips if not ip.startswith(("127.", "0.")))


def names_for_this_computer() -> tuple[list[str], list[str]]:
    host = socket.gethostname().lower()
    dns = sorted({"localhost", host, f"{host}.local"})
    return dns, ["127.0.0.1", *lan_ips()]


def make_certs(out: Path = TLS_DIR, dns: list[str] | None = None, ips: list[str] | None = None,
               now: dt.datetime | None = None) -> dict:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    if dns is None or ips is None:
        d, i = names_for_this_computer()
        dns, ips = dns or d, ips or i
    now = now or dt.datetime.now(dt.timezone.utc)
    out.mkdir(parents=True, exist_ok=True)
    (out / ".gitignore").write_text("*\n")                                   # keys never reach git

    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Bonrein on {dns[-1]} (this computer only)")])
    permitted = [x509.DNSName(n) for n in dns] + [x509.IPAddress(ipaddress.ip_network(f"{ip}/32")) for ip in ips]
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
          .not_valid_after(now + dt.timedelta(days=DAYS))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                       data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                                       encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.NameConstraints(permitted_subtrees=permitted, excluded_subtrees=None), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))

    key = ec.generate_private_key(ec.SECP256R1())
    san = [x509.DNSName(n) for n in dns] + [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, dns[-1])]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(now + dt.timedelta(days=DAYS))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    del ca_key                                                                # used once; never stored

    pem = serialization.Encoding.PEM
    (out / "ca.pem").write_bytes(ca.public_bytes(pem))
    (out / "ca.crt").write_bytes(ca.public_bytes(serialization.Encoding.DER))  # the file phones install
    (out / "server.pem").write_bytes(cert.public_bytes(pem) + ca.public_bytes(pem))
    (out / "server.key").write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    meta = {"dns": dns, "ips": ips, "expires": (now + dt.timedelta(days=DAYS)).isoformat(timespec="seconds")}
    (out / "names.json").write_text(json.dumps(meta, indent=1))
    return {**meta, "dir": str(out)}


def certs_current(out: Path = TLS_DIR, dns: list[str] | None = None, ips: list[str] | None = None) -> bool:
    """True when the certificate exists, has 30+ days left and still names every address this computer has."""
    try:
        meta = json.loads((out / "names.json").read_text())
    except (OSError, ValueError):
        return False
    if not (out / "server.pem").exists() or not (out / "server.key").exists():
        return False
    if dns is None or ips is None:
        dns, ips = names_for_this_computer()
    left = dt.datetime.fromisoformat(meta["expires"]) - dt.datetime.now(dt.timezone.utc)
    return left > dt.timedelta(days=30) and set(dns) <= set(meta["dns"]) and set(ips) <= set(meta["ips"])


def ensure() -> tuple[dict, bool]:
    if certs_current():
        return json.loads((TLS_DIR / "names.json").read_text()), False
    return make_certs(), True


if __name__ == "__main__":
    info, new = ensure()
    print(("New certificate made. " if new else "Certificate is current. ") + f"Valid until {info['expires'][:10]}.")
    print("Addresses:", ", ".join(info["ips"] + info["dns"]))
    if new:
        print(f"Install {TLS_DIR / 'ca.crt'} on your phone once (send it to yourself, open it, then trust it in Settings).")
