"""Missing-tests pass 2: tracker routes that change or score money and had no test."""
from datetime import date

import pandas as pd

from tests.test_me_api import H, sign_up
from tests.test_me_screens import client  # noqa: F401  (fixture)


def _setup(c):
    sign_up(c)
    a = c.post("/api/me/accounts", json={"kind": "bank", "name": "Savings", "opening": "10,000"}, headers=H).json()["id"]
    for amt, d in (("-250.50", "2026-12-01"), ("-99.99", "2026-12-02")):
        c.post("/api/me/transactions", json={"account_id": a, "date": d, "amount": amt, "description": "SHOP"}, headers=H)
    return a


def test_editing_and_deleting_a_transaction_moves_net_worth_exactly(client):  # noqa: F811
    _setup(client)
    assert client.get("/api/me/home?offline=1").json()["net_worth"]["total_paise"] == 10_000_00 - 250_50 - 99_99
    t = client.get("/api/me/transactions", headers=H).json()
    first = next(x for x in t if x["amount_paise"] == -250_50)
    r = client.patch(f"/api/me/transactions/{first['id']}", json={"category": "Groceries", "note": "weekly"}, headers=H)
    assert r.status_code == 200
    assert next(x for x in client.get("/api/me/transactions", headers=H).json() if x["id"] == first["id"])["category"] == "Groceries"
    assert client.delete(f"/api/me/transactions/{first['id']}", headers=H).status_code == 200
    assert client.get("/api/me/home?offline=1").json()["net_worth"]["total_paise"] == 10_000_00 - 99_99
    assert client.delete(f"/api/me/transactions/{first['id']}", headers=H).status_code == 404      # already gone
    assert client.patch("/api/me/transactions/999999", json={"note": "x"}, headers=H).status_code == 404
    assert client.delete(f"/api/me/transactions/{t[0]['id']}").status_code in (401, 403)            # no CSRF header


def test_journal_price_is_the_first_close_on_or_after_the_day(tmp_path, monkeypatch):
    from tracker import api_money, pricing
    monkeypatch.setattr(pricing, "PRICES", tmp_path)
    idx = pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-07"])        # Thu, Fri, Mon
    pd.DataFrame({"Close": [100.0, 101.0, 104.0]}, index=idx).to_parquet(tmp_path / "ABC.NS.parquet")
    assert api_money._price_on("ABC.NS", date(2026, 12, 4)) == 101.0
    assert api_money._price_on("ABC.NS", date(2026, 12, 5)) == 104.0          # Saturday -> Monday's close
    assert api_money._price_on("ABC.NS", date(2026, 12, 8)) is None           # no close yet: not scored
    assert api_money._price_on("../ABC.NS", date(2026, 12, 4)) is None        # never outside the cache
    assert api_money._price_on("NOPE", date(2026, 12, 4)) is None


def test_stress_route_refuses_unknown_scenarios(client):  # noqa: F811
    _setup(client)
    assert client.get("/api/me/stress/1929", headers=H).status_code == 404
    r = client.get("/api/me/stress/2008?offline=1", headers=H)
    assert r.status_code == 200 and r.json()
