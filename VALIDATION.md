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

## Excel recalculation check (2026-12-15)
The DCF and comps workbooks were opened in Microsoft Excel (Office 16, via COM), fully recalculated, and compared with Python:

| Workbook | Python | Excel |
|---|---|---|
| DCF, Gordon growth: value per share | 44.0882400549 | 44.0882400549 |
| DCF, exit multiple: value per share | 52.3504654461 | 52.3504654461 |
| DCF, average of both + mid-year: value per share | 48.7162846910 | 48.7162846910 |
| DCF sensitivity centre cell (WACC × g) | 44.0882400549 / 44.5851719954 (mid-year) | same |
| Comps: implied value per share, EV/EBITDA median | 45.1454545455 | 45.1454545455 |
