"""Run Bonrein over HTTPS, TLS 1.3 only.  python -m tracker.secure_server [--lan] [--port 8443]

Without --lan it listens on this computer only. With --lan it also listens on your Wi-Fi address, and then only the
personal tracker (/me, behind its own encrypted vault and sign-in) answers other devices; everything else stays
on this computer (security.py). Plain HTTP is never offered to other devices.
"""
from __future__ import annotations

import argparse
import os
import ssl
import sys

from . import tls


def config(app, host: str, port: int, certfile: str, keyfile: str):
    """A uvicorn config whose TLS context refuses anything older than TLS 1.3."""
    import uvicorn
    cfg = uvicorn.Config(app, host=host, port=port, ssl_certfile=certfile, ssl_keyfile=keyfile, log_level="warning",
                         access_log=False)
    cfg.load()
    cfg.ssl.minimum_version = ssl.TLSVersion.TLSv1_3
    return cfg


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--lan", action="store_true", help="also serve /me to devices on your Wi-Fi")
    ap.add_argument("--port", type=int, default=8443)
    a = ap.parse_args(argv)
    info, new = tls.ensure()
    if a.lan:
        os.environ["BONREIN_LAN"] = "1"
        os.environ["BONREIN_HOSTS"] = ",".join(info["ips"] + info["dns"])
    sys.path.insert(0, str(tls.ROOT / "src"))
    from app import app  # noqa: E402  (after the host list is set: security.py reads it on import)
    import uvicorn
    print(f"Bonrein over HTTPS (TLS 1.3 only): https://localhost:{a.port}/me")
    if a.lan:
        for ip in info["ips"]:
            if not ip.startswith("127."):
                print(f"  on your phone: https://{ip}:{a.port}/me   (sign in with your authenticator app)")
        if new:
            print(f"  first time: install {tls.TLS_DIR / 'ca.crt'} on the phone and trust it (it only vouches for this computer)")
    uvicorn.Server(config(app, "0.0.0.0" if a.lan else "127.0.0.1", a.port,
                          str(tls.TLS_DIR / "server.pem"), str(tls.TLS_DIR / "server.key"))).run()


if __name__ == "__main__":
    main()
