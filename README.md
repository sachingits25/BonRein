# Bonrein

One finance app on your own computer, in three parts:
- **My money** (`/me`): your accounts, budget, investments, insurance, goals and tax, encrypted on this computer. Drop a bank statement on the first screen to see where your money went before you set anything up.
- **Bonrein IB suite** (`/`): 34 professional tools (DCF, comps, LBO, merger model and more) with Excel export.
- **World View** (`/world`): a 3D globe of about 2,700 companies in 23 markets, with forecasts that show their own track record.

## Quick start (Windows)
1. Install Python 3.12 from python.org (tick "Add python.exe to PATH").
2. Double-click `run.bat`. The first time, it sets up its packages by itself (a few minutes, once). Your browser then opens at http://localhost:8000 when the app is ready (about 20 seconds).
3. Click **₹ My money** (top right, or on the home page) to start your private tracker.

Everything stays on this computer. To open **My money** on your phone over your home Wi-Fi (encrypted, TLS 1.3), see NEEDS_ME.md item 5 and `run_secure.bat`. Read **REPORT.md** for what is proven, including how accurate the forecasts really are, and **NEEDS_ME.md** for the few things that need your own accounts or keys. Tests: `.venv\Scripts\python -m pytest`.

---

## World View (formerly the yfinance globe)

An interactive 3D globe (NASA Blue Marble imagery) of about 2,700 companies in 23 stock markets (USA, India, China, Hong Kong, Japan, Korea, Taiwan, UK, Germany, France, Netherlands, Switzerland, Italy, Spain, Sweden, Canada, Brazil, Mexico, Australia, Singapore, Saudi Arabia, South Africa, Indonesia): each glowing column sits at a company's headquarters with height set by its market value, or switch to "Land = value" to see each country's land divided between its companies by valuation. Click a company for a full-screen research page and an **AI analyst** that answers what-if questions using that company's own history.

## Features
- **3D globe:** 1,000+ companies (S&P 500 and Nifty 500). Land is split between companies by a quota-based allocation, so each company's area matches its valuation share and grows outward from its headquarters.
- **Live data:** digital New York and Mumbai clocks with market open/close countdowns, live index prices (S&P 500, NASDAQ, Dow, VIX, Nifty 50, Sensex, Bank Nifty, USD/INR) and a scrolling ticker tape.
- **Scrollable home page:** deep teal theme. The globe sits at the top with a slow-scrolling live news crawl and a price tape. Scrolling down reveals Markets today (gainers, losers, breadth, sector moves), AI/ML forecasts, a live news grid, and the Strategy Lab.
- **AI/ML forecast:** gradient-boosted trees trained on about 1,000 stocks together (1.05 million examples) estimate the chance a stock rises, and the chance it beats the typical stock, over 1 week and 1 month. 4,000 Monte Carlo paths give the likely range, shown as an animation. The site shows the model's real test scores.
- **Mini AI chatbot:** a floating button on every page. It knows which company you have open, or answers about any company from the home page.
- **Built-in what-if analyst (no API key needed):** `src/local_ai.py` works out which company and what kind of question you mean (forecast, CEO change, recession, oil/rates/legal shock, worst crashes, comparison, risk), measures the answer from the stock's own history (how it behaved after its biggest past shocks, how it did in 2008/COVID/2022 against the index) and the ML forecast, then writes bear / base / bull scenarios.
- **Optional Claude upgrade** (`claude-opus-5-5`): if an API key is ever added, the chat switches to Claude automatically. Ask "what if the CEO is removed?" and it finds this company's comparable past events (web search), **measures** how the stock actually moved after each one compared with its index (tool calls on the local price data), then gives bear / base / bull scenarios.
- **Full company page:** candlestick chart of the entire history with 1M to MAX ranges, decade buttons (1980s, 1990s and so on) and a custom date picker, with stats that update for whatever period is on screen. Also 50- and 200-day moving averages, volume, yearly returns, a crash/drawdown chart, financial statements, dividends and splits, analyst targets and ratings, institutional owners, leadership, news, and every raw data field.
- **Company deep-dive:** every company's **full** price history (back to 1962 for US stocks, 1990s for Indian), risk and return stats, a live quote, and a style score (a description, not a forecast).
- **Fund lenses:** how AQR (momentum, low-vol), Man AHL (trend), Renaissance / D.E. Shaw (mean reversion), Bridgewater (risk parity) and Berkshire (quality-value) style rules see the stock.
- **Strategy Lab:** a backtest of 6 fund-style strategies across both markets with trading costs, plus what each would buy today.

## Bonrein IB Suite
One website, two sections. **http://localhost:8000** opens Bonrein's animated home page. From there, **Enter dashboard** goes to the tools, **🔖 Bookmarks** opens your saved pages (stored in the app's database), and the animated **🌐 World View** button (top right of every page) opens the 3D market globe at **/world**. The globe's floating **← Bonrein** button, on every globe screen, brings you back. Each side reopens exactly where you left it: same tool, inputs, result and scroll position, or the same market, company, tab and scroll. The old address /ib still works. Bonrein has 34 tools, including a Benford's Law fraud detector for ledgers and invoices,, no API keys, US ($) and Indian (₹, lakh/crore) companies, and every input can be typed by hand or loaded from an uploaded Excel/CSV file.

| Area | Tools |
|---|---|
| Forensic audit | Fraud detector (Benford's Law: first-digit and first-two-digit tests, MAD verdict, vendors and records to review) |
| Company | Tearsheet · Shareholders · Financial statements · Ratios & DuPont |
| Valuation | Trading comps · Precedent transactions · DCF (live-formula Excel) · LBO · Merger accretion/dilution · Football field · Dividend discount · Sum of the parts · Residual income & EVA · IPO pricing |
| Markets | Market dashboard (indices, USD/INR, gold, crude, US 10-year, watchlist movers, sector heatmap) · Forecasting (ARIMA, Holt-Winters, ML, Prophet, Monte Carlo, walk-forward backtest) · Risk & VaR · Portfolio optimiser · Competitor tracker with alerts · Earnings calendar |
| Deals | Deal pipeline (Kanban, Gantt, tasks) · Due diligence red flags (Altman, Piotroski, Beneish) · Pitch book (PowerPoint/PDF/Excel) · Analyst note |
| Credit & derivatives | Bond calculator · Black-Scholes · Credit analysis · Capital structure optimiser |
| Tools | Excel upload & auto charts · CAGR · Scenario manager · Report scheduler · User profiles |

Every table exports to Excel, every chart to PNG, and most pages to PDF or PowerPoint. Tick **Offline** in the top bar for demo companies (DEMO, DEMO-A…E, DEMOIN.NS) that work without internet. Code: `bonrein/ib/`; tests: `.venv\Scripts\python -m pytest` (over 400 tests). Read **USER_GUIDE.md** for a walkthrough, **VALIDATION.md** for how the maths was checked (including against Excel's own PRICE, DURATION, YIELD and IRR), **DECISIONS.md** for design choices and **CHANGELOG.md** for what changed.

*For educational and analytical use only. Not investment advice.*

## Strategies and sources
| Strategy | Research behind it |
|---|---|
| Momentum 12-1 | Jegadeesh & Titman (1993); AQR |
| Trend following | Moskowitz, Ooi & Pedersen (2012); Man AHL, Winton |
| Short-term mean reversion | Lehmann (1990), Lo & MacKinlay (1990); stat-arb funds |
| Low volatility | Frazzini & Pedersen, *Betting Against Beta* (2014) |
| Risk parity | Bridgewater All Weather |
| Multi-factor | Combining weak signals (AQR / Two Sigma / Renaissance philosophy) |

Renaissance's actual models are secret. These are the *public* ideas behind that style of investing.

## How good is the ML model?
Tested on 2020-2026, which it never saw in training (`src/ml.py`; 95% ranges resample blocks of dates):

| Question | Model right | Obvious guess | Verdict |
|---|---|---|---|
| Will it go up? (1 week) | 52.9% | 52.7% | No real edge |
| Will it go up? (1 month) | 55.5% | 55.7% | No real edge |
| Will it beat the typical stock? (1 week) | 51.4% | 50.1% | Small, real edge (+0.9 to +1.6 points) |
| Will it beat the typical stock? (1 month) | 51.2% | 50.1% | Small, real edge (+0.4 to +1.9 points) |

- The ranking edge was positive in every year from 2020 to 2026. After trading costs, the US profit could be luck; the Indian monthly result is stronger but flattered by survivorship bias.
- What was learned: giving the model overall market conditions made it *worse* (it memorises past crashes), and one model for all stocks beat a separate model per stock.
- Price ranges (`src/ml_ranges.py`): the "90%" one-month range held 87.6% of the time before and 90.0% after switching the volatility estimate.
- After the first look at the 2020+ results, the calibration step was simplified; the model itself was not changed.

Retrain with `.venv\Scripts\python src\ml.py train` (about 20 minutes). Predictions refresh daily by themselves.

## Limitations (read this)
- **Not a professional market-data terminal.** Paid terminals run on licensed real-time feeds, messaging and trade execution. This app uses Yahoo Finance: free, delayed for most exchanges, unofficial, and **not licensed for commercial use**. For a business, `bonrein/ib/data.py` is the single place to plug in a licensed data provider.
- Market lists come from each country's main index (Wikipedia) or a hand-kept list of the largest companies (Taiwan, Mexico, Saudi Arabia, South Africa: `src/markets.py`). Tickers Yahoo has no data for are skipped.
- The ML model, forecasts and Strategy Lab cover the USA and India only (that is what they were trained and tested on).
- **Survivorship bias:** the backtests use *today's* index members, so returns are overstated. Compare strategies with the equal-weight baseline, not with the index.
- Index benchmarks are price-only (no dividends).
- Yahoo data has occasional corporate-action glitches. NSE quotes are about 15 minutes delayed.

## Run it
```
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt fastapi uvicorn[standard]
.venv\Scripts\python src\universe.py      # stock lists
.venv\Scripts\python src\download.py      # full price history (~290 MB, a few minutes)
.venv\Scripts\python src\build_meta.py    # company details
.venv\Scripts\python src\backtest.py      # strategy backtests
.venv\Scripts\python src\ml.py train       # train the ML model (about 20 minutes)
run.bat                                   # opens http://localhost:8000
```
The chatbot works out of the box with the built-in analyst. Optional: to use Claude instead, put `ANTHROPIC_API_KEY=...` in a git-ignored `.env` file and restart.
```
```
Deep links: `#US`, `#IN`, `#AAPL`, `#RELIANCE.NS`, `#lab-US`.

## Tech
Python · pandas · NumPy · FastAPI · yfinance · Anthropic Claude API (tool use, streaming) · globe.gl (three.js) · TradingView Lightweight Charts

*Educational project, not investment advice.*
