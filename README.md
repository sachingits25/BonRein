# Bonrein

**A finance app that runs on your own computer. It has three parts and needs no API keys.**

| | |
|---|---|
| **Bonrein IB suite** (`/`) | 34 investment-banking tools: DCF, comparable companies, LBO, merger model, football field, forecasting, risk, a Benford's Law fraud detector and more. Live US ($) and Indian (₹ lakh/crore) data, and Excel export with live formulas. |
| **World View** (`/world`) | A 3D gold globe of about 2,700 companies in 23 stock markets. Each column's height is the company's market value. Every forecast shows its own tested track record. |
| **My money** (`/me`) | A private personal-finance tracker covering accounts, budget, investments, insurance, goals and tax. It is encrypted on your computer (AES-256), and you unlock it with a passkey or an authenticator app. |

<p align="center"><img src="docs/demo.gif" alt="Bonrein: home page, World View globe, India market, DCF valuation and a bank statement summary" width="860"></p>

## Screenshots
| | |
|---|---|
| <img src="docs/home.png" alt="Bonrein home page"> | <img src="docs/world.png" alt="World View globe with live New York and Mumbai market clocks"> |
| **Home.** One black, white and gold design across the whole app. | **World View.** Live NYSE/NSE clocks, index prices, a news crawl and 23 markets. |
| <img src="docs/dcf.png" alt="DCF valuation result for Microsoft"> | <img src="docs/forecast.png" alt="Stock forecast with model comparison"> |
| **DCF.** WACC from CAPM, Gordon and exit-multiple terminal values, scenarios, and an Excel model with live formulas. | **Forecasting.** Six models, a walk-forward backtest against "no change", and a Monte Carlo range. |
| <img src="docs/my-money.png" alt="My money: where the money went from one bank statement"> | <img src="docs/world-india.png" alt="India market on the globe"> |
| **My money.** Drop one bank statement and see where the money went before anything is saved. | **Markets.** Pick a country to see its companies by value. |

## Quick start (Windows)
1. Install **Python 3.12** from [python.org](https://www.python.org/downloads/) and tick "Add python.exe to PATH".
2. Double-click **`run.bat`**. The first run installs its packages by itself (a few minutes, once). Your browser then opens at http://localhost:8000.
3. Click **Enter dashboard** for the IB tools, **World View** for the globe, or **My money** for your private tracker.

Everything stays on this computer. To use **My money** on your phone over home Wi-Fi (TLS 1.3), see `run_secure.bat` and NEEDS_ME.md item 5.

## How good are the forecasts? (honest answer)
The production model (`quant/`) is LightGBM trained on daily data from about 1,000 US and Indian stocks. It was chosen on walk-forward validation years only (2014-2019), then tested **once** on a sealed set: 21 markets it never saw, 2020-2026, about 560,000 predictions per horizon.

| Days ahead | Up/down right per 100 | "Always up" rule | 80% range actually held | Typical miss vs "no change" |
|---|---|---|---|---|
| 1 | 50.7 | 48.7 | 79.8% | 1.61% vs 1.61% |
| 5 | 51.0 | 51.0 | 79.1% | 3.71% vs 3.71% |
| 20 | 52.8 | 52.8 | 81.2% | 7.65% vs 7.64% |

- **Trust the range, not the direction.** The 80% range held between 77.8% and 83.4% in every one of the 21 unseen markets. The up/down call is no better than a coin toss in any useful way, and the app says so next to every forecast.
- **No look-ahead.** Scalers, calibration and quantiles are fitted only on training rows, with a gap before each test period. Leakage tests (`tests/test_quant_leakage.py`) run on every test pass.
- **No tuning on the test.** The sealed test showed the up-chance runs 2-3 points high. It was explained (the 2020-2026 period, not the model: EXPERIMENTS.md) but not "corrected", because correcting it would mean tuning on the test.

Full experiment log: [EXPERIMENTS.md](EXPERIMENTS.md). What is proven and what is not: [REPORT.md](REPORT.md).

## Bonrein IB suite
| Area | Tools |
|---|---|
| Forensic audit | Fraud detector (Benford's Law: first-digit and first-two-digit tests, MAD verdict, records to review) |
| Company | Tearsheet · Shareholders · Financial statements · Ratios & DuPont |
| Valuation | Trading comps · Precedent transactions · DCF (live-formula Excel) · LBO · Merger accretion/dilution · Football field · Dividend discount · Sum of the parts · Residual income & EVA · IPO pricing |
| Markets | Market dashboard · Forecasting (ARIMA, Holt-Winters, ML, Monte Carlo, walk-forward backtest) · Risk & VaR · Portfolio optimiser · Competitor tracker · Earnings calendar |
| Deals | Deal pipeline (Kanban, Gantt, tasks) · Due-diligence red flags (Altman Z, Piotroski F, Beneish M) · Pitch book (PowerPoint/PDF/Excel) · Analyst note |
| Credit & derivatives | Bond calculator · Black-Scholes · Credit analysis · Capital structure optimiser |
| Tools | Excel upload & auto charts · CAGR · Scenario manager · Report scheduler · User profiles |

Every table exports to Excel, every chart to PNG, and most pages to PDF or PowerPoint. Tick **Offline** in the top bar to use demo companies (DEMO, DEMO-A…E, DEMOIN.NS) without internet. Each tool declares its inputs once, and one generic front end renders any tool (see ARCHITECTURE.md). The maths was checked against hand calculations and against Excel's own PRICE, DURATION, YIELD and IRR ([VALIDATION.md](VALIDATION.md)).

## My money: security
- **Encrypted at rest:** SQLCipher (AES-256 per page, with HMAC). The 256-bit key is random and lives in Windows Credential Manager, never in a file. If encryption cannot load, the vault refuses to open rather than falling back to plain text.
- **Sign-in:** a passkey (fingerprint, face or PIN) or an authenticator app (TOTP). There is no password to forget, and no account anywhere.
- **Never** asks for bank passwords or OTPs, and never reads SMS. Statements (CSV, Excel, PDF, mutual fund CAS) are read on this computer. Importing the same statement twice adds 0 duplicates.
- Four attack-style reviews found 11 holes (none critical, one high). All are fixed and covered by tests. They include cross-site posts to the IB suite and formula injection in Excel exports.

## World View strategies and sources
| Strategy | Research behind it |
|---|---|
| Momentum 12-1 | Jegadeesh & Titman (1993); AQR |
| Trend following | Moskowitz, Ooi & Pedersen (2012); Man AHL, Winton |
| Short-term mean reversion | Lehmann (1990), Lo & MacKinlay (1990) |
| Low volatility | Frazzini & Pedersen, *Betting Against Beta* (2014) |
| Risk parity | Bridgewater All Weather |
| Multi-factor | Combining weak signals (AQR / Two Sigma philosophy) |

Real fund models are secret. These are the *public* research ideas behind each style.

## Limitations (read this)
- **Not a professional data terminal.** Data comes from Yahoo Finance: free, delayed on most exchanges, unofficial, and **not licensed for commercial use**. `bonrein/ib/data.py` is the single place to plug in a licensed provider.
- **Survivorship bias:** backtests use *today's* index members, so past returns are overstated. Compare strategies with the equal-weight baseline, not with the index.
- Index benchmarks are price-only (no dividends). NSE quotes are about 15 minutes delayed. Yahoo has occasional corporate-action glitches.
- A DCF is only as good as its inputs. For example, Reliance's heavy capex (about 14% of revenue) leaves little free cash flow, so a default DCF values it far below its market price. Change the assumptions and the sensitivity tables show how much each one matters.

## For developers
```
.venv\Scripts\python -m pytest              # 570 tests
.venv\Scripts\python -m quant experiments    # rerun the forecast experiments
.venv\Scripts\python -m quant train          # refit the production forecast
```
Code map: `bonrein/ib/` (IB tools, pure Python), `quant/` (forecast research and production model), `tracker/` (My money: vault, auth, importers, feeds), `src/` (World View server and globe data), `web/` (front end, no framework).
Docs: [ARCHITECTURE.md](ARCHITECTURE.md) · [DECISIONS.md](DECISIONS.md) · [USER_GUIDE.md](USER_GUIDE.md) · [VALIDATION.md](VALIDATION.md) · [CHANGELOG.md](CHANGELOG.md) · [INTERVIEW_GUIDE.md](INTERVIEW_GUIDE.md)

**Tech:** Python · pandas · NumPy · LightGBM · statsmodels · FastAPI · SQLCipher · WebAuthn passkeys · yfinance · plotly · openpyxl · globe.gl (three.js, custom GLSL shader) · TradingView Lightweight Charts

*Educational project. Not investment advice.*
