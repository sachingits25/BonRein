"""Encryption in transit (Outcome 5): TLS 1.3 only, a certificate authority that can't vouch for any other site,
and over Wi-Fi only the personal tracker is served."""
import socket
import ssl
import threading
import time

import pytest
from cryptography import x509
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tracker import security, tls


@pytest.fixture
def certs(tmp_path):
    return tls.make_certs(tmp_path, dns=["localhost", "my-pc"], ips=["127.0.0.1", "192.168.1.23"]), tmp_path


def test_certificate_names_this_computer_and_its_authority_is_constrained(certs):
    info, d = certs
    ca = x509.load_pem_x509_certificate((d / "ca.pem").read_bytes())
    srv = x509.load_pem_x509_certificate((d / "server.pem").read_bytes())
    san = srv.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert set(san.get_values_for_type(x509.DNSName)) == {"localhost", "my-pc"}
    assert {str(i) for i in san.get_values_for_type(x509.IPAddress)} == {"127.0.0.1", "192.168.1.23"}
    nc = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert nc.critical and {str(n.value) for n in nc.value.permitted_subtrees} >= {"my-pc", "192.168.1.23/32"}
    assert (srv.not_valid_after_utc - srv.not_valid_before_utc).days <= 398          # what phones accept
    assert ca.extensions.get_extension_for_class(x509.BasicConstraints).value.path_length == 0
    # the authority's private key is never written; only the server's key exists, and git ignores the folder
    keys = [p.name for p in d.iterdir() if b"PRIVATE KEY" in p.read_bytes()]
    assert keys == ["server.key"] and (d / ".gitignore").read_text().strip() == "*"


def test_certificate_is_remade_when_an_address_changes(certs):
    info, d = certs
    assert tls.certs_current(d, ["localhost", "my-pc"], ["127.0.0.1", "192.168.1.23"])
    assert not tls.certs_current(d, ["localhost", "my-pc"], ["127.0.0.1", "192.168.1.40"])     # new Wi-Fi address


def _serve(app, d, port):
    import uvicorn
    from tracker.secure_server import config
    srv = uvicorn.Server(config(app, "127.0.0.1", port, str(d / "server.pem"), str(d / "server.key")))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            return srv, t
        time.sleep(0.05)
    raise RuntimeError("server did not start")


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_server_speaks_tls_13_only_and_the_chain_verifies(certs):
    info, d = certs
    app = FastAPI()
    app.get("/ping")(lambda: {"ok": True})
    port = _free_port()
    srv, t = _serve(app, d, port)
    try:
        good = ssl.create_default_context(cafile=str(d / "ca.pem"))
        with socket.create_connection(("127.0.0.1", port)) as raw, good.wrap_socket(raw, server_hostname="localhost") as s:
            assert s.version() == "TLSv1.3"
        old = ssl.create_default_context(cafile=str(d / "ca.pem"))
        old.maximum_version = ssl.TLSVersion.TLSv1_2
        with pytest.raises(ssl.SSLError):
            with socket.create_connection(("127.0.0.1", port)) as raw, old.wrap_socket(raw, server_hostname="localhost"):
                pass
    finally:
        srv.should_exit = True
        t.join(5)


def test_over_wifi_only_the_tracker_is_served(monkeypatch):
    app = FastAPI()
    for path in ("/me", "/api/me/home", "/static/me.js", "/", "/world", "/api/ib/tools", "/api/markets"):
        app.get(path)(lambda: {"ok": True})
    security.install(app)
    phone = TestClient(app, base_url="https://localhost")          # TestClient's client host is not loopback
    assert phone.get("/api/ib/tools").status_code == 200           # sharing off: unchanged
    monkeypatch.setenv("BONREIN_LAN", "1")
    for ok in ("/me", "/api/me/home", "/static/me.js"):
        assert phone.get(ok).status_code == 200, ok
    for blocked in ("/", "/world", "/api/ib/tools", "/api/markets"):
        assert phone.get(blocked).status_code == 403, blocked
    plain = TestClient(app, base_url="http://localhost")
    assert plain.get("/me").status_code == 403                     # never plain HTTP to another device


def test_hsts_only_for_the_wifi_name_never_localhost(monkeypatch):
    monkeypatch.setattr(security, "ALLOWED_HOSTS", security.ALLOWED_HOSTS | {"192.168.1.23"})
    app = FastAPI()
    app.get("/me")(lambda: {"ok": True})
    security.install(app)
    assert "strict-transport-security" not in TestClient(app, base_url="https://localhost").get("/me").headers
    assert TestClient(app, base_url="https://192.168.1.23").get("/me").headers["strict-transport-security"]
