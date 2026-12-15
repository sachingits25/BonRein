# Changelog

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
