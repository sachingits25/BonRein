"""Walk-forward testing with a gap, scores against simple baselines, and the experiment log.

A fold = one test period. The model is trained only on rows whose outcome was known at least GAP_DAYS before the
test period begins, so no training outcome overlaps the test (purged walk-forward with an embargo).
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .models import Z80, AlwaysUp, Coin, Gauss, LastWeek
from .panel import HORIZONS, OUT

GAP_DAYS = 30                       # embargo between the last known training outcome and the first test day
VALIDATION = [(2014, 2015), (2016, 2017), (2018, 2019)]   # choose models here only
TRAIN_START = "2005-01-01"


@dataclass
class Fold:
    test_start: pd.Timestamp
    test_end: pd.Timestamp


def folds(periods) -> list[Fold]:
    return [Fold(pd.Timestamp(f"{a}-01-01"), pd.Timestamp(f"{b}-12-31")) for a, b in periods]


def split(train_df: pd.DataFrame, test_df: pd.DataFrame, f: Fold, h: int):
    """Training rows: outcome known before test_start − GAP_DAYS. Test rows: dates inside the fold with a known outcome."""
    tr = train_df[(train_df[f"end{h}"] < f.test_start - pd.Timedelta(days=GAP_DAYS)) & train_df[f"y{h}"].notna()
                  & (train_df["date"] >= TRAIN_START)]
    te = test_df[(test_df["date"] >= f.test_start) & (test_df["date"] <= f.test_end) & test_df[f"y{h}"].notna()]
    return tr, te


def run(train_df, test_df, periods, h, direction=None, ranges=None) -> pd.DataFrame:
    """Out-of-sample predictions for every fold: probability of a rise and 10/50/90% log-return quantiles,
    plus every baseline, so scores are always side by side."""
    out = []
    for f in folds(periods):
        tr, te = split(train_df, test_df, f, h)
        if te.empty or tr.empty:
            continue
        assert tr["end%d" % h].max() < f.test_start - pd.Timedelta(days=GAP_DAYS) <= te["date"].min()
        o = te[["date", "t", "mk", "close", "r5", f"y{h}"]].rename(columns={f"y{h}": "y"}).copy()
        o["fold"] = f.test_start.year
        for b in (AlwaysUp(), LastWeek(), Coin()):
            o[f"p_{b.name}"] = b.fit(tr, h).proba(te)
        o["call_last_week"] = (te["r5"] > 0).to_numpy()
        if direction is not None:
            o["p"] = direction().fit(tr, h).proba(te)
        g = Gauss().quantiles(te, h)
        o[["g10", "g50", "g90"]] = g
        if ranges is not None:
            q = ranges().fit(tr, h).quantiles(te, h)
            o[["q10", "q50", "q90"]] = q
        out.append(o)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


# ------------------------------------------------------------------ scores
def direction_scores(o: pd.DataFrame, col: str = "p") -> dict:
    y = (o["y"] > 0).to_numpy()
    p = o[col].to_numpy(float)
    base = o["p_always_up"].to_numpy(float)
    brier = float(np.mean((p - y) ** 2))
    from sklearn.metrics import roc_auc_score
    return {
        "n": int(len(o)), "accuracy": float(np.mean((p > 0.5) == y)), "brier": brier,
        "brier_skill_pct": float((1 - brier / np.mean((base - y) ** 2)) * 100),
        "auc": float(roc_auc_score(y, p)) if 0 < y.mean() < 1 else float("nan"),
        "up_rate": float(y.mean()),
    }


def baseline_scores(o: pd.DataFrame) -> dict:
    y = (o["y"] > 0).to_numpy()
    au = o["p_always_up"].to_numpy(float)
    return {
        "always_up": float(np.mean((au > 0.5) == y)),
        "last_week": float(np.mean(o["call_last_week"].to_numpy() == y)),
        "no_change": 0.5,   # a coin toss: "no change" says nothing about direction
        "always_up_brier": float(np.mean((au - y) ** 2)),
        "last_week_brier": float(np.mean((o["p_last_week"] - y) ** 2)),
    }


def pinball(y, q, a):
    e = y - q
    return np.maximum(a * e, (a - 1) * e)


def range_scores(o: pd.DataFrame, cols=("q10", "q50", "q90")) -> dict:
    y = o["y"].to_numpy(float)
    q = o[list(cols)].to_numpy(float)
    pin = np.mean([pinball(y, q[:, i], a).mean() for i, a in enumerate((0.1, 0.5, 0.9))])
    inside = (y >= q[:, 0]) & (y <= q[:, 2])
    simple = np.exp(y) - 1
    return {
        "coverage80": float(inside.mean()), "pinball_pct": float(pin * 100),
        "width_pct": float(np.mean(np.exp(q[:, 2]) - np.exp(q[:, 0])) * 100),
        "median_miss_pct": float(np.mean(np.abs(simple - (np.exp(q[:, 1]) - 1))) * 100),
        "no_change_miss_pct": float(np.mean(np.abs(simple)) * 100),
        "below_q10": float((y < q[:, 0]).mean()), "above_q90": float((y > q[:, 2]).mean()),
    }


def by_year(o, fn):
    return {int(k): fn(g) for k, g in o.groupby(o["date"].dt.year)}


# ------------------------------------------------------------------ experiment log
LOG = OUT / "experiments.csv"


def log_experiment(row: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    row = {"time": time.strftime("%Y-%m-%d %H:%M"), **row}
    df = pd.read_csv(LOG) if LOG.exists() else pd.DataFrame()
    df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    df.to_csv(LOG, index=False)


def summarise(o: pd.DataFrame, has_dir: bool, has_q: bool) -> dict:
    r = {"baselines": baseline_scores(o), "gauss": range_scores(o, ("g10", "g50", "g90"))}
    if has_dir:
        r["direction"] = direction_scores(o)
        r["direction_by_fold"] = {int(k): direction_scores(g)["brier_skill_pct"] for k, g in o.groupby("fold")}
    if has_q:
        r["ranges"] = range_scores(o)
        r["ranges_by_fold"] = {int(k): range_scores(g)["coverage80"] for k, g in o.groupby("fold")}
    return r


def flat(name, kind, h, summ, secs, notes="") -> dict:
    row = {"experiment": name, "kind": kind, "horizon": h, "secs": round(secs)}
    b = summ["baselines"]
    row.update({"acc_always_up": b["always_up"], "acc_last_week": b["last_week"], "brier_always_up": b["always_up_brier"]})
    if "direction" in summ:
        d = summ["direction"]
        row.update({"n": d["n"], "acc": d["accuracy"], "brier": d["brier"], "brier_skill_pct": d["brier_skill_pct"], "auc": d["auc"],
                    "skill_by_fold": json.dumps({k: round(v, 3) for k, v in summ["direction_by_fold"].items()})})
    if "ranges" in summ:
        r = summ["ranges"]
        row.update({"coverage80": r["coverage80"], "pinball_pct": r["pinball_pct"], "width_pct": r["width_pct"],
                    "median_miss_pct": r["median_miss_pct"], "no_change_miss_pct": r["no_change_miss_pct"],
                    "cov_by_fold": json.dumps({k: round(v, 3) for k, v in summ["ranges_by_fold"].items()})})
    g = summ["gauss"]
    row.update({"gauss_coverage80": g["coverage80"], "gauss_pinball_pct": g["pinball_pct"]})
    row["notes"] = notes
    return row
