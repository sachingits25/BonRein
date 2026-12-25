# Bonrein explained: how it works, why it was built this way, and questions to expect

A guide for explaining Bonrein to an interviewer, a professor or a teammate. Each answer is short enough to say aloud. The file names are where to look if someone asks to see the code.

---

## 1. The 30-second pitch
> "Bonrein is a finance app that runs on your own laptop. It has three parts. An investment-banking toolkit with 34 tools, like DCF, LBO and comparable companies, using live US and Indian data and exporting Excel models with real formulas. A 3D globe of about 2,700 companies in 23 markets, with forecasts. And a private money tracker that encrypts your bank data on your own computer. The part I'm proudest of is that the forecasts are tested honestly: I sealed a test set, opened it once, and the app tells users the direction call is a coin toss but the price ranges are reliable."

## 2. Architecture in one picture
```
Browser (plain HTML/CSS/JS, no framework)
   │  /            IB suite (web/ib.html, ib.js)
   │  /world       3D globe (web/index.html, app.js; globe.gl + custom GLSL shader)
   │  /me          My money (web/me.html, me.js)
   ▼
FastAPI server (src/app.py) ── /api/ib/*  → bonrein/ib/   34 tools, pure Python maths
                            ├─ /api/me/*  → tracker/      vault, auth, importers, live feeds
                            └─ forecasts  → quant/        research + production model
Data: Yahoo Finance (yfinance) → Parquet price files + SQLite cache; My money → SQLCipher vault
```
**Why it's split this way:** the finance maths (`bonrein/ib/`) has no web code, so it can be tested with plain numbers. Each tool declares its inputs once (`Field`) and returns a `Result` (tiles, tables, charts), and **one** front end draws any tool. Adding tool number 35 is mostly finance code, not UI work (`bonrein/ib/core.py`).

## 3. The forecast model (the part interviewers dig into)
**What it predicts:** for each stock, the chance it rises over 1, 5 and 20 trading days, and an 80% price range (10th, 50th and 90th percentiles).

**How:**
- **Features** (`quant/panel.py`): returns over several windows, volatility and whether it is rising, distance from moving averages and from the 1-year high, RSI, beta, cross-sectional ranks (how this stock compares with others that day), market conditions. Features are z-scored so one model works across stocks with very different prices.
- **Direction model:** LightGBM gradient-boosted trees trained on all stocks together (a "pooled" model). For 5 and 20 days its probabilities are shrunk toward the base rate by a fitted amount (experiment E19), because raw tree probabilities are over-confident. For 1 day a larger tree model (E08) scored best. Each choice is in `data/quant/chosen.json`.
- **Range model:** LightGBM quantile regression (E14/E15), predicting the 10th/50th/90th percentile of the return directly, with conformal widening at 20 days.

**How it was tested (say this clearly):**
1. **Walk-forward validation:** train up to a date, leave a gap, test on the next two years, roll forward (folds 2014-15, 2016-17, 2018-19). Models were *chosen* only on these.
2. **A sealed final test:** 21 markets the model never saw, 2020-2026, about 560,000 predictions per horizon. Opened **once**.
3. **Baselines:** "always up", "last week continues", "no change". A model has to beat these to count.

**Results:**

| Horizon | Up/down right per 100 | Always up | 80% range held |
|---|---|---|---|
| 1 day | 50.7 | 48.7 | 79.8% |
| 5 days | 51.0 | 51.0 | 79.1% |
| 20 days | 52.8 | 52.8 | 81.2% |

> "So the direction has essentially no edge, which is what efficient-market theory predicts for public price data. But the ranges are well calibrated: an 80% range really contains the outcome about 80% of the time, in every one of 21 unseen markets. That's useful for risk, like position sizing or stop levels, even though it doesn't tell you which way to bet."

**Leakage, the most common ML mistake in finance, and how it's prevented:**
- Anything learned from data (scalers, calibration, quantiles) is fitted inside `fit()` on training rows only (`quant/models.py`, docstring at the top).
- A gap between training and test dates, so no training label overlaps the test period.
- A bug found and fixed in the third review: one backtest "peeked" at its test data. Leakage tests now run on every test pass (`tests/test_quant_leakage.py`).
- A rule I followed: any accuracy above 60% would trigger a leakage hunt, because that is too good to be true on daily stock data.

**Why I didn't "fix" the 2-3 point over-optimism found in the final test:** correcting it would mean tuning on the test, which would make the test worthless. I explained it instead: the simple "each stock's own history" rule was just as over-optimistic, so it came from the 2020-2026 period (falling markets like 2022), not from the model (EXPERIMENTS.md).

**Survivorship bias:** the strategy backtests use *today's* index members, and companies that went bust aren't in the list, so past returns look better than they were. I show this caveat in the app and compare strategies with an equal-weight baseline rather than with the index.

## 4. Valuation tools: what to say about DCF
- **FCFF** = EBIT × (1 − tax) + D&A − capex − change in working capital.
- **WACC** = E/V × cost of equity + D/V × cost of debt × (1 − tax). Cost of equity from **CAPM**: risk-free + beta × equity risk premium.
- **Terminal value:** Gordon growth, FCF × (1 + g) / (WACC − g), or an exit EV/EBITDA multiple. The tool shows each cross-check: the multiple implied by Gordon, and the growth implied by the multiple.
- **Equity value** = EV − net debt, then divide by shares.
- **Good talking point:** the default DCF values Reliance far below its market price. That's not a bug. Reliance is in a heavy investment phase (capex about 14% of revenue), so today's free cash flow is small, and terminal value is about 80% of EV. "A DCF is a machine for turning assumptions into a number. The sensitivity table shows which assumption matters most, which for Reliance is the capex ratio and the terminal growth."
- The Excel export is a **live model with formulas**, not pasted numbers, so an analyst can change WACC in Excel and watch it recalculate (`bonrein/ib/export.py`). The maths was checked against Excel's own IRR, PRICE, YIELD and DURATION (VALIDATION.md).

**Other tools you should be able to explain in one line:**
- **LBO:** buy with mostly debt, pay it down from cash flow, sell in year 5. Returns are IRR and money multiple (MOIC).
- **Merger model:** is the buyer's EPS higher (accretive) or lower (dilutive) after the deal?
- **Football field:** a chart of value ranges from each method side by side.
- **Benford's Law fraud detector:** in natural financial data, about 30% of numbers start with 1. Made-up numbers don't follow this. The MAD statistic measures how far a ledger is from the expected curve.
- **Altman Z / Piotroski F / Beneish M:** bankruptcy risk / financial strength / earnings-manipulation red flags.

## 5. My money: security design
- **Threat model:** the laptop gets stolen, or another website tries to talk to the app in the background.
- **Encryption at rest:** I benchmarked three designs (field-level AES-GCM, SQLCipher, whole-file AES) on 10,000 transactions and chose **SQLCipher**. It encrypts every page, hides even table names and row counts, keeps SQL sums exact to the paisa, and keeps SQLite's crash safety (DECISIONS.md).
- **The key** is random (256-bit), stored in Windows Credential Manager, never in a file. If encryption can't load, the vault **refuses to open** rather than silently saving plain text ("fail closed").
- **Sign-in** uses passkeys (WebAuthn: fingerprint or face) or an authenticator app (TOTP). There is no password to leak.
- **Web attacks handled:** cross-site request forgery (other sites can't post to the app), formula injection (a transaction described as `=HYPERLINK(...)` is neutralised in Excel exports), duplicate imports (the same statement twice adds 0 rows).
- **Honesty in the UI:** one function (`tracker/feeds/base.py`, `freshness()`) decides whether a number may say "Live". It refuses when the market is closed or the data is old, so no screen can show stale data as live by accident.

## 6. Engineering process
- **570 automated tests** (pytest): hand-calculated numbers for every formula, edge cases, security tests and leakage tests.
- **Review passes:** four attack-style reviews found 11 security holes (none critical, one high), all fixed with tests. Two full quality passes fixed 42 more issues, such as dividend yields 100× too high and Indian chart dates a day early.
- **Decisions are written down** with the reason (DECISIONS.md), so any choice can be defended later.
- **Performance:** I measured that a CSS blur over the WebGL globe dropped it from 138 to 28 fps on integrated graphics, and removed it.

## 7. Questions to expect, with answers
**"Did you write all of this yourself?"**
> "I built it with an AI coding assistant, the way many teams now work. My job was the product decisions, the finance logic and checking the results. For example, I insisted on the sealed test and on showing the coin-toss result instead of hiding it. I can walk you through any file." *(Then really be able to: start with `src/forecast.py`, see LEARN_PYTHON.md.)*

**"Your model doesn't beat a coin toss. Isn't that a failure?"**
> "It's the expected result for public daily prices, and proving it properly was the point. Many student projects show 70% accuracy, and that almost always means leakage. My ranges are calibrated, which is genuinely useful for risk."

**"What's the difference between validation and test data?"**
> "Validation data is used to choose between models, so it gets 'used up'. The test set is touched once at the end to estimate real-world performance. If you choose models using the test, your estimate becomes optimistic."

**"Why LightGBM and not deep learning?"**
> "Tabular data with about a million rows and a few dozen features is where gradient-boosted trees usually win. They train in minutes on a laptop, handle missing values, and I can explain each prediction's top reasons, which the app shows."

**"What's Brier score / AUC?"**
> "Brier is the mean squared error of a probability: lower is better, and Brier *skill* compares it with always quoting the base rate. AUC measures ranking. 0.5 is random, so my 0.52 on the final test says the ranking is barely better than random."

**"How would you make this a real product?"**
> "Licensed data first: Yahoo isn't licensed for commercial use, and all data access goes through one file, `bonrein/ib/data.py`, so the swap is contained. Then hosting with proper user accounts, and an audit of the encryption by a third party."

**"What would you do differently?"**
> "Start with point-in-time index membership to remove survivorship bias, and track the model's live predictions from day one, since a live track record is the only truly unseen test."

**"Explain WACC to a non-finance person."**
> "It's the return investors expect for lending to or owning the company, a blend of what lenders and shareholders want. A company's future cash is discounted at that rate, because money later is worth less than money now."

## 8. If you have five minutes to demo
1. Home page → **World View**: spin the globe, click **India**, open a company, show the forecast and **its own track record** line.
2. **Enter dashboard → DCF** for a company. Change WACC, show the sensitivity heatmap, and download the Excel file. Open it and show the formulas.
3. **Fraud detector:** upload a ledger and show the Benford curve.
4. **My money:** drop the demo statement and show "where it went", stressing that nothing is saved until you set up the vault.
5. End with the forecast results table: "Trust the range, not the direction."
