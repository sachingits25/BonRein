"""Are the forecast's price ranges honest? A "90% range" should contain the real price 90% of the time.

Tests several ways of estimating how much a stock will move. Chooses on 2012-2019, checks on 2020-now.
    python src/ml_ranges.py
"""
import json

import numpy as np
import pandas as pd

from ml import OUT, load_panels

HOR = {"week": 5, "month": 21}


def collect(mk):
    px, _ = load_panels(mk)
    lr = np.log(px).diff()
    lr = lr.mask(lr.abs() > 0.5)
    v = {"ewma_fast (current)": np.sqrt((lr ** 2).ewm(alpha=0.06, min_periods=60).mean()),
         "ewma_slow": np.sqrt((lr ** 2).ewm(alpha=0.02, min_periods=60).mean()),
         "1y": np.sqrt((lr ** 2).rolling(252, min_periods=150).mean())}
    v["blend fast+1y"] = np.sqrt(0.5 * v["ewma_fast (current)"] ** 2 + 0.5 * v["1y"] ** 2)
    mk_vol = v["ewma_slow"].median(axis=1)
    v["blend 3-way"] = np.sqrt(0.4 * v["ewma_fast (current)"] ** 2 + 0.3 * v["ewma_slow"] ** 2 + 0.3 * v["1y"] ** 2)
    dates = px.index[(px.index >= "2010-01-01")][::5]
    out = []
    for hz, h in HOR.items():
        fut = lr.fillna(0).rolling(h).sum().shift(-h).where(px.notna() & px.shift(-h).notna()).loc[dates]
        for name, sig in v.items():
            z = (fut / (sig.loc[dates] * np.sqrt(h))).stack().rename("z").reset_index()
            z.columns = ["date", "t", "z"]
            z["sigma"] = (sig.loc[dates] * np.sqrt(h)).stack().reindex(pd.MultiIndex.from_frame(z[["date", "t"]])).to_numpy()
            z["hz"], z["model"], z["mk"] = hz, name, mk
            out.append(z[np.isfinite(z["z"])])
    return pd.concat(out, ignore_index=True)


def main():
    d = pd.concat([collect("US"), collect("IN")], ignore_index=True)
    dev, exam = d[(d.date >= "2012") & (d.date < "2020")], d[d.date >= "2020"]
    rep = {}
    for hz in HOR:
        rows = []
        for m in d.model.unique():
            a, b = dev[(dev.hz == hz) & (dev.model == m)], exam[(exam.hz == hz) & (exam.model == m)]
            lo, hi = a.z.quantile([.05, .95])
            # pinball loss (%): the standard score for ranges, it rewards ranges that are both narrow and right. Lower = better
            def nll(x):
                tot = 0
                for q, k in ((.05, lo), (.95, hi)):
                    e = x.z * x.sigma - k * x.sigma
                    tot += np.maximum(q * e, (q - 1) * e).mean()
                return float(tot * 100)
            rows.append({"model": m, "dev_score": nll(a), "exam_score": nll(b), "q05": lo, "q95": hi,
                         "naive_cover_exam": float((b.z.abs() < 1.645).mean()), "cover_dev": float(((a.z > lo) & (a.z < hi)).mean()),
                         "cover_exam": float(((b.z > lo) & (b.z < hi)).mean())})
        t = pd.DataFrame(rows).sort_values("dev_score")
        print(hz); print(t.round(4).to_string(index=False), flush=True)
        rep[hz] = t.to_dict("records")
    (OUT / "ranges.json").write_text(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
