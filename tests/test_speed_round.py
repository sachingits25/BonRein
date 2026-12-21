"""Speed round: app start 36.7 s -> 14.1 s to first answer.

- each market's price panel is cached as one file and rebuilt when any price file changes (US: 6.9 s -> 0.2 s)
- the strategies' shared rolling checks are computed once per market, with identical weights
- the AI SDK and sklearn load only when used (~11 s of imports)
And one bug found on the way: a truncated 4-byte price file dropped the whole China market and blocked its update.
"""
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import data  # noqa: E402
import download  # noqa: E402
import strategies as S  # noqa: E402


def _prices(n=400, seed=0, start="2020-01-01"):
    idx = pd.bdate_range(start, periods=n)
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    return pd.DataFrame({"Close": close}, index=idx)


@pytest.fixture
def fake_market(tmp_path, monkeypatch):
    prices = tmp_path / "prices"
    prices.mkdir()
    for i, t in enumerate(["AAA", "BBB", "CCC"]):
        _prices(seed=i).to_parquet(prices / f"{t}.parquet")
    monkeypatch.setattr(data, "PRICES", prices)
    monkeypatch.setattr(data, "PANELS", prices / "_panels")
    monkeypatch.setattr(data, "universe", lambda mk: pd.DataFrame({"ticker": ["AAA", "BBB", "CCC"]}))
    return prices


def test_panel_cache_is_reused_and_matches_a_fresh_build(fake_market):
    first = data.close_panel("XX")
    assert (fake_market / "_panels" / "XX.parquet").exists()
    calls = []
    real = data._build_panel
    data._build_panel = lambda t: calls.append(1) or real(t)
    try:
        again = data.close_panel("XX")
    finally:
        data._build_panel = real
    assert calls == []                      # served from the cache
    pd.testing.assert_frame_equal(first, again, check_freq=False)
    pd.testing.assert_frame_equal(first, data._build_panel(["AAA", "BBB", "CCC"]).dropna(how="all"), check_freq=False)


def test_panel_cache_rebuilds_when_a_price_file_changes(fake_market):
    before = data.close_panel("XX")
    time.sleep(0.01)
    _prices(n=401, seed=9).to_parquet(fake_market / "BBB.parquet")   # a daily update adds a day
    after = data.close_panel("XX")
    assert len(after) == len(before) + 1
    assert after["BBB"].iloc[-1] == pytest.approx(_prices(n=401, seed=9)["Close"].iloc[-1])


def test_panel_cache_ignores_a_damaged_cache_file(fake_market):
    good = data.close_panel("XX")
    (fake_market / "_panels" / "XX.parquet").write_bytes(b"junk")
    pd.testing.assert_frame_equal(good, data.close_panel("XX"), check_freq=False)


def test_one_truncated_price_file_does_not_drop_the_market(fake_market):
    (fake_market / "CCC.parquet").write_bytes(b"PAR1")   # what was found for 300223.SZ: 4 bytes
    px = data.close_panel("XX")
    assert list(px.columns) == ["AAA", "BBB"]


def test_downloader_treats_a_truncated_file_as_missing(tmp_path):
    ok, bad = tmp_path / "ok.parquet", tmp_path / "bad.parquet"
    _prices().to_parquet(ok)
    bad.write_bytes(b"PAR1")
    assert download.readable(ok)
    assert not download.readable(bad)
    assert not download.readable(tmp_path / "missing.parquet")


def test_save_replaces_an_unreadable_file_instead_of_crashing(tmp_path, monkeypatch):
    monkeypatch.setattr(download, "PRICES", tmp_path)
    (tmp_path / "ZZZ.parquet").write_bytes(b"PAR1")
    new = _prices(n=50)
    download.save("ZZZ", new)
    assert len(pd.read_parquet(tmp_path / "ZZZ.parquet")) == 50


def test_strategies_give_identical_weights_with_the_shared_checks_cached():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2005-01-03", periods=2600)
    px = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.015, (2600, 40)), axis=0)), index=idx,
                      columns=[f"S{i}" for i in range(40)])
    px.iloc[:900, :10] = np.nan                       # some stocks list later
    r = data.daily_returns(px)
    from backtest import month_ends
    m = px.loc[month_ends(px)]
    for name, fn in S.STRATEGIES.items():
        cached = fn(m, r)
        fresh = fn(m.copy(), r.copy())                # new objects: nothing reused across calls
        pd.testing.assert_frame_equal(cached, fresh, obj=name)


def test_cache_never_returns_another_inputs_result():
    a = pd.DataFrame({"x": [1.0, 2.0, 3.0]})
    ra = a.pct_change()
    b = a * 2
    rb = b.pct_change().fillna(5.0)
    out_a = S._vol(a, ra, 2)
    out_b = S._vol(b, rb, 2)
    assert out_a is not out_b
    assert S._vol(a, ra, 2) is not out_b


def test_app_start_does_not_import_the_ai_sdk_or_sklearn():
    code = ("import sys; sys.path.insert(0, 'src'); import ai, ml; ai.configured();"
            "print('anthropic' in sys.modules, 'sklearn' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.stdout.split() == ["False", "False"], out.stderr[-500:]


def test_category_cache_by_digit_shape_never_changes_a_guess():
    """Bank import: rows differing only in reference numbers share one cached guess (100k rows 4.6 s -> 3.0 s)."""
    import random
    from tracker.importers.categories import CATEGORY_RULES, category_guesser, guess_category
    rng = random.Random(0)
    words = [w for ws in CATEGORY_RULES.values() for w in ws][:300] + ["upi", "neft", "ref", "order"]
    seps = [" ", "-", ".", "/", "_", "", "8", "123", "@", " 4 ", "x"]
    g = category_guesser()
    for _ in range(5000):
        d = "".join(rng.choice(words) + rng.choice(seps) for _ in range(rng.randint(1, 4)))
        d = d.upper() if rng.random() < 0.5 else d
        assert g(d) == guess_category(d), d
    assert g("SALARY 1234") == guess_category("SALARY 1234")
    assert g("INT.PD") == guess_category("INT.PD") and g("INT5PD") == guess_category("INT5PD")
