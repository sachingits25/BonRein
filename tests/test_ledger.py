"""Personal-finance engine. The sample household below was totalled by hand; every figure is exact to the paisa."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from tracker import ledger as L
from tracker import vault as V


@pytest.fixture
def mem_keyring(monkeypatch):
    store = {}

    class K:
        def get_password(self, s, n): return store.get((s, n))
        def set_password(self, s, n, v): store[(s, n)] = v
        def delete_password(self, s, n): store.pop((s, n))
    monkeypatch.setattr(V, "_keyring", lambda: K())
    return store


@pytest.fixture
def v(tmp_path, mem_keyring):
    vault = V.Vault(tmp_path / "v.db")
    L.migrate(vault)
    yield vault
    vault.close()


TODAY = date.today().isoformat()
PRICES = {("demat", "RELIANCE.NS"): "1234.55", ("mf", "122639"): "78.9012"}


def pricer(kind, sym):
    p = PRICES.get((kind, sym))
    return L.Price(Decimal(p), "Delayed", "Delayed 15 min", TODAY, "test") if p else None


def household(v):
    bank = v.add_account("bank", "HDFC Savings", "HDFC", "1234", V.paise("50,000.00"))
    v.add_transactions(bank, [
        {"date": "2026-11-01", "amount_paise": V.paise("85000"), "description": "SALARY NOV", "category": "Salary"},
        {"date": "2026-11-02", "amount_paise": -V.paise("22000"), "description": "RENT", "category": "Rent"},
        {"date": "2026-11-03", "amount_paise": -V.paise("456.78"), "description": "SWIGGY", "category": "Food"},
        {"date": "2026-11-04", "amount_paise": -V.paise("649"), "description": "NETFLIX", "category": "Subscriptions"}])
    v.add_account("cash", "Wallet", opening_paise=V.paise("2500.50"))
    card = v.add_account("card", "Amazon Pay card", mask="9876")
    v.add_transactions(card, [{"date": "2026-11-05", "amount_paise": -V.paise("12345.67"), "description": "AMAZON", "category": "Shopping"}])
    demat = v.add_account("demat", "Zerodha")
    mf = v.add_account("mf", "CAMS folio")
    gold = v.add_account("gold", "SGB")
    with v.tx() as c:
        c.execute("insert into holdings(account_id, kind, symbol, name, units, cost_paise) values(?,?,?,?,?,?)",
                  (demat, "demat", "RELIANCE.NS", "Reliance Industries", "10", V.paise("11000")))
        c.execute("insert into holdings(account_id, kind, symbol, name, units, cost_paise) values(?,?,?,?,?,?)",
                  (mf, "mf", "122639", "Parag Parikh Flexi Cap Fund - Direct Growth", "123.456", V.paise("9000")))
        c.execute("insert into holdings(account_id, kind, symbol, name, units, cost_paise) values(?,?,?,?,?,?)",
                  (gold, "gold", "SGB2023", "Sovereign Gold Bond 2023", "5", V.paise("30000")))
        c.execute("insert into assets(kind, name, value_paise, as_of, rate_pct, maturity) values('fd','SBI FD',?,?,7.0,'2030-01-01')",
                  (V.paise("100000"), TODAY))
        c.execute("insert into liabilities(kind, name, outstanding_paise, rate_pct, as_of) values('loan','Home loan',?,8.5,?)",
                  (V.paise("25,00,000"), TODAY))


def test_net_worth_matches_hand_total(v):
    household(v)
    nw = L.net_worth(v, pricer)
    by = {i["name"].split(" ••")[0]: i["value_paise"] for i in nw["items"]}
    # Hand check (rupees):
    #  HDFC   50,000.00 + 85,000.00 - 22,000.00 - 456.78 - 649.00   = 1,11,894.22
    #  Wallet 2,500.50
    #  Card   -12,345.67 (owed)
    #  Reliance 10 x 1,234.55                                       = 12,345.50
    #  PPFAS 123.456 x 78.9012 = 9,740.8265472                       ->  9,740.83
    #  SGB  no price -> shown at cost                                = 30,000.00
    #  FD   1,00,000.00 entered today (no interest yet)
    #  Home loan -25,00,000.00
    #  Net worth = -22,45,864.62
    assert by["HDFC Savings"] == 11189422
    assert by["Wallet"] == 250050
    assert by["Amazon Pay card"] == -1234567
    assert by["Reliance Industries"] == 1234550
    assert by["Parag Parikh Flexi Cap Fund - Direct Growth"] == 974083
    assert by["Sovereign Gold Bond 2023"] == 3000000
    assert by["SBI FD"] == 10000000
    assert by["Home loan"] == -250000000
    assert nw["total_paise"] == -224586462
    assert V.rupees(nw["total_paise"]) == "-₹22,45,864.62"
    assert nw["assets_paise"] - (-nw["liabilities_paise"]) == nw["total_paise"]
    assert nw["invest_paise"] == 1234550 + 974083 + 3000000


def test_every_number_says_how_fresh_it_is(v):
    household(v)
    nw = L.net_worth(v, pricer)
    for i in nw["items"]:
        assert i["fresh"]["label"] in ("Live", "Delayed", "End of day", "Stale", "No data", "Your entry"), i
    sgb = next(i for i in nw["items"] if i["name"].startswith("Sovereign"))
    assert sgb["fresh"]["label"] == "No data" and sgb["unpriced"] and "cost" in sgb["fresh"]["display"]
    assert nw["worst_freshness"] == "No data" and nw["has_unpriced"]


def test_a_broken_price_feed_never_invents_a_price(v):
    household(v)
    def boom(kind, sym):
        raise RuntimeError("feed down")
    nw = L.net_worth(v, boom)
    rel = next(i for i in nw["items"] if i.get("symbol") == "RELIANCE.NS")
    assert rel["value_paise"] == V.paise("11000") and rel["fresh"]["label"] == "No data"


def test_fd_interest_quarterly():
    s = {"kind": "fd", "value_paise": 10000000, "as_of": "2025-01-01", "rate_pct": 7.0, "maturity": "2030-01-01"}
    # 365 days = 4 quarters of 91.25 days: 1,00,000 x 1.0175^4 = 1,07,185.903...
    assert L._asset_value(s, date(2026, 1, 1))[0] == 10718590
    # capped at maturity
    s2 = {**s, "maturity": "2025-01-01"}
    assert L._asset_value(s2, date(2026, 1, 1))[0] == 10000000


def test_debt_and_gold_funds_are_not_treated_as_shares():
    mk = lambda n: {"kind": "mf", "name": n}
    assert L._asset_class(mk("HDFC Liquid Fund - Growth")) == "debt"
    assert L._asset_class(mk("ICICI Prudential Gilt Fund")) == "debt"
    assert L._asset_class(mk("Nippon India Gold Savings Fund")) == "gold"
    assert L._asset_class(mk("Mirae Asset Large Cap Fund")) == "equity"


def test_since_last_looked(v):
    household(v)
    t0 = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    nw0 = L.net_worth(v, pricer)
    assert L.since_last_looked(v, nw0, t0) is None                      # first visit
    assert L.since_last_looked(v, nw0, t0 + timedelta(minutes=5)) is None  # same visit: nothing older than 30 min
    PRICES[("demat", "RELIANCE.NS")] = "1100.00"
    try:
        nw1 = L.net_worth(v, pricer)
        ch = L.since_last_looked(v, nw1, t0 + timedelta(hours=3))
    finally:
        PRICES[("demat", "RELIANCE.NS")] = "1234.55"
    # 10 x (1,100.00 - 1,234.55) = -1,345.50
    assert ch["change_paise"] == -134550 and ch["invest_change_paise"] == -134550
    assert ch["movers"][0]["name"] == "Reliance Industries" and ch["movers"][0]["change_paise"] == -134550
    # the same visit refreshes one snapshot instead of adding rows
    assert len(v.q("select id from snapshots")) == 2


def test_months_to_goal():
    # no growth: (10,00,000 - 2,00,000) / 20,000 = 40 months
    assert L.months_to_goal(100000000, 20000000, 2000000, 0) == 40
    # 12% a year (1% a month): ln((10L + 20L) / (2L + 20L)) / ln(1.01) = 31.17 -> 32 months
    assert L.months_to_goal(100000000, 20000000, 2000000, 12) == 32
    assert L.months_to_goal(100, 100, 0) == 0
    assert L.months_to_goal(100, 10, 0, 0) is None


def test_goal_impact_sentence(v):
    household(v)
    with v.tx() as c:
        c.execute("insert into goals(name, target_paise, saved_paise, monthly_paise, funded_by, return_pct) values('House',?,?,?,'investments',0)",
                  (V.paise("10,00,000"), V.paise("40,000"), V.paise("5,000")))
    nw = L.net_worth(v, pricer)
    # investments fell by 1/5th: a goal holding 40,000 of them lost 10,000 -> needs 2 more months at 5,000/month
    before = nw["invest_paise"] * 5 // 4
    g = L.goals_view(v, nw, {"invest_change_paise": nw["invest_paise"] - before})[0]
    assert g["months"] == 192                                   # (10L - 40k) / 5k
    assert g["impact"]["months"] == 2
    assert g["impact"]["sentence"] == "This fall moves your House goal later by 2 months."


def test_subscriptions_detected_and_one_offs_ignored():
    today = date(2026, 12, 20)
    t = []
    for k, d in enumerate(["2026-08-05", "2026-09-05", "2026-10-06", "2026-11-05", "2026-12-05"]):
        t.append({"date": d, "amount_paise": -64900, "description": f"NETFLIX.COM REF {1000 + k}"})
    for d in ["2025-03-01", "2026-03-02"]:
        t.append({"date": d, "amount_paise": -149900, "description": "AMAZON PRIME ANNUAL"})
    for d in ["2026-01-10", "2026-02-10", "2026-03-10", "2026-04-10"]:    # stopped in April
        t.append({"date": d, "amount_paise": -11900, "description": "SPOTIFY"})
    t += [{"date": "2026-12-01", "amount_paise": -250000, "description": "SWIGGY"},
          {"date": "2026-12-02", "amount_paise": -37500, "description": "SWIGGY"}]
    found = {s["key"]: s for s in L.detect_subscriptions(t, today)}
    assert set(found) == {"netflix", "amazon prime annual"}
    assert found["netflix"]["every"] == "monthly" and found["netflix"]["next"] == "2027-01-04"
    assert found["netflix"]["yearly_paise"] == 64900 * 12
    assert found["amazon prime annual"]["every"] == "yearly"


def test_budget_forward_plan(v):
    acc = v.add_account("bank", "Main")
    rows = []
    for m in ("2026-09", "2026-10", "2026-11"):
        rows += [{"date": f"{m}-01", "amount_paise": 9000000, "description": "SALARY", "category": "Salary"},
                 {"date": f"{m}-03", "amount_paise": -2000000, "description": "RENT", "category": "Rent"},
                 {"date": f"{m}-10", "amount_paise": -600000, "description": "SWIGGY", "category": "Food"},
                 {"date": f"{m}-12", "amount_paise": -1000000, "description": "SIP", "category": "Investment"}]
    rows += [{"date": "2026-12-01", "amount_paise": 9000000, "description": "SALARY", "category": "Salary"},
             {"date": "2026-12-03", "amount_paise": -2000000, "description": "RENT", "category": "Rent"},
             {"date": "2026-12-08", "amount_paise": -700000, "description": "SWIGGY", "category": "Food"}]
    v.add_transactions(acc, rows)
    b = L.budget_view(v, date(2026, 12, 15))
    lines = {l["category"]: l for l in b["lines"]}
    assert "Investment" not in lines and "Salary" not in lines          # moving money is not spending
    assert lines["Rent"]["usual_paise"] == 2000000 and lines["Rent"]["left_paise"] == 0
    assert lines["Food"]["usual_paise"] == 600000 and lines["Food"]["spent_paise"] == 700000 and lines["Food"]["over"]
    assert b["expected_income_paise"] == 9000000
    assert b["free_paise"] == 9000000 - 2700000                         # income - max(usual, spent)
    assert b["months_of_history"] == 3 and b["days_left"] == 16


def test_stress_replay_uses_the_real_crash():
    nw = {"items": [
        {"group": "Investments", "kind": "mf", "asset_class": "equity", "value_paise": 10000000},
        {"group": "Cash & bank", "kind": "bank", "value_paise": 10000000}]}
    r = L.stress_replay(nw, "2008")
    assert r["start"] == "2008-01-08" and r["low_date"] == "2008-10-27"
    assert r["nifty_fall_pct"] == pytest.approx(-0.5986, abs=0.0005)
    # half in Indian shares, half in cash: the portfolio fell half as much as the Nifty
    assert r["worst_pct"] == pytest.approx(-0.5986 / 2, abs=0.0005)
    # the investments alone fell as much as the Nifty: shown separately so % and title use one base
    assert r["invest_start_paise"] == 10000000 and r["invest_worst_pct"] == pytest.approx(-0.5986, abs=0.0005)
    assert r["recovered"] is not None
    r20 = L.stress_replay(nw, "2020")
    assert r20["start"] == "2020-01-14" and r20["low_date"] == "2020-03-23"
    assert r20["worst_pct"] == pytest.approx(-0.3844 / 2, abs=0.0005)
    cash_only = L.stress_replay({"items": [{"group": "Cash & bank", "kind": "bank", "value_paise": 100}]}, "2008")
    assert cash_only["worst_paise"] == 0


def test_journal_scores_you_next_to_the_model():
    prices = {("X.NS", date(2026, 1, 1)): 100.0, ("X.NS", date(2026, 1, 21)): 110.0,
              ("Y.NS", date(2026, 1, 1)): 50.0, ("Y.NS", date(2026, 1, 21)): 45.0}
    entries = [
        {"id": 1, "created": "2026-01-01", "ticker": "X.NS", "decision": "up", "model_p_up": 0.45, "horizon_days": 20},
        {"id": 2, "created": "2026-01-01", "ticker": "Y.NS", "decision": "up", "model_p_up": 0.40, "horizon_days": 20},
        {"id": 3, "created": "2026-12-10", "ticker": "X.NS", "decision": "down", "model_p_up": 0.6, "horizon_days": 20},
    ]
    s = L.score_journal(entries, lambda t, d: prices.get((t, d)), date(2026, 12, 20))
    assert s["scored"] == 2 and s["you_right"] == 1 and s["model_right"] == 1
    assert s["entries"][2]["status"] == "waiting"
    assert s["model_brier"] == pytest.approx(((0.45 - 1) ** 2 + (0.40 - 0) ** 2) / 2)
