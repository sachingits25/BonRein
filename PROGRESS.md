# Bonrein IB Suite: progress

Resume rule: read this file, DECISIONS.md and BLOCKERS.md first. Tick a module only when the definition of done is met
(reachable at /ib, works live + manual/uploaded, pytest passes, Excel export, original app works, committed).

## Section 1: understand the existing app
- [x] Explore project, run smoke test
- [x] ARCHITECTURE.md
- [x] git init + baseline commit
- [x] PROGRESS.md / DECISIONS.md / BLOCKERS.md

## Section 3: core modules
- [x] M0 Framework: core types, registry, API router, /ib page, generic renderer, Excel export
- [x] M1 Data foundation: data layer, SQLite cache, ticker search/suffix/currency, fallbacks, demo data
- [x] M2 Company tearsheet (+ PDF and Excel export)
- [x] M3 Financial statements, ratios, DuPont, trends, CAGR calculator
- [x] M4 Excel upload + auto charts + preferences + presets + insights + chart pack export
- [x] M5 Comparable companies
- [x] M6 Precedent transactions (deal DB + sample data)
- [x] M7 DCF (WACC, TV both methods, sensitivities, scenarios, Excel with formulas)
- [x] M8 LBO
- [x] M9 Merger model (accretion/dilution)
- [x] M10 Football field
- [x] M11 Stock forecasting (indicators, ARIMA, Holt-Winters, regression, Monte Carlo, ML, walk-forward backtest, ensemble)
- [x] M12 Risk and portfolio analytics
- [x] M13 Competitor tracker (peer groups, news tags, alerts, snapshots)
- [x] M14 Deal pipeline (CRUD, Kanban, Gantt, tasks, analytics, suggestions)
- [x] M15 Due diligence / red-flag scanner + DD checklist
- [x] M16 Market dashboard
- [x] M17 Pitch book (PowerPoint, PDF, Excel)

## Section 4: integration polish
- [x] Branding + navigation, link from original tracker
- [x] Global ticker selector
- [x] Spinners, caching, performance
- [x] Light/dark charts
- [x] Demo mode

## Section 5: stretch
- [x] DDM  - [x] SOTP  - [x] Residual income / EVA  - [x] IPO helper  - [x] Credit analysis
- [x] Capital structure optimiser  - [x] Bond calculator  - [x] Black-Scholes  - [x] Earnings calendar
- [x] Holders view  - [x] Scenario manager  - [x] Analyst note generator  - [x] Report scheduler
- [x] User profiles  - [x] Keyboard shortcuts / quick search

## Section 6: quality loop
- [x] Edge-case tests  - [x] VALIDATION.md  - [x] Refactor (shared run_with_prefill)  - [x] Help text (test checks every tool and field)
- [x] README section, USER_GUIDE.md, CHANGELOG.md

## Next step
All sections done (2026-12-16). Possible further quality passes: more live-data spot checks of Indian statements, a Word (.docx) export for the analyst note, and segment data import for SOTP.
