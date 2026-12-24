# Forecast experiments

All scores are on the validation years only (walk-forward folds 2014-15, 2016-17, 2018-19; US + India; 
training stops 30 days before each fold). 2020+ and the 21 other markets were never used to choose. 
Rerun: `python -m quant experiments`. Raw log: `data/quant/experiments.csv`.

**Accuracy** = share of calls (above/below 50%) that were right. **Brier skill** = how much better the probabilities are than always quoting the usual share of rises (0% = no better; negative = worse). **AUC** 0.5 = no ranking ability.

## 1 trading day ahead

Baselines: always up **52.3%** right · last week's direction continues **49.6%** · no change 50.0% (coin).

| # | Direction model | Right /100 | Brier skill | AUC | skill per fold |
|---|---|---|---|---|---|
| E08 | bigger trees | 52.0 | +0.32% | 0.528 | {"2014": 0.493, "2016": 0.391, "2018": 0.096} |
| E09 | very shallow trees | 52.1 | +0.31% | 0.528 | {"2014": 0.48, "2016": 0.382, "2018": 0.089} |
| E03 | LightGBM + same-day cross-sectional ranks | 52.0 | +0.26% | 0.528 | {"2014": 0.38, "2016": 0.353, "2018": 0.07} |
| E10 | average of logistic and LightGBM | 52.2 | +0.25% | 0.529 | {"2014": 0.337, "2016": 0.372, "2018": 0.065} |
| E19 | E03 pulled toward the base rate by a fitted amount | 52.2 | +0.24% | 0.530 | {"2014": 0.257, "2016": 0.289, "2018": 0.169} |
| E06 | volatility-scaled features only (should travel across markets) | 51.9 | +0.23% | 0.526 | {"2014": 0.314, "2016": 0.383, "2018": 0.011} |
| E02 | LightGBM, price/volume features | 52.0 | +0.22% | 0.526 | {"2014": 0.364, "2016": 0.27, "2018": 0.026} |
| E01 | logistic regression, price/volume features (scaler fitted on training rows only) | 51.9 | +0.10% | 0.525 | {"2014": 0.196, "2016": 0.177, "2018": -0.058} |
| E11 | logistic with ranks and market context | 51.9 | +0.09% | 0.525 | {"2014": 0.172, "2016": 0.186, "2018": -0.09} |
| E05 | + day of week and month | 51.9 | +0.08% | 0.526 | {"2014": 0.276, "2016": 0.066, "2018": -0.084} |
| E18 | beat-the-market model mapped onto the usual chance of a rise | 52.3 | +0.06% | 0.530 | {"2014": 0.094, "2016": -0.025, "2018": 0.1} |
| E20 | beat-the-market model on volatility-scaled features | 52.2 | +0.04% | 0.529 | {"2014": 0.092, "2016": -0.024, "2018": 0.052} |
| E04 | + market context (trend, volatility, breadth, dispersion) | 51.7 | +0.01% | 0.523 | {"2014": 0.046, "2016": 0.084, "2018": -0.103} |
| E07 | 8 classic signals | 51.5 | -0.01% | 0.519 | {"2014": 0.083, "2016": 0.034, "2018": -0.149} |

| # | Range model | 80% range holds | width | pinball (lower better) | median miss vs no-change | per fold |
|---|---|---|---|---|---|---|
| base | normal ±1.28σ (no model) | 84.3% | | 0.445 | | |
| E14 | range: LightGBM quantile regression, no conformal step | 80.1% | 4.1% | 0.439 | 1.33% vs 1.33% | {"2014": 0.794, "2016": 0.807, "2018": 0.801} |
| E15 | range: LightGBM quantiles + conformal widening (CQR) | 79.9% | 4.1% | 0.439 | 1.33% vs 1.33% | {"2014": 0.795, "2016": 0.809, "2018": 0.795} |
| E16 | range: CQR with market context | 80.0% | 4.1% | 0.440 | 1.33% vs 1.33% | {"2014": 0.796, "2016": 0.817, "2018": 0.788} |
| E17 | range: CQR on 8 classic signals | 79.7% | 4.1% | 0.441 | 1.33% vs 1.33% | {"2014": 0.79, "2016": 0.814, "2018": 0.786} |
| E12 | range: training quantiles of return/volatility (all history) | 80.1% | 4.2% | 0.442 | 1.33% vs 1.33% | {"2014": 0.793, "2016": 0.82, "2018": 0.79} |
| E13 | range: same, last 3 years of training only | 80.0% | 4.2% | 0.442 | 1.33% vs 1.33% | {"2014": 0.792, "2016": 0.823, "2018": 0.784} |

**Chosen:** direction E08 (Brier skill +0.32%: beats always-up), ranges E14.

## 5 trading days ahead

Baselines: always up **53.5%** right · last week's direction continues **49.6%** · no change 50.0% (coin).

| # | Direction model | Right /100 | Brier skill | AUC | skill per fold |
|---|---|---|---|---|---|
| E19 | E03 pulled toward the base rate by a fitted amount | 54.0 | +0.15% | 0.535 | {"2014": 0.0, "2016": 0.279, "2018": 0.158} |
| E18 | beat-the-market model mapped onto the usual chance of a rise | 53.8 | +0.08% | 0.534 | {"2014": 0.108, "2016": -0.001, "2018": 0.141} |
| E20 | beat-the-market model on volatility-scaled features | 53.9 | +0.08% | 0.534 | {"2014": 0.123, "2016": -0.011, "2018": 0.135} |
| E03 | LightGBM + same-day cross-sectional ranks | 53.5 | -0.04% | 0.525 | {"2014": 0.119, "2016": 0.273, "2018": -0.491} |
| E08 | bigger trees | 53.5 | -0.06% | 0.525 | {"2014": 0.158, "2016": 0.245, "2018": -0.539} |
| E10 | average of logistic and LightGBM | 53.6 | -0.07% | 0.523 | {"2014": 0.094, "2016": 0.266, "2018": -0.538} |
| E09 | very shallow trees | 53.5 | -0.09% | 0.522 | {"2014": 0.035, "2016": 0.253, "2018": -0.529} |
| E06 | volatility-scaled features only (should travel across markets) | 53.6 | -0.09% | 0.524 | {"2014": 0.048, "2016": 0.351, "2018": -0.634} |
| E02 | LightGBM, price/volume features | 53.4 | -0.14% | 0.520 | {"2014": 0.041, "2016": 0.092, "2018": -0.536} |
| E07 | 8 classic signals | 53.4 | -0.18% | 0.517 | {"2014": -0.026, "2016": 0.085, "2018": -0.586} |
| E01 | logistic regression, price/volume features (scaler fitted on training rows only) | 53.5 | -0.20% | 0.517 | {"2014": -0.023, "2016": 0.081, "2018": -0.622} |
| E04 | + market context (trend, volatility, breadth, dispersion) | 53.4 | -0.33% | 0.517 | {"2014": -0.51, "2016": 0.046, "2018": -0.515} |
| E11 | logistic with ranks and market context | 53.5 | -0.34% | 0.517 | {"2014": -0.375, "2016": 0.051, "2018": -0.677} |
| E05 | + day of week and month | 53.5 | -0.38% | 0.516 | {"2014": -0.581, "2016": -0.033, "2018": -0.531} |

| # | Range model | 80% range holds | width | pinball (lower better) | median miss vs no-change | per fold |
|---|---|---|---|---|---|---|
| base | normal ±1.28σ (no model) | 82.8% | | 1.024 | | |
| E14 | range: LightGBM quantile regression, no conformal step | 79.1% | 9.5% | 1.015 | 3.10% vs 3.11% | {"2014": 0.787, "2016": 0.802, "2018": 0.784} |
| E15 | range: LightGBM quantiles + conformal widening (CQR) | 79.7% | 9.6% | 1.015 | 3.10% vs 3.11% | {"2014": 0.799, "2016": 0.812, "2018": 0.782} |
| E17 | range: CQR on 8 classic signals | 79.7% | 9.7% | 1.019 | 3.10% vs 3.11% | {"2014": 0.798, "2016": 0.818, "2018": 0.777} |
| E12 | range: training quantiles of return/volatility (all history) | 79.6% | 9.7% | 1.020 | 3.10% vs 3.11% | {"2014": 0.79, "2016": 0.816, "2018": 0.782} |
| E13 | range: same, last 3 years of training only | 79.8% | 9.7% | 1.020 | 3.10% vs 3.11% | {"2014": 0.794, "2016": 0.824, "2018": 0.776} |
| E16 | range: CQR with market context | 80.0% | 9.8% | 1.025 | 3.14% vs 3.11% | {"2014": 0.804, "2016": 0.825, "2018": 0.772} |

**Chosen:** direction E19 (Brier skill +0.15%: beats always-up), ranges E14.

## 20 trading days ahead

Baselines: always up **57.0%** right · last week's direction continues **50.2%** · no change 50.0% (coin).

| # | Direction model | Right /100 | Brier skill | AUC | skill per fold |
|---|---|---|---|---|---|
| E19 | E03 pulled toward the base rate by a fitted amount | 57.0 | +0.14% | 0.535 | {"2014": 0.0, "2016": 0.449, "2018": 0.0} |
| E20 | beat-the-market model on volatility-scaled features | 56.9 | -0.06% | 0.521 | {"2014": 0.073, "2016": -0.262, "2018": 0.0} |
| E18 | beat-the-market model mapped onto the usual chance of a rise | 57.0 | -0.09% | 0.520 | {"2014": 0.0, "2016": -0.272, "2018": 0.0} |
| E06 | volatility-scaled features only (should travel across markets) | 56.9 | -0.94% | 0.486 | {"2014": -0.596, "2016": -0.37, "2018": -1.772} |
| E03 | LightGBM + same-day cross-sectional ranks | 56.9 | -0.98% | 0.491 | {"2014": -0.72, "2016": -0.576, "2018": -1.601} |
| E08 | bigger trees | 56.8 | -0.99% | 0.492 | {"2014": -0.681, "2016": -0.65, "2018": -1.597} |
| E10 | average of logistic and LightGBM | 57.0 | -1.00% | 0.485 | {"2014": -0.569, "2016": -0.541, "2018": -1.814} |
| E09 | very shallow trees | 56.9 | -1.03% | 0.489 | {"2014": -0.72, "2016": -0.476, "2018": -1.823} |
| E02 | LightGBM, price/volume features | 56.9 | -1.04% | 0.484 | {"2014": -0.772, "2016": -0.533, "2018": -1.734} |
| E07 | 8 classic signals | 56.9 | -1.12% | 0.479 | {"2014": -0.804, "2016": -0.563, "2018": -1.924} |
| E01 | logistic regression, price/volume features (scaler fitted on training rows only) | 56.9 | -1.16% | 0.464 | {"2014": -0.639, "2016": -0.596, "2018": -2.168} |
| E11 | logistic with ranks and market context | 56.8 | -1.42% | 0.472 | {"2014": -0.748, "2016": -0.968, "2018": -2.448} |
| E04 | + market context (trend, volatility, breadth, dispersion) | 56.8 | -1.48% | 0.475 | {"2014": -1.962, "2016": -0.246, "2018": -2.16} |
| E05 | + day of week and month | 56.9 | -1.93% | 0.467 | {"2014": -2.234, "2016": -0.296, "2018": -3.126} |

| # | Range model | 80% range holds | width | pinball (lower better) | median miss vs no-change | per fold |
|---|---|---|---|---|---|---|
| base | normal ±1.28σ (no model) | 81.2% | | 2.057 | | |
| E15 | range: LightGBM quantiles + conformal widening (CQR) | 79.7% | 20.2% | 2.032 | 6.38% vs 6.45% | {"2014": 0.802, "2016": 0.799, "2018": 0.789} |
| E14 | range: LightGBM quantile regression, no conformal step | 78.5% | 19.6% | 2.033 | 6.38% vs 6.45% | {"2014": 0.785, "2016": 0.789, "2018": 0.78} |
| E13 | range: same, last 3 years of training only | 79.3% | 20.1% | 2.036 | 6.37% vs 6.45% | {"2014": 0.788, "2016": 0.821, "2018": 0.771} |
| E12 | range: training quantiles of return/volatility (all history) | 79.1% | 20.0% | 2.038 | 6.38% vs 6.45% | {"2014": 0.786, "2016": 0.807, "2018": 0.779} |
| E17 | range: CQR on 8 classic signals | 79.5% | 20.2% | 2.042 | 6.39% vs 6.45% | {"2014": 0.794, "2016": 0.809, "2018": 0.783} |
| E16 | range: CQR with market context | 79.9% | 20.5% | 2.058 | 6.48% vs 6.45% | {"2014": 0.802, "2016": 0.817, "2018": 0.78} |

**Chosen:** direction E19 (Brier skill +0.14%: beats always-up), ranges E15.

## Final test (opened once, 2026-12-21): 21 markets no model ever saw, 2020-2026, ~560,000 predictions per horizon

| Days ahead | Right /100 | Always up | Last week continues | Brier skill | 80% range holds | Median miss vs no-change |
|---|---|---|---|---|---|---|
| 1 | 50.7 | 48.7 | 49.5 | +0.02% | 79.8% | 1.61% vs 1.61% |
| 5 | 51.0 | 51.0 | 49.7 | +0.09% | 79.1% | 3.71% vs 3.71% |
| 20 | 52.8 | 52.8 | 49.9 | +0.04% | 81.2% | 7.65% vs 7.64% |

Plain words: the **ranges are trustworthy** (every one of the 21 markets lands between 77.8% and 83.4%, target 75-85%). The **direction is not better than a coin toss in any useful way**: it matches "always up" at 5 and 20 days and beats it by 2 points only at 1 day, with skill near zero. The app must say this. No accuracy above 60% appeared, so no leakage recheck was triggered (the leakage tests in tests/test_quant_leakage.py still run on every test pass).

## Why the up-chance runs high on the final test (pass 2, 2026-12-24; no refit, no retuning)

Read from the saved predictions only (`data/quant/wf_dev_h1.parquet`, `final_h*.parquet`); the sealed test was not rerun.

| Data | Predicted rise | Actually rose | Model gap | "Always up" gap (each stock's own past rise rate) |
|---|---|---|---|---|
| Dev walk-forward, US + India, 2014-2026, 1 day | 51.0% | 50.7% | +0.2 pts | -0.6 pts |
| Final test, 21 markets, 1 day | 51.1% | 48.7% | +2.4 pts | +1.8 pts |
| Final test, 5 days | 53.4% | 51.0% | +2.4 pts | +2.2 pts |
| Final test, 20 days | 57.0% | 52.8% | +4.3 pts | +4.1 pts |

The model is calibrated where it was developed. On the 21 unseen markets the simplest possible rule, each stock's own history, is almost exactly as over-hopeful, and the gap peaks in the falling years (2022: +7.9 pts at 20 days for both; 2025, a rising year: -1.0). So the excess is the period, not the model: those markets rose less often in 2020-2026 than in their own past, and the model adds at most 0.6 pts on top. 1-day results also count flat days (3.3% of days in these markets, many with large tick sizes, vs 0.9% in US/India) as "did not rise".

Decision: no correction. Shrinking the chance toward a lower number would be tuned on the test. The app already states what each chance really came to on the test, which shows a user the gap without hiding it.
