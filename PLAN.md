# PLAN (branch `mission/pro-tracker`)

Read MISSION.md first. Highest value first; each line is a commit-sized piece. Tick when proven (test output or screenshot).

## 0. Setup
- [x] Backup in `_backup/2026-12-21` (git-ignored), MISSION.md, branch, baseline commit
- [x] Baseline: 182 tests pass; screenshots in `_backup/shots_before` (phone layouts broken)

## 1. Forecast model you can trust (Outcome 1) — runs in the background while other work goes on
- [x] `src/quant/` pipeline: leak audit of old code, panel with 1/5/20-day targets, purged walk-forward with a gap
- [x] Baselines: no change, always up, last week's direction continues, historical drift
- [x] Quantiles 10/50/90: compare (a) vol-scaled empirical, (b) GBM quantile regression, (c) conformal-calibrated; target 80% coverage 75-85%
- [x] 15+ logged experiments (features x models), chosen on validation only → `data/quant/experiments.csv` + EXPERIMENTS.md
- [x] Final test opened once on untouched data: 21 markets never used by any model (1,600 stocks), 2020-2026
- [x] One command: `python -m quant walkforward`; app shows model vs baselines and admits when it loses

## 2. Privacy and security foundation (Outcome 5) — before any personal data exists
- [x] Encrypted store: AES-256-GCM, key in Windows Credential Manager (keyring); compare with alternatives
- [x] Accounts: passkey (WebAuthn) + authenticator app (TOTP), sessions, auto-lock, device list, per-user isolation
- [x] Hide amounts, export everything, delete everything, consent record, 1-year access log, breach-report template
- [x] Loopback-only server, TLS 1.3 mode, security headers, CSRF, no secrets in logs/URLs; pip-audit
- [x] Fresh subagent attack; fix and test every serious hole (2 holes, each with a test)

## 3. One tracker for everything (Outcome 4), 5 screens in Bonrein (light theme)
- [x] Home: net worth, "since you last looked", goal impact, freshness badges
- [x] Money: accounts, transactions, 5-second add (works offline), CSV/PDF/CAS import without duplicates
- [x] Invest: stocks, MFs (AMFI NAV), FDs, PPF/EPF, gold, insurance policies (cover, premiums, renewals); stress replay 2008/2020
- [~] Plan: goals, forward budget, subscriptions, tax, decision journal scored against the model
- [ ] Pro: company profile, comps, DCF, deals, watchlists (existing IB suite, reached through the command bar)
- [x] Feed adapters (stocks with broker-WebSocket slot + Yahoo backup, AMFI, FX, gold, indices, India VIX, announcements, results, RBI, news); recorded-data tests
- [x] Hand-checked sample totals to the rupee; first useful screen in under 2 minutes from one file

## 4. Forecast that feels alive (Outcome 2)
- [x] Animated chart (draw-in, today marker, range opening day by day, scrub/hover, replay, live last point), globe turns to the exchange
- [x] Explanation order: range → how sure → Rs 10,000 → 3 reasons → what could go wrong → track record; Simple / Pro views
- [x] Fresh "never bought a share" subagent explains it correctly

## 5. Design (Outcome 3)
- [ ] Tokens for dark (Quant Globe) and light (Bonrein); tabular digits; motion timings; reduced motion
- [ ] Phone and desktop layouts for every screen; loading / empty / error / offline / market-closed states
- [ ] Up/down shown with arrows and signs, not colour alone

## 6. Improvement rounds (after all five)
beginner, banker, attacker, slow phone, messy data, model accuracy, speed, accessibility, first-time setup, missing tests

## Status (2026-12-21, evening)
- Done: sections 1 (except the app's forecast screen), 2 (except the fresh-subagent attack), 3 core (tracker at /me).
- [~] Invest: insurance policies only as assets (no premium/renewal view yet). Plan: tax estimate done (new vs old regime).
- Forecast card built (World View) + `python -m quant train` (running).
- Next (old): `python -m quant train` (today's forecasts for the app) -> Outcome 2 forecast screen -> attack review -> beginner review -> design pass on the IB/World screens.
