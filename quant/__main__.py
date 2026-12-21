"""Forecast model command line.

    python -m quant panel                 build the modelling tables (dev = US + India, sealed = the 21 other markets)
    python -m quant experiments [E01 ..]  run logged experiments on the validation years (2014-2019) only
    python -m quant walkforward           one command: rerun the chosen models' walk-forward test with a gap, vs baselines
    python -m quant final                 open the sealed final test ONCE (21 untouched markets, 2020-2026)
    python -m quant train                 fit the chosen models on all data and write today's forecasts for the app
"""
from __future__ import annotations

import json
import sys
import time
from functools import partial

import numpy as np
import pandas as pd

from . import evaluate as ev
from . import models as M
from .panel import DEV_MARKETS, HORIZONS, OUT, cached

SEALED_MARKETS = ("JP", "KR", "CN", "HK", "TW", "GB", "DE", "FR", "NL", "CH", "IT", "ES", "SE", "CA", "BR", "MX", "AU", "SG", "SA", "ZA", "ID")
FINAL_PERIODS = [(y, y) for y in range(2020, 2027)]
LOCK = OUT / "FINAL_TEST_OPENED.json"

# name -> (kind, factory, notes)
EXPERIMENTS = {
    "E01": ("dir", partial(M.Logistic, "core"), "logistic regression, price/volume features (scaler fitted on training rows only)"),
    "E02": ("dir", partial(M.LGB, "core"), "LightGBM, price/volume features"),
    "E03": ("dir", partial(M.LGB, "core+ranks"), "LightGBM + same-day cross-sectional ranks"),
    "E04": ("dir", partial(M.LGB, "core+ranks+market"), "+ market context (trend, volatility, breadth, dispersion)"),
    "E05": ("dir", partial(M.LGB, "core+ranks+market+cal"), "+ day of week and month"),
    "E06": ("dir", partial(M.LGB, "zonly"), "volatility-scaled features only (should travel across markets)"),
    "E07": ("dir", partial(M.LGB, "small"), "8 classic signals"),
    "E08": ("dir", partial(M.LGB, "core+ranks", num_leaves=127, min_child_samples=1000), "bigger trees"),
    "E09": ("dir", partial(M.LGB, "core+ranks", num_leaves=7), "very shallow trees"),
    "E10": ("dir", lambda: M.Blend(M.Logistic("core+ranks"), M.LGB("core+ranks")), "average of logistic and LightGBM"),
    "E11": ("dir", partial(M.Logistic, "core+ranks+market"), "logistic with ranks and market context"),
    "E18": ("dir", partial(M.Relative, "core+ranks"), "beat-the-market model mapped onto the usual chance of a rise"),
    "E19": ("dir", lambda: M.Shrunk(M.LGB("core+ranks")), "E03 pulled toward the base rate by a fitted amount"),
    "E20": ("dir", partial(M.Relative, "zonly"), "beat-the-market model on volatility-scaled features"),
    "E12": ("q", partial(M.EmpiricalZ, None), "range: training quantiles of return/volatility (all history)"),
    "E13": ("q", partial(M.EmpiricalZ, 3), "range: same, last 3 years of training only"),
    "E14": ("q", partial(M.LGBQuantile, "zonly", False), "range: LightGBM quantile regression, no conformal step"),
    "E15": ("q", partial(M.LGBQuantile, "zonly", True), "range: LightGBM quantiles + conformal widening (CQR)"),
    "E16": ("q", partial(M.LGBQuantile, "core+ranks+market", True), "range: CQR with market context"),
    "E17": ("q", partial(M.LGBQuantile, "small", True), "range: CQR on 8 classic signals"),
}


def dev_panel():
    return cached("dev", DEV_MARKETS)


def cmd_panel():
    t0 = time.time()
    d = dev_panel()
    print(f"dev: {len(d):,} rows, {d['t'].nunique()} stocks, {time.time() - t0:.0f}s")
    s = cached("sealed", SEALED_MARKETS)
    print(f"sealed: {len(s):,} rows, {s['t'].nunique()} stocks in {s['mk'].nunique()} markets (outcomes not looked at)")


def cmd_experiments(names):
    df = dev_panel()
    df = df[df["date"] < "2020-01-01"]   # the validation years end in 2019; later data is never loaded here
    for name in names or list(EXPERIMENTS):
        kind, make, notes = EXPERIMENTS[name]
        for h in HORIZONS:
            t0 = time.time()
            o = ev.run(df, df, ev.VALIDATION, h, direction=make if kind == "dir" else None, ranges=make if kind == "q" else None)
            if o.empty:
                print(f"{name} h={h}: no validation rows", flush=True)
                continue
            s = ev.summarise(o, kind == "dir", kind == "q")
            row = ev.flat(name, kind, h, s, time.time() - t0, notes)
            ev.log_experiment(row)
            show = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items() if k not in ("notes",)}
            print(json.dumps(show), flush=True)


def chosen():
    return json.loads((OUT / "chosen.json").read_text())


def cmd_walkforward():
    """Rerun the chosen models on the validation folds, and on US/India 2020-2026 as a later walk-forward check."""
    df = dev_panel()
    ch = chosen()
    report = {"gap_days": ev.GAP_DAYS, "chosen": ch, "horizons": {}}
    periods = ev.VALIDATION + [(y, y) for y in range(2020, 2027)]
    for h in HORIZONS:
        c = ch[str(h)]
        o = ev.run(df, df, periods, h, direction=EXPERIMENTS[c["direction"]][1], ranges=EXPERIMENTS[c["ranges"]][1])
        o.to_parquet(OUT / f"wf_dev_h{h}.parquet")
        rep = {}
        for part, g in (("validation_2014_2019", o[o["date"] < "2020"]), ("us_india_2020_2026", o[o["date"] >= "2020"])):
            if len(g):
                rep[part] = ev.summarise(g, True, True)
        report["horizons"][str(h)] = rep
        _print_h(h, rep)
    (OUT / "walkforward.json").write_text(json.dumps(report, indent=1, default=float))


def _print_h(h, rep):
    for part, s in rep.items():
        d, b, r = s["direction"], s["baselines"], s["ranges"]
        print(f"h={h:>2} {part:22} right {d['accuracy']*100:5.1f}/100  always-up {b['always_up']*100:5.1f}  last-week {b['last_week']*100:5.1f}  "
              f"Brier skill {d['brier_skill_pct']:+.2f}%  AUC {d['auc']:.3f} | 80% range holds {r['coverage80']*100:.1f}%  "
              f"median miss {r['median_miss_pct']:.2f}% vs no-change {r['no_change_miss_pct']:.2f}%", flush=True)


def cmd_final():
    """Open the sealed test once. Results are saved after every horizon, so a crash
    part-way can be resumed, but only with the exact models that were locked in."""
    final = OUT / "final_test.json"
    ch = chosen()
    if LOCK.exists():
        lock = json.loads(LOCK.read_text())
        report = json.loads(final.read_text()) if final.exists() else None
        if report and len(report["horizons"]) == len(HORIZONS):
            print(f"The final test was already opened on {lock['opened']}. Results (not recomputed):")
            for h, r in report["horizons"].items():
                _print_h(int(h), r)
            return
        if lock["chosen"] != ch:
            sys.exit("The final test was opened with different models; it cannot be rerun with new ones.")
        print(f"Resuming the final test opened on {lock['opened']} (same models).")
    else:
        LOCK.write_text(json.dumps({"opened": time.strftime("%Y-%m-%d %H:%M"), "chosen": ch}))
        report = None
    report = report or {"chosen": ch, "train_markets": list(DEV_MARKETS), "test_markets": list(SEALED_MARKETS),
                        "gap_days": ev.GAP_DAYS, "horizons": {}}
    dev, sealed = dev_panel(), cached("sealed", SEALED_MARKETS)
    for h in HORIZONS:
        if str(h) in report["horizons"]:
            continue
        c = ch[str(h)]
        o = ev.run(dev, sealed, FINAL_PERIODS, h, direction=EXPERIMENTS[c["direction"]][1], ranges=EXPERIMENTS[c["ranges"]][1])
        o.to_parquet(OUT / f"final_h{h}.parquet")
        rep = {"sealed_2020_2026": ev.summarise(o, True, True)}
        rep["sealed_2020_2026"]["by_market"] = {mk: {"n": int(len(g)), "acc": ev.direction_scores(g)["accuracy"],
                                                     "always_up": ev.baseline_scores(g)["always_up"],
                                                     "coverage80": ev.range_scores(g)["coverage80"]} for mk, g in o.groupby("mk")}
        report["horizons"][str(h)] = rep
        final.write_text(json.dumps(report, indent=1, default=float))
        _print_h(h, rep)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "walkforward"
    if cmd == "panel":
        cmd_panel()
    elif cmd == "experiments":
        cmd_experiments(sys.argv[2:])
    elif cmd == "walkforward":
        cmd_walkforward()
    elif cmd == "meta":
        from .production import refresh_meta
        refresh_meta()
    elif cmd == "final":
        cmd_final()
    elif cmd == "train":
        from .production import train
        train()
    else:
        print(__doc__)
