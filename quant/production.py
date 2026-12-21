"""Today's forecasts for the app: `python -m quant train`.

The final test has been opened, so production models are refitted on every market (US, India and the 21 test markets)
with the exact recipes chosen on validation data. For every stock with data on its market's latest day this writes:

  data/quant/forecast_today.parquet   one row per stock: price, chance of a rise and the 10/50/90% price for 1, 5, 20 days,
                                       plus the 3 strongest reasons (signed feature contributions of the direction model)
  data/quant/forecast_meta.json       when it was trained, on what, and the model's real track record (final test)

Nothing here invents a sentence: the app builds every word from these numbers (see src/forecast_view.py).
"""
from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd

from . import evaluate as ev
from .__main__ import EXPERIMENTS, SEALED_MARKETS, chosen, dev_panel
from .panel import DEV_MARKETS, HORIZONS, OUT, cached, market_panel

# Plain words for each feature, as (when high, when low). Used for the "3 strongest reasons".
WORDS = {
    "r1": ("rose yesterday", "fell yesterday"), "r5": ("rose over the past week", "fell over the past week"),
    "r20": ("rose over the past month", "fell over the past month"), "r60": ("rose over the past 3 months", "fell over the past 3 months"),
    "r120": ("rose over the past 6 months", "fell over the past 6 months"),
    "mom12_1": ("strong rise over the past year", "weak or falling over the past year"),
    "vol20": ("swinging a lot this month", "unusually calm this month"), "vol60": ("swinging a lot lately", "calm lately"),
    "vol250": ("a jumpy stock over the year", "a steady stock over the year"),
    "vol_ratio": ("swings growing", "swings shrinking"), "ma20": ("above its 1-month average", "below its 1-month average"),
    "ma50": ("above its 2-month average", "below its 2-month average"), "ma200": ("above its 10-month average", "below its 10-month average"),
    "dd250": ("near its 1-year high", "far below its 1-year high"), "rsi14": ("many up days lately", "many down days lately"),
    "beta": ("moves more than the market", "moves less than the market"), "age": ("listed for many years", "listed only recently"),
    "updays20": ("more up days than down this month", "more down days than up this month"),
    "volsurge": ("trading volume jumped", "trading volume dried up"), "dollarvol": ("heavily traded", "thinly traded"),
    "max20": ("had a big one-day jump this month", "no big jumps this month"),
    "z1": ("rose yesterday, for this stock's usual swings", "fell yesterday, for this stock's usual swings"),
    "z5": ("strong week for this stock", "weak week for this stock"), "z20": ("strong month for this stock", "weak month for this stock"),
    "z60": ("strong quarter for this stock", "weak quarter for this stock"), "zmom": ("steady rise over the year", "steady fall over the year"),
    # these had no words, so 14% of the reasons on the card read like "idio high" or "skew60 low"
    "idio": ("moves a lot on its own news, apart from the market", "moves mostly with the market"),
    "min20": ("no sharp one-day fall this month", "had a sharp one-day fall this month"),
    "skew60": ("sudden jumps up outnumber sudden drops lately", "sudden drops outnumber sudden jumps lately"),
    "m5": ("the whole market rose over the past week", "the whole market fell over the past week"),
    "m20": ("the whole market rose over the past month", "the whole market fell over the past month"),
    "m60": ("the whole market rose over the past 3 months", "the whole market fell over the past 3 months"),
    "mvol20": ("the whole market is swinging a lot this month", "the whole market is calm this month"),
    "breadth": ("most stocks in its market are above their 10-month average",
                "most stocks in its market are below their 10-month average"),
    "dispersion": ("stocks in its market are moving very differently from each other",
                   "stocks in its market are moving together"),
    "dow": ("late in the week, Thursday or Friday", "early in the week, Monday to Wednesday"),
    "month": ("second half of the year", "first half of the year"),
}
# Words that state a direction or a fact are chosen by that fact, not by the median stock: comparing with the median
# had 2.1% of these reasons contradict the number (a stock that fell yesterday shown as "rose yesterday").
SPLIT = {**{k: 0.0 for k in ("r1", "r5", "r20", "r60", "r120", "mom12_1", "ma20", "ma50", "ma200",
                             "z1", "z5", "z20", "z60", "zmom", "m5", "m20", "m60")},
         "breadth": 0.5, "dow": 3.0, "month": 7.0}
for k in ("r5", "r20", "r60", "mom12_1", "vol20", "dd250", "volsurge", "dollarvol", "ma200", "max20"):
    hi, lo = WORDS[k]
    WORDS[f"rk_{k}"] = (hi + ", more than most stocks in its market", lo + ", more than most stocks in its market")


def _lgb_of(model):
    m = getattr(model, "inner", model)
    return m if hasattr(m, "m") and hasattr(m.m, "booster_") else None


def reasons(model, rows: pd.DataFrame, k: int = 3) -> list[list[dict]]:
    """Top-k signed contributions from the direction model's trees (SHAP values in log-odds), in plain words."""
    lg = _lgb_of(model)
    if lg is None or rows.empty:
        return [[] for _ in range(len(rows))]
    X = rows[lg.features]
    contrib = lg.m.booster_.predict(X, pred_contrib=True)[:, :-1]
    shrink = getattr(model, "k", 1.0)
    out = []
    for i in range(len(rows)):
        c = contrib[i] * shrink
        idx = np.argsort(-np.abs(c))[:k]
        items = []
        for j in idx:
            f = lg.features[j]
            v = float(X.iloc[i, j]) if pd.notna(X.iloc[i, j]) else None
            hi, lo = WORDS.get(f, (f + " high", f + " low"))
            cut = SPLIT[f] if f in SPLIT else float(np.nanmedian(X[f])) if len(X) > 30 else 0.0
            items.append({"feature": f, "value": v, "push": float(c[j]), "toward": "up" if c[j] > 0 else "down",
                          "words": "no recent data for this measure" if v is None else hi if v >= cut else lo})
        out.append(items)
    return out


def calibration(o: pd.DataFrame, bins: int = 10) -> list[dict]:
    """What the up-chance really meant on the final test: stocks split into 10 equal groups by the chance the model gave,
    with how often each group really rose. Reporting only; nothing is tuned on it (the test was already opened)."""
    o = o[["p", "y"]].dropna()
    if len(o) < bins * 500:
        return []
    g = pd.qcut(o["p"].rank(method="first"), bins, labels=False)
    out = []
    for _, d in o.groupby(g):
        out.append({"lo": float(d["p"].min()), "hi": float(d["p"].max()), "said": float(d["p"].mean()),
                    "rose": float((d["y"] > 0).mean()), "n": int(len(d))})
    return out


def _track_record() -> dict:
    f = OUT / "final_test.json"
    if not f.exists():
        return {}
    rep = json.loads(f.read_text())
    tr = {}
    for h, r in rep["horizons"].items():
        s = r["sealed_2020_2026"]
        d, b, q = s["direction"], s["baselines"], s["ranges"]
        best_rule = max(b["always_up"], b["last_week"])
        tr[h] = {"right_per_100": round(d["accuracy"] * 100, 1), "always_up_per_100": round(b["always_up"] * 100, 1),
                 "last_week_per_100": round(b["last_week"] * 100, 1), "best_rule_per_100": round(best_rule * 100, 1),
                 "beats_best_rule": d["accuracy"] > best_rule + 0.005, "brier_skill_pct": d["brier_skill_pct"],
                 "range80_holds_pct": round(q["coverage80"] * 100, 1), "median_miss_pct": q["median_miss_pct"],
                 "no_change_miss_pct": q["no_change_miss_pct"], "n": d.get("n"),
                 "markets": len(s.get("by_market", {})), "period": "2020-2026", "kind": "sealed final test"}
        f = OUT / f"final_h{h}.parquet"
        if f.exists():
            tr[h]["calibration"] = calibration(pd.read_parquet(f, columns=["p", "y"]))
    return tr


def refresh_meta() -> None:
    """Rewrite the track record in forecast_meta.json without retraining (`python -m quant meta`)."""
    f = OUT / "forecast_meta.json"
    meta = json.loads(f.read_text())
    meta["track_record"] = _track_record()
    f.write_text(json.dumps(meta, indent=1))
    for h, r in meta["track_record"].items():
        print(h, [(round(c["said"] * 100), round(c["rose"] * 100)) for c in r.get("calibration", [])])


def train():
    t0 = time.time()
    ch = chosen()
    allp = pd.concat([dev_panel(), cached("sealed", SEALED_MARKETS)], ignore_index=True)
    allp = allp[allp["date"] >= ev.TRAIN_START]
    print(f"[train] {len(allp):,} rows, {allp['t'].nunique():,} stocks, {allp['mk'].nunique()} markets", flush=True)

    today = []
    for mk in DEV_MARKETS + SEALED_MARKETS:
        try:
            p = market_panel(mk, latest_only=True)
        except Exception as e:  # a market with no cached prices is skipped, never invented
            print(f"[train] {mk}: skipped ({e})", flush=True)
            continue
        if len(p):
            today.append(p)
    now = pd.concat(today, ignore_index=True)
    now["t"] = now["t"].astype(str)
    print(f"[train] scoring {len(now):,} stocks as of their latest day", flush=True)

    out = now[["t", "mk", "date", "close", "sigma"]].copy()
    for h in HORIZONS:
        c = ch[str(h)]
        tr = allp[allp[f"y{h}"].notna()]
        d = EXPERIMENTS[c["direction"]][1]().fit(tr, h)
        q = EXPERIMENTS[c["ranges"]][1]().fit(tr, h)
        base = float((tr[f"y{h}"] > 0).mean())
        out[f"p{h}"] = d.proba(now)
        out[f"base{h}"] = base
        qs = q.quantiles(now, h)
        for i, a in enumerate((10, 50, 90)):
            out[f"q{a}_{h}"] = qs[:, i]                 # log return
        out[f"why{h}"] = [json.dumps(r) for r in reasons(d, now)]
        print(f"[train] h={h} done ({time.time() - t0:.0f}s)", flush=True)
    out.to_parquet(OUT / "forecast_today.parquet")
    meta = {"trained": time.strftime("%Y-%m-%d %H:%M"), "rows": int(len(allp)), "markets": sorted(allp["mk"].unique().tolist()),
            "chosen": ch, "track_record": _track_record(), "stocks": int(len(out)),
            "latest_day": {mk: str(g["date"].max())[:10] for mk, g in out.groupby("mk")}}
    (OUT / "forecast_meta.json").write_text(json.dumps(meta, indent=1))
    print(f"[train] wrote {len(out):,} forecasts in {time.time() - t0:.0f}s", flush=True)
