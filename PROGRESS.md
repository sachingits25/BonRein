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
- [ ] Spinners, caching, performance
- [x] Light/dark charts
- [ ] Demo mode

## Section 5: stretch
- [ ] DDM  - [ ] SOTP  - [ ] Residual income / EVA  - [ ] IPO helper  - [ ] Credit analysis
- [ ] Capital structure optimiser  - [ ] Bond calculator  - [ ] Black-Scholes  - [ ] Earnings calendar
- [ ] Holders view  - [ ] Scenario manager  - [ ] Analyst note generator  - [ ] Report scheduler
- [ ] User profiles  - [ ] Keyboard shortcuts / quick search

## Section 6: quality loop
- [ ] Edge-case tests  - [ ] VALIDATION.md  - [ ] Refactor  - [ ] Help text
- [ ] README section, USER_GUIDE.md, CHANGELOG.md

## Next step
Section 4: verify spinners/performance and demo mode end to end. Then Section 5 stretch (stretch.py, fixed_income.py, workspace.py), then Section 6.
