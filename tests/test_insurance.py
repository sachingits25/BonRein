"""Insurance policies: due dates roll forward, yearly premium, cover facts, budget and net-worth effects, routes locked."""
from datetime import date, timedelta

from tracker import insurance as I
from tests.test_me_api import H, sign_up
from tests.test_me_screens import client  # noqa: F401  (fixture)


def pol(**k):
    base = {"id": 1, "kind": "term", "name": "Term", "insurer": None, "cover_paise": 1_00_00_000_00, "premium_paise": 12_000_00,
            "every": "year", "next_due": "2026-03-10", "ends": None, "value_paise": None}
    return {**base, **k}


def test_due_date_rolls_forward_past_unupdated_payments():
    assert I.next_due(pol(), date(2026, 3, 10)) == date(2026, 3, 10)
    assert I.next_due(pol(), date(2026, 3, 11)) == date(2027, 3, 10)
    assert I.next_due(pol(every="quarter", next_due="2026-01-31"), date(2026, 2, 1)) == date(2026, 4, 30)
    assert I.next_due(pol(every="month", next_due="2026-01-31"), date(2026, 2, 15)) == date(2026, 2, 28)
    assert I.next_due(pol(every="single"), date(2026, 1, 1)) is None
    assert I.next_due(pol(ends="2026-12-31"), date(2026, 4, 1)) is None          # next would be after the policy ends


def test_yearly_premium_and_cover_totals():
    ps = [pol(), pol(id=2, kind="health", cover_paise=10_00_000_00, premium_paise=2_000_00, every="month", next_due="2026-01-05"),
          pol(id=3, kind="vehicle", cover_paise=5_00_000_00, premium_paise=9_000_00, ends="2025-01-01", next_due="2024-06-01")]
    v = I.view(ps, yearly_income_paise=12_00_000_00, today=date(2026, 3, 1))
    assert v["yearly_premium_paise"] == 12_000_00 + 24_000_00            # ended vehicle policy left out
    assert v["life_cover_paise"] == 1_00_00_000_00 and v["health_cover_paise"] == 10_00_000_00
    assert v["facts"][0].startswith("Your life cover is 8.3 times")
    assert "3.0% of that income" in v["facts"][1]
    assert [(r["name"], r["due"]) for r in v["due_soon"]] == [("Term", "2026-03-05"), ("Term", "2026-03-10")]
    assert v["policies"][-1]["ended"] is True
    assert not any("buy" in f.lower() or "sell" in f.lower() for f in v["facts"])


def test_budget_premiums_skip_monthly_ones():
    ps = [pol(next_due="2026-03-20"), pol(id=2, name="Health", every="month", next_due="2026-03-05")]
    due = I.due_between(ps, date(2026, 3, 1), date(2026, 3, 31))
    assert due == [{"name": "Term", "date": "2026-03-20", "amount_paise": 12_000_00}]


def test_routes_locked_validated_and_counted(client):  # noqa: F811
    assert client.get("/api/me/policies").status_code == 401
    assert client.post("/api/me/policies", json={"kind": "term", "name": "x", "cover": "1", "premium": "1"}, headers=H).status_code == 401
    sign_up(client)
    body = {"kind": "life", "name": "LIC Jeevan", "insurer": "LIC", "cover": "5,00,000", "premium": "24000",
            "every": "year", "next_due": (date.today() + timedelta(days=200)).isoformat(), "value": "1,20,000.50"}
    assert client.post("/api/me/policies", json=body).status_code == 403                    # CSRF header required
    assert client.post("/api/me/policies", json={**body, "next_due": None}, headers=H).status_code == 400
    assert client.post("/api/me/policies", json={**body, "kind": "crypto"}, headers=H).status_code == 422
    assert client.post("/api/me/policies", json=body, headers=H).status_code == 200
    v = client.get("/api/me/policies").json()
    assert v["life_cover_paise"] == 5_00_000_00 and v["yearly_premium_paise"] == 24_000_00
    home = client.get("/api/me/home?offline=1").json()
    items = home["net_worth"]["items"]
    assert any(i["name"] == "LIC Jeevan (cash value)" and i["value_paise"] == 1_20_000_50 for i in items)
    pid = v["policies"][0]["id"]
    assert client.delete(f"/api/me/policies/{pid}", headers=H).status_code == 200
    assert client.get("/api/me/policies").json()["policies"] == []



def test_income_is_annualised_from_full_months_only(tmp_path):
    from tracker import api_money
    from tracker.vault import Vault
    v = Vault(tmp_path / "v.db", key=b"k" * 32)
    with v.tx() as c:
        c.execute("insert into accounts(kind, name) values('bank','A')")
        rows = [("2026-06-20", 50_000_00, "Salary")]                       # partial first month: ignored
        rows += [(f"2026-{m:02d}-01", 1_00_000_00, "Salary") for m in range(7, 12)]   # Jul-Nov: 5 full months
        rows += [("2026-12-01", 1_00_000_00, "Salary"), ("2026-08-15", -20_000_00, "Food")]
        for i, (d, a, cat) in enumerate(rows):
            c.execute("insert into transactions(account_id, date, amount_paise, category, fingerprint) values(1,?,?,?,?)", (d, a, cat, str(i)))
    assert api_money._yearly_income(v, date(2026, 12, 21)) == 12_00_000_00     # 5 x 1 lakh, scaled to 12 months
    assert api_money._yearly_income(v, date(2026, 9, 10)) == 0                 # only Jul + Aug full: too little to say
    v.close()
