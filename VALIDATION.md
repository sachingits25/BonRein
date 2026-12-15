# Validation

Cross-checks of the models against hand calculations and against Microsoft Excel.

## Hand-checked numbers (in the test suite)
| Model | Check | Expected | Where |
|---|---|---|---|
| CAGR | 100 → 200 over 5 years | 2^(1/5) − 1 = 14.87% | tests/test_statements.py |
| Ratios | toy company: current 2.0x, quick 1.6x, ROE 16.875%, ROCE 200/1,750, CCC 60.8 + 43.8 − 54.75 days | exact | tests/test_statements.py |
| DuPont | 3-step and 5-step multiply back to ROE 16.875% | exact | tests/test_statements.py |
| Comps | EV/EBITDA 10x × EBITDA 200 − net debt 300, ÷ 50 shares | 34.00 per share | tests/test_comps.py |
| DCF | revenue 100, 10% growth, 20% EBIT margin, WACC 10%: FCFF 15.5 / 17.05 / 18.755, each PV 14.09; Gordon TV 239.13; value per share 17.19 | exact | tests/test_dcf.py |
| CAPM / WACC | 4% + 1.2 × 5% = 10%; 60/40 weights with 5% debt at 25% tax = 7.5% | exact | tests/test_dcf.py |
| LBO | 800 EV, 400 debt at 10%, FCF 100: debt 400 → 340 → 274 → 201.4 → 121.54 → 33.694 with cash sweep; no-sweep case MOIC 1.75x, IRR 1.75^(1/5) − 1 | exact | tests/test_lbo.py |
| IRR | [−100, 30, 40, 50] | 8.896% | tests/test_lbo.py |
| Merger | 25 new shares at 50 for 1,250; pro forma EPS 580 ÷ 125 = 4.64 vs 5.00 → −7.2% dilutive; break-even synergies 60 | exact | tests/test_merger.py |
| Indicators | EMA(3) of 1, 2, 3 = 1, 1.5, 2.25; RSI of a falling series = 0; Bollinger(3) of 1, 2, 3 upper = 2 + 2√(2/3); ATR of constant 2-point ranges = 2 | exact | tests/test_forecasting.py |
| Risk | beta of 2 × market = 2; drawdown of 100, 120, 90, 130 = 0, 0, −25%, 0; two uncorrelated assets (var 4%, 1%): min-variance weights 20/80, max-Sharpe (μ 10%, 5%) 1/3, 2/3 | exact | tests/test_risk.py |
| VaR / CVaR | 10 losses of −10% in 100 days: 95% VaR = CVaR = 10%; parametric VaR = −(μ − 1.645σ) | exact | tests/test_risk.py |
| Altman Z | toy company: 1.2(480/2100) + 1.4(600/2100) + 3.3(200/2100) + 0.6(3000/1000) + 1.0(1200/2100) = 3.36 (Safe) | exact | tests/test_diligence.py |
| Piotroski F | toy company passes all 9 tests; dilution + CFO < NI → 7 | exact | tests/test_diligence.py |
| Beneish M | all eight indices computed by hand for the toy company | exact | tests/test_diligence.py |
| Pipeline | stage history → average 15 days in Pitch, 30 in Mandate; fee 1,000 × 2% × 75% = 15 | exact | tests/test_pipeline.py |
| DDM | Gordon: 2 × 1.05 ÷ (10% − 5%) = 42; two-stage with g1 = g2 equals Gordon | exact | tests/test_stretch.py |
| Residual income | book 100, ROE 15%, ke 10%, payout 50%, 2 years, flat terminal = 100 + 5/1.1 + 5.375/1.21 + 53.75/1.21; ROE = ke → value = book | exact | tests/test_stretch.py |
| SOTP | 100 × 9 + 50 × 20 = 1,900 EV; (1,900 − 300 + 100) × 90% ÷ 10 = 153 per share | exact | tests/test_stretch.py |
| IPO | fair 20/share, 10% discount → 18; 360 fresh ÷ 18 = 20 new shares; float 30/120; lot at ₹500 = 28 | exact | tests/test_stretch.py |
| Bonds | 5-year 5% annual at 6% = 957.88; zero-coupon duration = maturity; coupon = yield → par | exact | tests/test_fixed_income.py |
| Black-Scholes | S = K = 100, T = 1, r = 5%, σ = 20%: call 10.4506, put 5.5735, delta 0.6368, gamma 0.01876, vega 0.3752 (Hull's textbook values); put-call parity with dividends; implied vol recovers 20% | 4 dp | tests/test_fixed_income.py |
| Capital structure | no debt → WACC = cost of equity 9%; levered beta 1 + 0.75 × 0.3/0.7; rating consistent with its own interest | exact | tests/test_fixed_income.py |
| Scheduler | slot logic for daily, weekday, weekly and monthly runs; a report is not produced twice for one slot | exact | tests/test_workspace.py |

## Excel recalculation check (2026-12-15)
The DCF and comps workbooks were opened in Microsoft Excel (Office 16, via COM), fully recalculated, and compared with Python:

| Workbook | Python | Excel |
|---|---|---|
| DCF, Gordon growth: value per share | 44.0882400549 | 44.0882400549 |
| DCF, exit multiple: value per share | 52.3504654461 | 52.3504654461 |
| DCF, average of both + mid-year: value per share | 48.7162846910 | 48.7162846910 |
| DCF sensitivity centre cell (WACC × g) | 44.0882400549 / 44.5851719954 (mid-year) | same |
| Comps: implied value per share, EV/EBITDA median | 45.1454545455 | 45.1454545455 |

## Excel built-in functions check (2026-12-16)
Bond and IRR maths compared with Excel's own functions (Office 16, via COM). The bond settles on 15 Apr 2025, matures on 15 Jul 2027, pays 8% semi-annually, 30/360 basis, so 2.25 years remain and half a coupon period has passed.

| Check | Python | Excel |
|---|---|---|
| Clean price at 7% yield (`PRICE`) | 102.03164287949427 | 102.03164287949429 |
| Macaulay duration (`DURATION`) | 2.06731234095176 | 2.06731234095176 |
| Modified duration (`MDURATION`) | 1.9974032279727152 | 1.9974032279727152 |
| Yield at a clean price of 98.5 (`YIELD`) | 0.08738089918189944 | 0.087380899181899369 |
| IRR of −100, 0, 0, 0, 0, 210 (`IRR`) | 0.1599622586539493 | 0.15996225865389913 |
| IRR of −500, 20, 30, 40, 50, 900 (`IRR`) | 0.1705956898462132 | 0.17059568984579188 |

## Whole-suite checks
- tests/test_all_tools.py runs every registered tool the way the page does (prefill, then run) on demo data and on a ticker that does not exist: each one returns a result that serialises and exports, or a plain-English error.
- Live runs on 2026-12-15/16 (AAPL, MSFT, RELIANCE.NS, TCS.NS, TATASTEEL.NS, HDFCBANK.NS, ITC.NS) returned sensible values, e.g. AAPL beta 1.14 vs the S&P 500, max drawdown −33%; Tata Steel synthetic rating A− at 3.2x interest cover with Altman Z 1.71 (grey/distress border).
