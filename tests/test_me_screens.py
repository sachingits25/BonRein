"""Home / Money / Invest / Plan routes: locked, CSRF-protected, exact money, and a no-sign-in preview that stores nothing."""
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tracker import api, api_money, security
from tracker import vault as V
from tests.test_me_api import H, sign_up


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
    app.include_router(api_money.router)
    security.install(app)
    c = TestClient(app, base_url="http://localhost")
    c.tmp = tmp_path
    yield c
    api.reset_services()


LOCKED_GETS = ["/api/me/home", "/api/me/budget", "/api/me/subscriptions", "/api/me/holdings", "/api/me/assets",
               "/api/me/goals", "/api/me/journal", "/api/me/stress/2008", "/api/me/categories"]


def test_every_screen_is_locked(client):
    for u in LOCKED_GETS:
        assert client.get(u).status_code == 401, u
    for u, body in [("/api/me/goals", {"name": "x", "target": "1"}), ("/api/me/assets", {"kind": "fd", "name": "x", "value": "1"}),
                    ("/api/me/journal", {"ticker": "X", "decision": "up"})]:
        assert client.post(u, json=body, headers=H).status_code == 401, u


def test_writes_need_the_csrf_header(client):
    sign_up(client)
    assert client.post("/api/me/goals", json={"name": "House", "target": "100"}).status_code == 403
    assert client.delete("/api/me/goals/1").status_code == 403


def test_home_totals_exact_and_offline(client):
    sign_up(client)
    a = client.post("/api/me/accounts", json={"kind": "bank", "name": "Savings", "opening": "1,00,000.10"}, headers=H).json()["id"]
    client.post("/api/me/transactions", json={"account_id": a, "date": "2026-12-01", "amount": "-333.33", "description": "SWIGGY"}, headers=H)
    client.post("/api/me/assets", json={"kind": "ppf", "name": "PPF", "value": "2,50,000"}, headers=H)
    client.post("/api/me/liabilities", json={"kind": "loan", "name": "Car loan", "outstanding": "75,000.01"}, headers=H)
    h = client.get("/api/me/home?offline=1").json()
    # 1,00,000.10 - 333.33 + 2,50,000.00 - 75,000.01 = 2,74,666.76
    assert h["net_worth"]["total_paise"] == 27466676
    assert h["since"] is None and not h["empty"]
    assert all(i["fresh"]["label"] for i in h["net_worth"]["items"])


def test_holdings_goals_journal_round_trip(client):
    sign_up(client)
    d = client.post("/api/me/accounts", json={"kind": "demat", "name": "Broker"}, headers=H).json()["id"]
    assert client.post("/api/me/holdings", json={"account_id": d, "kind": "demat", "symbol": "tcs.ns", "units": "0", "cost": "1"}, headers=H).status_code == 400
    assert client.post("/api/me/holdings", json={"account_id": 999, "kind": "demat", "symbol": "TCS.NS", "units": "2"}, headers=H).status_code == 404
    assert client.post("/api/me/holdings", json={"account_id": d, "kind": "demat", "symbol": "tcs.ns", "units": "2", "cost": "6,000"}, headers=H).status_code == 200
    hs = client.get("/api/me/holdings?offline=1").json()
    assert hs[0]["symbol"] == "TCS.NS" and hs[0]["fresh"]["label"] in ("End of day", "Stale", "No data")
    assert client.post("/api/me/goals", json={"name": "House", "target": "10,00,000", "saved": "2,00,000", "monthly": "20,000",
                                              "return_pct": 0}, headers=H).status_code == 200
    g = client.get("/api/me/goals").json()[0]
    assert g["months"] == 40
    assert client.post("/api/me/journal", json={"ticker": "TCS.NS", "decision": "up", "model_p_up": 0.55}, headers=H).status_code == 200
    j = client.get("/api/me/journal").json()
    assert j["entries"][0]["status"] == "waiting"
    assert client.delete(f"/api/me/goals/{g['id']}", headers=H).status_code == 200
    assert client.get("/api/me/goals").json() == []


def test_delete_only_known_tables(client):
    sign_up(client)
    for bad in ("accounts", "sqlite_master", "goals;drop table goals", "auth_sessions"):
        assert client.delete(f"/api/me/{bad}/1", headers=H).status_code in (404, 405), bad


def test_bad_input_is_refused(client):
    sign_up(client)
    assert client.post("/api/me/goals", json={"name": "x", "target": "abc"}, headers=H).status_code == 400
    assert client.post("/api/me/goals", json={"name": "x", "target": "-5"}, headers=H).status_code == 400
    assert client.post("/api/me/journal", json={"ticker": "../../etc", "decision": "up"}, headers=H).status_code == 422
    assert client.post("/api/me/holdings", json={"account_id": 1, "kind": "demat", "symbol": "<script>", "units": "1"}, headers=H).status_code == 422


def test_preview_needs_no_sign_in_and_stores_nothing(client):
    csv = ("Date,Description,Amount\n" + "".join(f"05/0{m}/2026,NETFLIX.COM,-649.00\n" for m in (1, 2, 3, 4))
           + "01/04/2026,SALARY APRIL,85000.00\n02/04/2026,SWIGGY ORDER,-456.78\n").encode()
    r = client.post("/api/me/preview", files={"file": ("s.csv", io.BytesIO(csv), "text/csv")}, headers=H)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["stored"] is False and p["count"] == 6
    assert p["in_paise"] == 8500000 and p["out_paise"] == 4 * 64900 + 45678
    assert any(s["every"] == "monthly" for s in p["subscriptions"])
    assert not (client.tmp / "v.db").exists()                       # nothing written
    # CSRF still applies
    assert client.post("/api/me/preview", files={"file": ("s.csv", io.BytesIO(csv), "text/csv")}).status_code == 403


def test_preview_bad_files_get_a_clear_message_not_a_crash(client):
    # final sweep 2026-12-25: an empty file or a corrupt PDF returned 500 Internal Server Error from the preview
    for name, data in (("empty.csv", b""), ("junk.pdf", bytes(range(256)) * 12), ("macro.xlsm", b"PK")):
        r = client.post("/api/me/preview", files={"file": (name, io.BytesIO(data), "application/octet-stream")}, headers=H)
        assert r.status_code == 400, (name, r.status_code, r.text)
        assert r.json()["detail"]


def test_tax_estimate_takes_amounts_in_the_body(client):
    sign_up(client)
    assert client.post("/api/me/tax", json={}).status_code == 403
    r = client.post("/api/me/tax", json={"salary": "15,00,000"}, headers=H).json()
    assert r["new"]["tax_paise"] == 97_500 * 100 and r["lower"] in ("new", "old")
    assert client.post("/api/me/tax", json={"salary": "lots"}, headers=H).status_code == 400


def test_file_password_never_travels_in_the_url(client):
    """Security review finding: a statement password in ?password= ends up in access logs. It must be a form field."""
    spec = client.app.openapi()
    for path in ("/api/me/preview", "/api/me/import/{account_id}"):
        params = spec["paths"][path]["post"].get("parameters", [])
        assert not any(p["name"] == "password" and p["in"] == "query" for p in params), path


def test_symbols_cannot_reach_outside_the_price_cache(client, tmp_path, monkeypatch):
    """Security review finding: a holding symbol like ../x read parquet files outside data/prices."""
    sign_up(client)
    d = client.post("/api/me/accounts", json={"kind": "demat", "name": "B"}, headers=H).json()["id"]
    for bad in ("../_evil", "..\\x", "a/b", "....//x"):
        r = client.post("/api/me/holdings", json={"account_id": d, "kind": "demat", "symbol": bad, "units": "1"}, headers=H)
        assert r.status_code == 422, bad
    import pandas as pd
    from tracker import pricing
    (tmp_path / "prices").mkdir()
    pd.DataFrame({"Close": [424242.0]}, index=pd.to_datetime(["2026-12-18"])).to_parquet(tmp_path / "_evil.parquet")
    monkeypatch.setattr(pricing, "PRICES", tmp_path / "prices")
    assert pricing._cache_close("../_evil") is None


def test_quick_add_gets_a_category_like_imports(client):
    """Beginner review: a hand-added 'Chai' was saved with no category, shown as 'Bills' in the row and 'Other' in the plan."""
    sign_up(client)
    acc = client.post("/api/me/accounts", json={"kind": "bank", "name": "S"}, headers=H).json()
    aid = acc.get("id") or client.get("/api/me/accounts").json()[0]["id"]
    for desc in ("Chai", "UPI-SWIGGY order"):
        assert client.post("/api/me/transactions", json={"account_id": aid, "date": "2026-12-20", "amount": "-40", "description": desc},
                           headers=H).status_code == 200
    cats = {t["description"]: t["category"] for t in client.get("/api/me/transactions").json()}
    assert cats["Chai"] == "Other" and cats["UPI-SWIGGY order"] == "Food"
