# Changelog

## 1.6.0: final sweep, new README, learning guides (2026-12-25)
- **Final sweep** (the review paused on 2026-12-24), run as messy-data and attacker probes against a throwaway vault:
  - fixed: an empty file or a corrupt PDF dropped on the My money first screen returned "500 Internal Server Error"; it now says what is wrong ("The file is empty.");
  - fixed: the DCF accepted a negative revenue, a tax rate outside 0-100% and a zero or negative exit multiple, and returned a confident but meaningless value; it now refuses them with the reason;
  - checked and fine: locked-vault reads (401), cross-site posts to My money and the IB suite (403), a foreign Host header (421), path traversal, oversized tickers, CSV formula text, decimal-comma and semicolon CSVs, negative amounts in brackets, bad dates and blank rows;
  - coverage measured: the finance packages (`bonrein/ib`, `tracker`) are 78-92% covered; the lowest are the older World View modules (`src/ml.py`, `src/forecast.py`, `src/local_ai.py` at 15%), whose forecasting role the newer, fully tested `quant/` package now carries.
- **New README** with fresh screenshots of the black, white and gold design, a demo GIF (`docs/demo.gif`) and the sealed-test forecast results up front.
- **INTERVIEW_GUIDE.md**: how Bonrein works, why each choice was made, and questions to expect with short answers.
- **LEARN_PYTHON.md**: a section-by-section walkthrough of `src/forecast.py` with exercises.
- **Power BI kit** (`bi/`): `export_bi.py` writes a star schema (companies, markets, monthly and daily prices, forecasts, model test scores) and `POWERBI_GUIDE.md` builds a four-page dashboard with DAX measures.

## 1.4.0: 23 markets, one design, command line (2026-12-17)
- **World View covers 23 stock markets** (about 2,700 companies), from a single registry, `src/markets.py`:
  - each market's index members (Wikipedia, or a hand-kept list), Yahoo suffix, currency, time zone, trading hours, camera view, benchmark and FX pair;
  - every former USA/India special case now reads from it: downloads, company details, placement on the globe (new business cities), land
    division (city states without a map outline show columns only), live quotes (closed markets are skipped), search and currencies;
  - USA and India load first at startup and the rest build in the background; the globe adds each market as it becomes ready;
  - a country picker under the USA/India cards (green dot = trading now), a market drop-down and ← → keys in the side panel,
    and a **World markets** table (index, today's move, companies, total value in US dollars) in Markets today.
  - `GET /api/markets` lists every market with its readiness, size, open/closed state and today's move.
- **Downloads retry** tickers Yahoo refused (rate limits) in small, slow batches.
- **One design system** (`web/theme.css`) for both halves: same colours, type and the same **Bonrein | World View** switch in the same spot,
  with a circular page transition from where you click (`web/shell.js`).
- **Home page reveal:** a wall of live quotes from every market shows through under the cursor like a torch (slow sweep on touch screens; off with reduced motion).
- **Command line** in Ctrl K: `AAPL DCF`, `RELIANCE.NS comps`, `7203.T` (open a company), `japan` (fly there on World View), or any tool name.
- Bonrein search covers every market; currencies for all 23 markets (¥, £, €, HK$, ₩, NT$, R$, A$, ...).
- Tests: `tests/test_markets.py` (registry, ticker forms, hand-kept lists).

## 1.3.0: fraud detector, simpler menu (2026-12-17)
- **Fraud detector** (Benford's Law, `#/benford`, `bonrein/ib/benford.py`) in a new Forensic audit group:
  - upload any ledger, invoice or expense file (or use the sample ledger with one planted fraudulent vendor);
  - first-digit and first-two-digit tests, Nigrini MAD verdict, chi-square, z-test per digit;
  - ranks vendors/users by MAD, lists the records to review, and finds repeated exact amounts.
- **Simpler left menu:** a "Find a tool" box, the last 3 tools used, and groups that fold
  (only the group you are in opens). The one-tool "Home" group is merged into Markets.

## 1.2.0: home page, bookmarks, seamless switching (2026-12-16)
- **Animated home page** at `/`:
  - a custom canvas background (a drifting gold network over scrolling candlesticks with a glowing price line, which reacts to the mouse);
  - BONREIN letters that rise in and shimmer, a typewriter tagline, count-up stats and a live index ticker;
  - "pick up where you left off", recent bookmarks, and tool-group cards that tilt and reveal on scroll.
  - Animations switch off for reduced-motion users.
- **Bookmarks page** (`#/bookmarks`), stored in SQLite (kind `bookmark`):
  - **🔖 Bookmark** on every tool saves its inputs and result; **🔖 Save view** in World View saves a market or company and its tab.
  - Search, filter, notes, rename, delete and reopen; a reopened tool shows the saved result instantly.
- **Switching between Bonrein and World View** returns you to where you left off:
  - World View keeps a floating **← Bonrein** button on every screen.
  - Each side remembers its page, inputs, result, tab and scroll position.
- **World View button** is redesigned: a rotating gold-and-blue ring, a light sweep, a breathing glow and a spinning globe.
- **No stale styles:** pages, scripts and styles are sent with `Cache-Control: no-cache`, so updates appear without a hard refresh. Unchanged files are still a quick 304.

## 1.1.0: one website (2026-12-16)
- Bonrein is now the home page at `/`. The 3D globe tracker became its **World View** section at `/world` (also `/globe`), opened by a big glassy, animated World View button at the top right (a frosted-glass pill with a light sweep, glowing rim and spinning globe; animation switches off for users who ask their system for reduced motion). `/ib` still opens Bonrein.
- The globe page is renamed "World View · Bonrein" (logo, page title and AI assistant name), and its gold button now reads **← Bonrein home**.
- Added a Bonrein favicon to both pages, which also fixes a 404 for /favicon.ico.
- Checked in headless Edge: all 33 tools ran with no JavaScript or server errors, and navigation works both ways.

## 1.0.0: Bonrein IB Suite (2026-12-15 to 2026-12-16)
A new investment-banking workspace at `/ib`, alongside the existing globe tracker. The tracker itself is unchanged apart from one link button and a one-line startup fix.

### Added
- **Framework:**
  - one tool contract (inputs → result) and one page renderer, shared by 33 tools;
  - a SQLite data cache with stale-data fallback, so pages keep working when Yahoo is unavailable;
  - an offline/demo mode with fictional companies;
  - Ctrl+K tool search, a global company selector, ₹ lakh/crore display, and light and dark themes;
  - Excel, PDF, PowerPoint and PNG exports.
- **Company:** tearsheet, shareholders, financial statements (growth, common-size, CAGR), ratios with 3- and 5-step DuPont.
- **Valuation:**
  - comparable companies with outlier handling and a formula-driven Excel file;
  - precedent transactions with a deal database and import;
  - DCF with a live-formula Excel model, sensitivities and scenarios;
  - LBO, merger accretion/dilution and the football field;
  - dividend discount model, sum of the parts, residual income and EVA, and an IPO pricing helper with SEBI allocation and lot size.
- **Markets:**
  - forecasting (indicators, ARIMA, Holt-Winters, regression, gradient boosting / random forest, optional Prophet, Monte Carlo, a walk-forward backtest against "no change", an ensemble);
  - risk analytics (volatility, beta, Sharpe, Sortino, drawdown, VaR/CVaR);
  - portfolio optimiser (efficient frontier, max-Sharpe and min-variance);
  - competitor tracker (peer groups, rankings, tagged news, alert rules, daily snapshots);
  - market dashboard and earnings calendar.
- **Deals:**
  - deal pipeline (Kanban, Gantt, task templates, stage analytics, bottlenecks, workload, fee pipeline, suggestions);
  - due diligence (Altman Z, Piotroski F, Beneish M, red/amber/green checks, per-deal checklist);
  - pitch book generator;
  - rule-based analyst note.
- **Credit & derivatives:** bond calculator, Black-Scholes with Greeks and implied volatility, credit analysis with synthetic rating, capital structure optimiser.
- **Tools:**
  - Excel upload with cleaning, auto charts, insights, presets and remembered preferences;
  - CAGR calculator;
  - scenario manager (save and load on every tool's toolbar);
  - report scheduler (writes to `reports/`);
  - user profiles;
  - pasting cells from Excel into any table input.
- **Tests and docs:**
  - 164 pytest tests with hand-checked numbers, plus a test that runs every tool on demo data and on a non-existent ticker;
  - Excel cross-checks of the DCF, comps, bond and IRR maths in VALIDATION.md;
  - ARCHITECTURE.md, DECISIONS.md, USER_GUIDE.md.

### Changed
- The globe tracker header has a gold **Bonrein IB Suite →** link.
- `requirements.txt` adds statsmodels, openpyxl, python-pptx, reportlab, xlrd, pytest, httpx, python-multipart, prophet and cmdstanpy (pinned versions).

### Fixed
- `src/forecast.py` started with four stray spaces, which stopped the original app from starting.
