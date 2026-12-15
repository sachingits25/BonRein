import pandas as pd
import pytest

from bonrein.ib import diligence as dd, store


def two_years() -> pd.DataFrame:
    y0 = dict(revenue=1000, cogs=600, gross_profit=400, sga=200, ebit=150, da=50, ebitda=200, interest_expense=20, net_income=100, total_assets=2000,
              current_assets=800, current_liabilities=400, retained_earnings=500, total_liabilities=1000, equity=1000, receivables=200, ppe=900,
              long_term_debt=500, total_debt=600, cash=100, cfo=150, shares=100)
    y1 = dict(revenue=1200, cogs=700, gross_profit=500, sga=220, ebit=200, da=60, ebitda=260, interest_expense=25, net_income=130, total_assets=2100,
              current_assets=900, current_liabilities=420, retained_earnings=600, total_liabilities=1000, equity=1100, receivables=230, ppe=950,
              long_term_debt=450, total_debt=550, cash=150, cfo=180, shares=100)
    return pd.DataFrame({pd.Timestamp("2023-12-31"): y0, pd.Timestamp("2024-12-31"): y1}).astype(float)


def test_altman_hand_checked():
    z = dd.altman_z(two_years(), market_cap=3000)
    exp = 1.2 * (480 / 2100) + 1.4 * (600 / 2100) + 3.3 * (200 / 2100) + 0.6 * (3000 / 1000) + 1.0 * (1200 / 2100)  # 3.36
    assert z["z"] == pytest.approx(exp) and z["zone"] == "Safe"
    z2 = dd.altman_z(two_years(), None, manufacturer=False)
    assert z2["z"] == pytest.approx(6.56 * 480 / 2100 + 3.26 * 600 / 2100 + 6.72 * 200 / 2100 + 1.05 * 1100 / 1000)


def test_piotroski_all_nine():
    p = dd.piotroski_f(two_years())
    assert p["f"] == 9 and all(p["tests"].values())
    f = two_years()
    f.loc["shares", pd.Timestamp("2024-12-31")] = 120   # dilution
    f.loc["cfo", pd.Timestamp("2024-12-31")] = 100      # CFO below net income
    assert dd.piotroski_f(f)["f"] == 7


def test_beneish_hand_checked():
    b = dd.beneish_m(two_years())
    parts = {"DSRI": (230 / 1200) / (200 / 1000), "GMI": 0.4 / (500 / 1200), "AQI": (1 - 1850 / 2100) / (1 - 1700 / 2000), "SGI": 1.2,
             "DEPI": (50 / 950) / (60 / 1010), "SGAI": (220 / 1200) / (200 / 1000), "TATA": (130 - 180) / 2100, "LVGI": (870 / 2100) / (900 / 2000)}
    for k, v in parts.items():
        assert b["parts"][k] == pytest.approx(v), k
    exp = -4.84 + 0.920 * parts["DSRI"] + 0.528 * parts["GMI"] + 0.404 * parts["AQI"] + 0.892 * parts["SGI"] + 0.115 * parts["DEPI"] \
        - 0.172 * parts["SGAI"] + 4.679 * parts["TATA"] - 0.327 * parts["LVGI"]
    assert b["m"] == pytest.approx(exp) and not b["missing"]


def test_red_flags_detect_problems():
    f = two_years()
    c = pd.Timestamp("2024-12-31")
    f.loc["receivables", c] = 320        # +60% receivables vs +20% sales
    f.loc["interest_expense", c] = 160   # cover 1.25x
    f.loc["cfo", c] = 40                 # cash conversion 0.31x
    names = {i["name"]: i["status"] for i in dd.red_flags(f, 3000)}
    assert names["Receivables vs revenue growth"] == "red" and names["Interest coverage"] == "red"
    assert names["Cash conversion (CFO ÷ net income)"] == "red"
    good = {i["name"]: i["status"] for i in dd.red_flags(two_years(), 3000)}
    assert good["Altman Z-score"] == "green" and good["Piotroski F-score"] == "green"


def test_single_year_and_missing_data():
    one = two_years().iloc[:, [1]]
    assert dd.piotroski_f(one)["f"] is None and dd.beneish_m(one)["m"] is None
    assert dd.altman_z(pd.DataFrame(), 100)["z"] is None


def test_tool_and_checklist_saved_per_deal():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    store.save("deal", {"name": "DD deal", "stage": "Due Diligence"})
    t = REGISTRY["diligence"]
    r = t.run(t.inputs({"ticker": "DEMO", "deal": "DD deal"}))
    cl = next(b for b in r.blocks if b["type"] == "checklist")
    item = cl["item"]
    item["sections"][0]["items"][0]["done"] = True
    store.save("checklist", item)
    r2 = t.run(t.inputs({"ticker": "DEMO", "deal": "DD deal"}))
    assert next(b for b in r2.blocks if b["type"] == "checklist")["sections"][0]["items"][0]["done"] is True
    assert len([c for c in store.list_items("checklist") if c["deal"] == "DD deal"]) == 1
