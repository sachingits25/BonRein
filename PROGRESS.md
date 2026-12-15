# Bonrein IB Suite: progress

Resume rule: read this file, DECISIONS.md and BLOCKERS.md first. Tick a module only when the definition of done is met
(reachable at /ib, works live + manual/uploaded, pytest passes, Excel export, original app works, committed).

## Section 1: understand the existing app
- [x] Explore project, run smoke test
- [x] ARCHITECTURE.md
- [x] git init + baseline commit
- [x] PROGRESS.md / DECISIONS.md / BLOCKERS.md

## Section 3: core modules
- [ ] M0 Framework: core types, registry, API router, /ib page, generic renderer, Excel export
- [ ] M1 Data foundation: data layer, SQLite cache, ticker search/suffix/currency, fallbacks, demo data
- [ ] M2 Company tearsheet (+ PDF and Excel export)
- [ ] M3 Financial statements, ratios, DuPont, trends, CAGR calculator
- [ ] M4 Excel upload + auto charts + preferences + presets + insights + chart pack export
- [ ] M5 Comparable companies
- [ ] M6 Precedent transactions (deal DB + sample data)
- [ ] M7 DCF (WACC, TV both methods, sensitivities, scenarios, Excel with formulas)
- [ ] M8 LBO
- [ ] M9 Merger model (accretion/dilution)
- [ ] M10 Football field
- [ ] M11 Stock forecasting (indicators, ARIMA, Holt-Winters, regression, Monte Carlo, ML, walk-forward backtest, ensemble)
- [ ] M12 Risk and portfolio analytics
- [ ] M13 Competitor tracker (peer groups, news tags, alerts, snapshots)
- [ ] M14 Deal pipeline (CRUD, Kanban, Gantt, tasks, analytics, suggestions)
- [ ] M15 Due diligence / red-flag scanner + DD checklist
- [ ] M16 Market dashboard
- [ ] M17 Pitch book (PowerPoint, PDF, Excel)

## Section 4: integration polish
- [ ] Branding + navigation, link from original tracker
- [ ] Global ticker selector
- [ ] Spinners, caching, performance
- [ ] Light/dark charts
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
Build M0 + M1.
