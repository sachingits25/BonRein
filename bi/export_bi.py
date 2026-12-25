r"""Export Bonrein's market data as clean tables for Power BI, Tableau or Excel.

Run:  .venv\Scripts\python bi\export_bi.py
Writes bi/data/*.csv (git-ignored; about 60 MB). Then follow bi/POWERBI_GUIDE.md.

Tables (a star schema: one fact table per question, joined to the dimensions by ticker or market):
  dim_company.csv        one row per company: name, market, sector, industry, valuation ratios
  dim_market.csv         one row per market: country, currency, benchmark index
  fact_monthly.csv       month-end close and monthly return for every company, full history
  fact_daily_1y.csv      daily close and return for the last 252 trading days
  fact_forecast.csv      today's model forecast: chance of a rise and 80% price range at 1, 5, 20 days
  fact_model_test.csv    how the forecast model did on its sealed test (so the dashboard can show it honestly)
"""
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from markets import MARKETS, market_of  # noqa: E402

DATA = ROOT / "data"
OUT = Path(__file__).resolve().parent / "data"


def companies() -> pd.DataFrame:
    meta = json.loads((DATA / "meta.json").read_text(encoding="utf-8"))
    rows = []
    for t, m in meta.items():
        rows.append({
            "ticker": t, "name": m.get("longName") or t, "market": market_of(t),
            "country": m.get("country"), "city": m.get("city"), "sector": m.get("sector") or "Unknown",
            "industry": m.get("industry") or "Unknown", "currency": m.get("currency"),
            "market_cap_local": m.get("marketCap"), "pe_trailing": m.get("trailingPE"), "pe_forward": m.get("forwardPE"),
            "price_to_book": m.get("priceToBook"), "dividend_yield_pct": m.get("dividendYield"),
            "roe": m.get("returnOnEquity"), "profit_margin": m.get("profitMargins"),
            "debt_to_equity": m.get("debtToEquity"), "beta": m.get("beta"), "employees": m.get("fullTimeEmployees"),
            "revenue_growth": m.get("revenueGrowth"), "high_52w": m.get("fiftyTwoWeekHigh"), "low_52w": m.get("fiftyTwoWeekLow"),
        })
    df = pd.DataFrame(rows)
    # absurd ratios (negative-equity P/B of 5,000 and so on) would wreck averages in a dashboard: blank them
    for col, lo, hi in (("pe_trailing", 0, 500), ("pe_forward", 0, 500), ("price_to_book", 0, 200), ("debt_to_equity", 0, 2000)):
        df.loc[(df[col] < lo) | (df[col] > hi), col] = np.nan
    return df


def markets() -> pd.DataFrame:
    return pd.DataFrame([{"market": k, "country": m["name"], "currency": m["currency"], "benchmark": m["index_name"]
                          if "index_name" in m else m["index"], "benchmark_ticker": m["index"]} for k, m in MARKETS.items()])


def prices(tickers):
    monthly, daily = [], []
    for i, t in enumerate(tickers):
        f = DATA / "prices" / f"{t}.parquet"
        if not f.exists():
            continue
        p = pd.read_parquet(f, columns=["Close", "Volume"]).dropna(subset=["Close"])
        if len(p) < 30:
            continue
        p.index = pd.to_datetime(p.index)
        m = p.resample("ME").agg({"Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
        m["monthly_return"] = m["Close"].pct_change()
        m = m[m["monthly_return"].abs() < 3]  # drops split/data glitches (a 300% month is almost always bad data)
        m["ticker"] = t
        monthly.append(m.reset_index().rename(columns={"Date": "month_end", "Close": "close", "Volume": "volume"}))
        d = p.iloc[-253:].copy()
        d["daily_return"] = d["Close"].pct_change()
        d["ticker"] = t
        daily.append(d.iloc[1:].reset_index().rename(columns={"Date": "date", "Close": "close", "Volume": "volume"}))
        if i % 250 == 0:
            print(f"  prices {i}/{len(tickers)}", flush=True)
    mo = pd.concat(monthly, ignore_index=True)[["ticker", "month_end", "close", "monthly_return", "volume"]]
    da = pd.concat(daily, ignore_index=True)[["ticker", "date", "close", "daily_return", "volume"]]
    return mo, da


def forecasts() -> pd.DataFrame:
    f = pd.read_parquet(DATA / "quant" / "forecast_today.parquet")
    out = f[["t", "mk", "date", "close"]].rename(columns={"t": "ticker", "mk": "market", "date": "as_of"})
    for h in (1, 5, 20):
        out[f"chance_up_{h}d"] = f[f"p{h}"]
        out[f"usual_chance_up_{h}d"] = f[f"base{h}"]
        for q, name in ((10, "low"), (50, "mid"), (90, "high")):
            out[f"price_{name}_{h}d"] = f["close"] * np.exp(f[f"q{q}_{h}"])
    return out


def model_test() -> pd.DataFrame:
    """The sealed final test (21 unseen markets, 2020-2026), one row per horizon."""
    rep = json.loads((DATA / "quant" / "final_test.json").read_text(encoding="utf-8"))
    rows = []
    for h, r in rep["horizons"].items():
        s = r["sealed_2020_2026"]
        d, b = s["direction"], s["baselines"]
        rng = s.get("ranges") or {}
        rows.append({"horizon_days": int(h), "predictions": d["n"], "direction_accuracy": d["accuracy"],
                     "always_up_accuracy": b["always_up"], "last_week_accuracy": b["last_week"],
                     "brier_skill_pct": d["brier_skill_pct"], "auc": d["auc"],
                     "range80_coverage": rng.get("coverage80"), "median_miss_pct": rng.get("median_miss_pct"),
                     "no_change_miss_pct": rng.get("no_change_miss_pct")})
    return pd.DataFrame(rows)


def main():
    OUT.mkdir(exist_ok=True)
    comp = companies()
    comp.to_csv(OUT / "dim_company.csv", index=False)
    markets().to_csv(OUT / "dim_market.csv", index=False)
    print(f"  {len(comp)} companies", flush=True)
    mo, da = prices(comp["ticker"].tolist())
    mo.to_csv(OUT / "fact_monthly.csv", index=False, date_format="%Y-%m-%d")
    da.to_csv(OUT / "fact_daily_1y.csv", index=False, date_format="%Y-%m-%d")
    forecasts().to_csv(OUT / "fact_forecast.csv", index=False, date_format="%Y-%m-%d")
    model_test().to_csv(OUT / "fact_model_test.csv", index=False)
    for f in sorted(OUT.glob("*.csv")):
        print(f"  {f.name:22s} {sum(1 for _ in open(f, encoding='utf-8')) - 1:>9,} rows  {f.stat().st_size / 1e6:6.1f} MB")
    print("Done. Open Power BI Desktop and follow bi/POWERBI_GUIDE.md")


if __name__ == "__main__":
    main()
