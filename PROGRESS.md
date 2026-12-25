# MISSION progress (branch mission/rounds; earlier work is on main) — resume here
Read MISSION.md, PLAN.md (ticks + Status), DECISIONS.md (Mission section), REPORT.md.
- 2026-12-21: quant pipeline, 20 experiments, sealed final test opened once (ranges 79-81% hold; direction = coin toss) -> EXPERIMENTS.md
- 2026-12-21: vault (SQLCipher), passkey + TOTP, CSRF/CSP/host guards, importers (100k rows 7.3s -> 3.9s), feeds
- 2026-12-21: ledger engine + /me tracker UI (Home/Money/Invest/Plan); 390 tests; screenshots _backup/shots_me_v2
- 2026-12-21: attack review done (2 holes fixed + tests); quant train (2,654 forecasts, 23 markets); World View forecast card; beginner review explained it correctly; fixes: horizon sync, exchange holidays, rounding, wording, phone CSS.
- 2026-12-21 (s3): insurance policies view (cover, yearly premiums, renewals, cash value in net worth, premiums in forward budget); 390 -> 413 tests. Phone widths: /me Invest 444 -> 390 px, IB landing 1284 -> 390, World View 510 -> 390 (forecast card open: 390). Quick add: Add button off-row -> one row on desktop. Shots: _backup/shots_ins
- 2026-12-21 (s3): design pass: IB suite + World View on mission palette (charts validated with dataviz validator, both modes); shots _backup/shots_ib_before vs _after. Honesty: World View pill said LIVE with markets closed -> LIVE/MARKETS CLOSED/STALE; stock note by trade age. 413 -> 415 tests.
- Round 'messy data' (s3): 9 messy statements, 3 imported wrong (decimal comma read 100x, dated Total line counted, US dates half-flipped) -> 0 wrong, each with a warning; 415 -> 422 tests.
- Round 'accessibility' (s3): own audit (contrast, names, focus) over 13 views: 2 real contrast failures (IB light: Ctrl K 2.55:1, tape up/down 3.4:1) -> 0; 0 unnamed controls; focus visible on every Tab stop.
- Round 'beginner' (s3, fresh reviewer): 5 weaknesses + 8 glitches. Fixed: tax pre-fill 9 months -> projected 12 (was Rs 0 shown); crash card one base; sign-in list 20 stale entries + '20788 days ago' -> purged, correct time; quick-add category; planner bars not drawn; forecast card 3 'today' prices -> one anchor; BUY LIST/QUANT wording; forecast first; net-worth spike; phone number wrap. 422 -> 426 tests. Left: globe subtitle legibility, chart label clipping on World View stock charts.
- Round 'slow phone' (s3): 4x CPU + 1.6 Mbps: IB pages useful at 31.7s -> 2.1s (5.2 MB -> 261 KB): static gzip (15.8s) + plotly on first chart; /me 2.4-3.0s; World 0.6s.
- Round 'attacker' (s3, fresh reviewer): 0 critical/high; 5 low/medium proved (sum overflow bricks screens, 500 on big amounts, Infinity breaks Plan, authenticator swap from unlocked session, unicode digits) -> all closed with tests; pip-audit clean. 428 -> 433 tests.
- Round 'first-time setup' (s3): run.bat opened / with no path to the tracker (0 links) -> 'My money' in every section switch + home button; README quick start; new packages pinned.
- Round 'banker' (s3, fresh reviewer, hand calcs): 5 wrong client numbers -> 0: merger mixed INR into USD (-107% vs -39.1%), LBO max price $52.26 vs $40.02, comps Excel median 12.02x vs app 10.36x, DCF football midpoint outside its own range, mid-year Gordon $44.59 vs $46.15. Excel = app to 4 dp in all 6 DCF modes. 434 -> 440 tests.
- Round 'model accuracy' (s3): up-chance was 2-3 pts too hopeful on unseen markets and no screen said so (0% of forecasts) -> 100% / 100% / 86% of 1/5/20-day forecasts state what that chance really came to; the rest say no record exists. Range calibration checked by market/year/width: 78-83% everywhere.
- Round 'speed' (s4): app start to first answer 36.7s -> 14.1s (AI SDK + sklearn loaded on use; cached price panels US 6.9s -> 0.2s; shared strategy checks once, US build 13.4s -> 2.8s); company page 748 KB -> 221 KB gzipped (3.8s -> 1.1s at 1.6 Mbps); 100k-row import 4.6s -> 3.0s, identical output. Found: one 4-byte price file dropped all of China (0 -> 296 stocks). 453 -> 464 tests.
- Round 'missing tests' (s4): 44 tests for untested number-producing code (production 25->65%, backtest 33->59%, readers 73->90%, app 25->35%). Found: 14% of forecast reasons showed raw codes ('idio high') and 2.1% contradicted their number ('rose yesterday' for a fall) -> 0 and 0 after retrain. 464 -> 508 tests.
- All ten round views done once. Second pass started 2026-12-24. second pass through the ten views; only fix what a view really finds.
- Pass 2 'beginner' (s5, own read of all /me screens, both themes, phone + desktop): net-worth axis showed 4 identical labels ('₹15.7 L' x4) -> round, distinct labels (₹15,69,400/500/600); every chart date in India was 1 day early ('today' labelled yesterday; UTC midnight) -> 0, and quick-add defaulted to yesterday before 5:30 am -> local date; tax card 'FY 2025-26 rules · FY 2026-27' and 'Rs 665,000 / 2026-04-01' -> one plain sentence, ₹6,65,000, 1 Apr 2026; phone: badge overflowing the card and dangling '·' -> wrap cleanly. 508 -> 517 tests.
- Pass 2 'messy data' (s5, 9 new files: semicolon+BOM, Dr/Cr suffix, type column, bank preamble+footer, signed xlsx, Excel serial dates, UTF-16 tab, card with CR-only marks, quoted multiline): 2 imported wrong -> 0. Excel serial dates lost every row (0 of 3 -> 3 of 3); a card export marking only payments 'CR' turned Rs 1,685 of spends into income -> spends read as money out, with a warning. 517 -> 522 tests.
- Pass 2 'model accuracy' (s5, saved predictions only): the open question from pass 1 is answered: on US+India walk-forward the up-chance is calibrated (+0.2 pts); on the 21 unseen markets 'each stock's own past rise rate' is just as hopeful (+1.8/+2.2/+4.1 vs model +2.4/+2.4/+4.3 pts), peaking in 2022. The period, not the model; no fix (it would tune on the test). EXPERIMENTS.md.
- Pass 2 'banker' (s5): own check of bond, Black-Scholes, DDM, RI, EVA, SOTP, IPO maths: 0 wrong. Fresh reviewer, hand calcs on precedents/football/credit/risk: 6 wrong -> 0: dividend yield 100x under 1% (AVGO 83% -> 0.82%; RI payout 90% cap -> 31%); max drawdown in risk tables missed a day-1 peak (-3.2% -> -10%); typing 'DCF' in football manual ranges added a row (8 methods, median 46.70 -> 6, 50.25); precedent premium shown as '0.3x' -> 30.0%; IPO band '12 - 14' -> '12.40 - 13.95'; credit rating used an older year when the latest was debt-free (BB -> AAA). 522 -> 530 tests.
- Pass 2 'attacker' (s5, fresh reviewer on the demo server): 1 high + 1 medium proved -> 0. Uploaded text '=WEBSERVICE(...)' came back as a live formula in Excel exports (data could leave when the file is opened) -> every text cell neutralised (0 live formulas from user text; the DCF/comps formulas stay); /api/ib took uploads and edits from any website (no header check) -> X-Bonrein required on every change, as /api/me already did. Held: auth on /api/me, path traversal, stored XSS, logs, TOTP lockout. 530 -> 532 tests.
- Pass 2 'first-time setup' (s5): requirements.txt lacked pdfplumber and casparser, so on a new computer every PDF statement and CAS failed with a vague message -> pinned, plus a test that fails if code imports an unlisted package (it catches the old file). Quick start 2 typed commands -> 0: run.bat makes .venv and installs on first run (tested in a clean folder); a crash loop now stops after 3 tries and shows the log's last lines. 532 -> 534 tests.
- Pass 2 'accessibility' (s5, own audit script checked against planted failures; /me x4 screens, IB home, DCF, World View; both themes, phone + desktop): /me and IB 0 real failures, 0 unnamed controls, nothing wider than 390 px. World View market table 21 -> 0: headers 4.31:1 and 'closed' 2.76:1 (fixed greys) -> theme quiet colour (6.0:1), plus '○ closed' so open/closed differ without colour. 534 -> 536 tests.
- Pass 2 'speed' (s5): clean start, warm cache: markets ready in 2.6-3.0s (the 20s seen earlier was the test suite competing for CPU). Nothing to fix.
- Pass 2 'slow phone' (s5): compressed page code /me 23 KB, IB 17+8 KB, World 29 KB; no regression since pass 1. Nothing to fix.
- Pass 2 'missing tests' (s5): the model-choice rule (quant/report.py, 0% covered) now tested, including that the committed chosen.json is what the rule gives on the logged experiments; tracker edit/delete of transactions (net worth to the paisa), journal price lookup (weekend -> next close, never outside the cache) and stress-route refusals tested. No new bugs. 536 -> 543 tests.
- Pass 3 'messy data' (s5, text PDFs): 4 files, 3 wrong -> 0: newest-first PDFs turned a Rs 75,000 salary into spending (both orders tried, the one whose balances reconcile wins); a first row with no opening balance was always money out (deposit/salary/refund words now decide). 543 -> 546 tests.
- Pass 3 'beginner' (s5, fresh 'never bought a share' reviewer): Home desktop stuck on its skeleton while Yahoo was slow -> cached values first, live refresh after (no redraw unless a number changes); phone transactions split words ('De c 20 26', 'AMAZ ON') -> date under the description, table fits 390 px (334/334); FD Rs 2,07,983 on Home vs Rs 2,00,000 on Invest -> same value, entered amount beside it; crash replay 'fell 28.5% (Rs 71,211)' priced the gold bond at cost while the screen showed Rs 3.49 L -> same prices as the screen, base stated; demat/gold accounts showed Rs 0.00 -> link to their holdings; a Rs 108 dip filled the chart -> axis spans at least 2% of the value; header 'Prices delayed' beside 'Market closed' badges -> agrees; prices to 4 decimals -> 2; '▼ 14 months late' -> '⚠'. 546 -> 547 tests.
- Gap found (s5): Outcome 5's 'encrypted in transit (TLS 1.3)' was ticked in PLAN.md but run_secure.bat never existed. Built: tracker/tls.py (a certificate authority name-constrained to this computer's own names and Wi-Fi addresses, its key never stored; server cert 397 days, remade when the address changes) + tracker/secure_server.py (TLS 1.3 only: a TLS 1.2 client is refused) + run_secure.bat. Over Wi-Fi only /me is served (IB suite and World View 403), never plain HTTP; HSTS only for the Wi-Fi name. Real app checked over HTTPS on this computer. 547 -> 552 tests. Broker API set aside at your request (2026-12-24).
- Pass 3 'attacker' (s5, fresh reviewer on the new Wi-Fi mode): 2 holes -> 0. '/static/me.css/../ib.html' (and %2f, %5c, %2e%2e forms) passed the Wi-Fi prefix check and served the IB suite and World View pages to the phone -> exact file list, encoded/dotted/back-slashed paths refused; before first setup a device on the Wi-Fi could register its own authenticator and own the vault -> first-run setup only from this computer. Both attacks replayed as tests that fail on the old code. Held: TLS 1.3 only, CA name constraint, HSTS, proxy-header spoofing, X-Bonrein on every write, Excel formula neutralising. 552 -> 554 tests.
- Pass 3 'banker' (s5, fresh reviewer, screens never hand-checked before): 7 wrong -> 0. Forecast backtest chose the ARIMA order on data that included its test windows (DEMO-B hit rate 75% -> honest 58%); a no-change forecast scored 41.7% 'direction' from float noise -> N/A; quarterly DuPont ROE was one quarter's 7.2% beside the ratio table's annual 29% -> 28.8%; EPS CAGR in whole dollars ($2 -> $3 beside 7.87%) -> $1.99 -> $2.70; scenario table showed an INR company as $1,450 / $1.7T -> one table per currency; tearsheet Excel/PDF key data 0.018 for 1.8% and 25,000.00 employees -> row formats; EUR/GBP prices printed with $ -> real symbols (Excel too). 554 -> 561 tests. Also: dashboard 1Y blank on Mondays (one year of bars has no close 365 days back) -> 2 years fetched; optimiser crashed on lowercase tickers and silently dropped mismatched weights -> upper-cased, warning shown. 561 -> 563 tests.
- Pass 3 'accessibility' (s5): tracker 16 screen/theme/size combinations 0 contrast fails, 0 unnamed controls, 0 overflow (same as pass 2). Keyboard: 2 tab stops with no visible focus (company box, World View search) and 4 more inputs relying on a 1 px border colour -> 3 px focus ring everywhere; 0 of 116 tab stops on /me, /ib, / and /world now lack a visible focus mark. Landing contrast flags checked on screen: white on a dark animated background (checker can't see it), no change. 563 -> 564 tests.
- Second pass through all ten views done (2026-12-24): 7 of 10 found real problems (19 fixed), speed and slow phone found nothing, model accuracy answered its open question. NEXT: a third pass only where pass 2 found something (beginner, banker, attacker, messy data, accessibility, first-time setup); the mission ends when a full pass finds nothing.
- OLD: improvement rounds (beginner, banker, attacker, slow phone, messy data, model accuracy, speed, accessibility, first-time setup, missing tests); design pass on IB pages.
- OLD NEXT (done): re-check World View phone width (last fix: #trail overflow, unverified); rerun full suite when CPU idle (one timing test flaked during training); insurance view; design pass on IB pages; improvement rounds.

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

## Final sweep (2026-12-25)
- [x] Messy-data and attacker probes (see CHANGELOG 1.6.0): 2 bugs found and fixed with tests (`tests/test_final_sweep.py`, `tests/test_me_screens.py`)
- [x] Coverage run (`coverage run -m pytest`): finance packages 78-92%; lowest are the older `src/` World View modules
- [x] README, demo GIF, INTERVIEW_GUIDE.md, LEARN_PYTHON.md, Power BI kit

## Next step
All sections done (2026-12-16). Possible further quality passes: more live-data spot checks of Indian statements, a Word (.docx) export for the analyst note, and segment data import for SOTP.
