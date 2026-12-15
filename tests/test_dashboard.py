from bonrein.ib import store


def test_dashboard_offline_demo():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["dashboard"]
    r = t.run(t.inputs({"watchlist": "DEMO, DEMO-A, DEMOIN.NS", "sector_market": "US"}))
    assert r.tables[0].name == "Watchlist" and len(r.tables[0].df) == 3
    assert any(b["type"] == "tiles" for b in r.blocks)
    assert store.list_items("watchlist")[-1]["tickers"] == ["DEMO", "DEMO-A", "DEMOIN.NS"]
    assert t.prefill({})["watchlist"] == ["DEMO", "DEMO-A", "DEMOIN.NS"]
    assert r.to_excel()
