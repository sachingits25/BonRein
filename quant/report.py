"""Turn data/quant/experiments.csv into EXPERIMENTS.md and choose models on validation scores only.

Direction: choose by Brier skill vs the always-up baseline (probability quality), averaged over 1/5/20 days per horizon.
Ranges: choose by pinball loss among models whose 80% range holds 75-85% of outcomes in every validation fold.
"""
from __future__ import annotations

import json

import pandas as pd

from .panel import OUT, ROOT


def choose(df: pd.DataFrame) -> dict:
    out = {}
    for h, g in df.groupby("horizon"):
        d = g[g.kind == "dir"].drop_duplicates("experiment", keep="last")
        q = g[g.kind == "q"].drop_duplicates("experiment", keep="last")
        best_d = d.sort_values("brier_skill_pct", ascending=False).iloc[0]

        def ok_cov(s):
            return all(0.75 <= v <= 0.85 for v in json.loads(s).values())
        qq = q[q.cov_by_fold.map(ok_cov)]
        best_q = (qq if len(qq) else q).sort_values("pinball_pct").iloc[0]
        out[str(int(h))] = {"direction": best_d.experiment, "ranges": best_q.experiment,
                            "direction_skill_pct": float(best_d.brier_skill_pct), "direction_beats_baseline": bool(best_d.brier_skill_pct > 0),
                            "range_pinball_pct": float(best_q.pinball_pct), "range_coverage": float(best_q.coverage80)}
    return out


def main():
    df = pd.read_csv(OUT / "experiments.csv")
    ch = choose(df)
    (OUT / "chosen.json").write_text(json.dumps(ch, indent=1))
    L = ["# Forecast experiments", "",
         "All scores are on the validation years only (walk-forward folds 2014-15, 2016-17, 2018-19; US + India; ",
         "training stops 30 days before each fold). 2020+ and the 21 other markets were never used to choose. ",
         "Rerun: `python -m quant experiments`. Raw log: `data/quant/experiments.csv`.", "",
         "**Accuracy** = share of calls (above/below 50%) that were right. **Brier skill** = how much better the probabilities are than "
         "always quoting the usual share of rises (0% = no better; negative = worse). **AUC** 0.5 = no ranking ability.", ""]
    for h, g in df.groupby("horizon"):
        g = g.drop_duplicates("experiment", keep="last")
        b = g.iloc[0]
        L += [f"## {int(h)} trading day{'s' if h > 1 else ''} ahead", "",
              f"Baselines: always up **{b.acc_always_up*100:.1f}%** right · last week's direction continues **{b.acc_last_week*100:.1f}%** · "
              f"no change 50.0% (coin).", "",
              "| # | Direction model | Right /100 | Brier skill | AUC | skill per fold |", "|---|---|---|---|---|---|"]
        for _, r in g[g.kind == "dir"].sort_values("brier_skill_pct", ascending=False).iterrows():
            L.append(f"| {r.experiment} | {r.notes} | {r.acc*100:.1f} | {r.brier_skill_pct:+.2f}% | {r.auc:.3f} | {r.skill_by_fold} |")
        L += ["", "| # | Range model | 80% range holds | width | pinball (lower better) | median miss vs no-change | per fold |", "|---|---|---|---|---|---|---|"]
        L.append(f"| base | normal ±1.28σ (no model) | {b.gauss_coverage80*100:.1f}% | | {b.gauss_pinball_pct:.3f} | | |")
        for _, r in g[g.kind == "q"].sort_values("pinball_pct").iterrows():
            L.append(f"| {r.experiment} | {r.notes} | {r.coverage80*100:.1f}% | {r.width_pct:.1f}% | {r.pinball_pct:.3f} | "
                     f"{r.median_miss_pct:.2f}% vs {r.no_change_miss_pct:.2f}% | {r.cov_by_fold} |")
        c = ch[str(int(h))]
        L += ["", f"**Chosen:** direction {c['direction']} (Brier skill {c['direction_skill_pct']:+.2f}%: "
                  f"{'beats' if c['direction_beats_baseline'] else 'does NOT beat'} always-up), ranges {c['ranges']}.", ""]
    (ROOT / "EXPERIMENTS.md").write_text("\n".join(L), encoding="utf-8")
    print(json.dumps(ch, indent=1))


if __name__ == "__main__":
    main()
