"""The /api/me routes: locked by default, CSRF header required, foreign Host refused, data round-trips exactly."""
import pyotp
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tracker import api, security
from tracker import vault as V


@pytest.fixture
def client(tmp_path, monkeypatch):
    store = {}

    class KR:
        def get_password(self, s, n): return store.get((s, n))
        def set_password(self, s, n, v): store[(s, n)] = v
        def delete_password(self, s, n): store.pop((s, n))
    monkeypatch.setattr(V, "_keyring", lambda: KR())
    monkeypatch.setenv("BONREIN_VAULT", str(tmp_path / "v.db"))
    api.reset_services()
    app = FastAPI()
    app.include_router(api.router)
    security.install(app)
    c = TestClient(app, base_url="http://localhost")
    yield c
    api.reset_services()


H = {"X-Bonrein": "1"}


def sign_up(c):
    s = c.post("/api/me/setup/totp/begin", headers=H).json()["secret"]
    r = c.post("/api/me/setup/totp/confirm", json={"code": pyotp.TOTP(s).now()}, headers=H)
    assert r.status_code == 200, r.text
    return s


def test_locked_until_signed_in(client):
    assert client.get("/api/me/accounts").status_code == 401
    assert client.get("/api/me/status").json() == {"set_up": False, "unlocked": False, "methods": {"passkeys": 0, "totp": False}, "idle_lock_seconds": 600}
    sign_up(client)
    assert client.get("/api/me/accounts").status_code == 200


def test_csrf_header_required(client):
    sign_up(client)
    assert client.post("/api/me/accounts", json={"kind": "bank", "name": "S"}).status_code == 403
    assert client.post("/api/me/accounts", json={"kind": "bank", "name": "S"}, headers=H).status_code == 200


def test_second_method_needs_unlock(client):
    sign_up(client)
    client.post("/api/me/lock", headers=H)
    assert client.post("/api/me/setup/totp/begin", headers=H).status_code == 401
    assert client.post("/api/me/setup/passkey/options", headers=H).status_code == 401


def test_foreign_host_refused_and_headers_set(client):
    r = client.get("/api/me/status", headers={"Host": "evil.example"})
    assert r.status_code == 421
    r = client.get("/api/me/status")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"] and r.headers["cache-control"] == "no-store"


def test_cookie_is_httponly_strict(client):
    s = client.post("/api/me/setup/totp/begin", headers=H).json()["secret"]
    r = client.post("/api/me/setup/totp/confirm", json={"code": pyotp.TOTP(s).now()}, headers=H)
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc and "path=/api/me" in sc


def test_money_round_trip_and_hand_checked_total(client):
    sign_up(client)
    a = client.post("/api/me/accounts", json={"kind": "bank", "name": "Savings", "opening": "25,000.50"}, headers=H).json()["id"]
    for d, amt in (("2026-12-01", "-1,234.56"), ("2026-12-02", "75000"), ("2026-12-03", "-0.94")):
        assert client.post("/api/me/transactions", json={"account_id": a, "date": d, "amount": amt, "description": "t"}, headers=H).status_code == 200
    # 25,000.50 - 1,234.56 + 75,000.00 - 0.94 = 98,765.00
    assert client.get("/api/me/accounts").json()[0]["balance_paise"] == 9876500
    assert client.post("/api/me/transactions", json={"account_id": a, "date": "2026-12-04", "amount": "1e9"}, headers=H).status_code in (200, 400)
    assert client.post("/api/me/transactions", json={"account_id": a, "date": "2026-12-04", "amount": "abc"}, headers=H).status_code == 400
    assert client.post("/api/me/transactions", json={"account_id": 999, "date": "2026-12-04", "amount": "1"}, headers=H).status_code == 404


def test_export_has_no_secrets_and_delete_everything(client, tmp_path):
    s = sign_up(client)
    client.post("/api/me/accounts", json={"kind": "bank", "name": "Savings"}, headers=H)
    e = client.get("/api/me/export")
    assert e.status_code == 200 and "Savings" in e.text and s not in e.text and "token_hash" not in e.text
    assert client.post("/api/me/delete-everything", json={"confirm": "yes"}, headers=H).status_code == 400
    assert client.post("/api/me/delete-everything", json={"confirm": "DELETE"}, headers=H).status_code == 200
    assert not (tmp_path / "v.db").exists()
    assert client.get("/api/me/status").json()["set_up"] is False


def test_wrong_codes_rate_limited(client):
    sign_up(client)
    client.post("/api/me/lock", headers=H)
    codes = [client.post("/api/me/login/totp", json={"code": "000000"}, headers=H).status_code for _ in range(7)]
    assert codes[-1] == 429


def test_import_twice_no_duplicates_and_total_to_the_rupee(client):
    from pathlib import Path
    sign_up(client)
    a = client.post("/api/me/accounts", json={"kind": "bank", "name": "HDFC", "opening": "10000"}, headers=H).json()["id"]
    data = (Path(__file__).parent / "fixtures" / "importers" / "hdfc_statement.csv").read_bytes()
    r1 = client.post(f"/api/me/import/{a}", files={"file": ("hdfc.csv", data, "text/csv")}, headers=H).json()
    r2 = client.post(f"/api/me/import/{a}", files={"file": ("hdfc.csv", data, "text/csv")}, headers=H).json()
    assert (r1["added"], r2["added"], r2["skipped_duplicates"]) == (5, 0, 5)
    # hand check against the statement's own summary: opening 10,000.00 - 3,749.99 + 51,250.50 = 57,500.51
    assert r2["balance_paise"] == 5750051
    bad = client.post(f"/api/me/import/{a}", files={"file": ("x.pdf", b"%PDF-garbage", "application/pdf")}, headers=H)
    assert bad.status_code == 400 and "Traceback" not in bad.text
