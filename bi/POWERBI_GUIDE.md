# Bonrein Markets dashboard in Power BI (about 45 minutes)

A four-page Power BI dashboard built from Bonrein's own data. It is a second portfolio piece that shows the skills analyst job listings ask for: data modelling, DAX measures, and clear visuals. Everything here also works in Tableau (see the end).

**What you'll build**
1. **Market overview:** market cap by country and sector, a top-companies table, valuation ratios.
2. **Performance:** monthly returns over time, best and worst sectors, a drawdown chart, slicers for market, sector and years.
3. **Forecast monitor:** today's chance of a rise and 80% price ranges, next to the model's tested accuracy.
4. **Company drill-through:** right-click any company to open its own page.

---

## Step 1: export the data (2 minutes)
```
cd C:\Users\usain\yfinance
.venv\Scripts\python bi\export_bi.py
```
This creates `bi\data\` with six CSV files:

| File | Rows | One row is… |
|---|---|---|
| `dim_company.csv` | ~2,700 | a company: name, market, sector, industry, P/E, P/B, ROE, margin, beta… |
| `dim_market.csv` | 23 | a market: country, currency, benchmark index |
| `fact_monthly.csv` | ~750,000 | a company-month: close, monthly return, volume (full history) |
| `fact_daily_1y.csv` | ~680,000 | a company-day for the last year |
| `fact_forecast.csv` | ~2,650 | today's forecast for a stock: chance up and low/mid/high price at 1, 5, 20 days |
| `fact_model_test.csv` | 3 | the model's sealed-test scores per horizon |

## Step 2: load it into Power BI (5 minutes)
1. Install **Power BI Desktop** (free, from the Microsoft Store).
2. **Home → Get data → Text/CSV**. Load all six files from `bi\data\`. Choose **Load**, not Transform.
3. In **Power Query** (Home → Transform data), check the types: `month_end` and `date` are **Date**; returns, prices and ratios are **Decimal number**; `ticker` and `market` are **Text**. Close & Apply.

## Step 3: the data model (5 minutes)
Open **Model view** and make these relationships (all *many-to-one*, single direction, from fact to dimension):

```
fact_monthly[ticker]   ─►  dim_company[ticker]
fact_daily_1y[ticker]  ─►  dim_company[ticker]
fact_forecast[ticker]  ─►  dim_company[ticker]
dim_company[market]    ─►  dim_market[market]
```
This is a **star schema**: facts (numbers that happen over time) in the middle, dimensions (descriptions) around them. Say that phrase in interviews.

Add a **date table**: Modeling → New table:
```DAX
Calendar = ADDCOLUMNS(
    CALENDAR(DATE(1990,1,1), DATE(2026,12,31)),
    "Year", YEAR([Date]),
    "Month", FORMAT([Date], "MMM yyyy"),
    "MonthNo", YEAR([Date]) * 100 + MONTH([Date])
)
```
Mark it as a date table (Table tools → Mark as date table), relate `Calendar[Date]` → `fact_monthly[month_end]`, and sort `Month` by `MonthNo`.

## Step 4: DAX measures (10 minutes)
Create a blank table called `_Measures` (Enter data → OK) to keep them together. Then New measure for each:

```DAX
Companies = DISTINCTCOUNT(dim_company[ticker])

Avg Monthly Return = AVERAGE(fact_monthly[monthly_return])

Median P/E = MEDIAN(dim_company[pe_trailing])

-- compounding: (1+r1)(1+r2)... - 1, the right way to add up returns over time
Cumulative Return =
    PRODUCTX(fact_monthly, 1 + fact_monthly[monthly_return]) - 1

-- share of months that were up: a simple "hit rate"
% Up Months =
    DIVIDE(COUNTROWS(FILTER(fact_monthly, fact_monthly[monthly_return] > 0)), COUNTROWS(fact_monthly))

-- annualised volatility from monthly returns (sqrt of 12 months)
Volatility (ann.) = STDEV.S(fact_monthly[monthly_return]) * SQRT(12)

-- return per unit of risk (a simple Sharpe ratio with a zero risk-free rate)
Return / Risk =
    DIVIDE([Avg Monthly Return] * 12, [Volatility (ann.)])

Avg Chance Up 20d = AVERAGE(fact_forecast[chance_up_20d])

-- the model's edge over just quoting each stock's usual chance
Model Edge 20d (pts) =
    (AVERAGE(fact_forecast[chance_up_20d]) - AVERAGE(fact_forecast[usual_chance_up_20d])) * 100

Range Width 20d % =
    AVERAGEX(fact_forecast, DIVIDE(fact_forecast[price_high_20d] - fact_forecast[price_low_20d], fact_forecast[close]))

Tested Accuracy 20d =
    CALCULATE(MAX(fact_model_test[direction_accuracy]), fact_model_test[horizon_days] = 20)

Always-Up Accuracy 20d =
    CALCULATE(MAX(fact_model_test[always_up_accuracy]), fact_model_test[horizon_days] = 20)
```
Format returns, chances and accuracy as **Percentage** with 1 decimal.

> **Currency warning (a good point to mention):** `market_cap_local` is in each market's own currency, so never add US and Indian market caps together. Compare within one market, or add an FX table to convert to USD. That would make a nice extension.

## Step 5: build the pages (20 minutes)
Use a dark theme to match Bonrein: View → Themes → choose a dark one, or Customize current theme with background `#0B0B0C`, text `#F2F2F2` and accent `#D4AF37` (gold).

**Page 1: Market overview**
- Slicers: `dim_market[country]`, `dim_company[sector]`.
- Cards: `Companies`, `Median P/E`, `Avg Monthly Return`.
- Treemap: Category `sector`, Values sum of `market_cap_local` (filter to one market!).
- Table: name, sector, market cap, P/E, ROE, profit margin, sorted by market cap. Add data bars to market cap.
- Scatter: X `pe_trailing`, Y `roe`, Size `market_cap_local`, Legend `sector`. "Which sectors are cheap for their profitability?"

**Page 2: Performance**
- Slicer: `Calendar[Year]` (between).
- Line chart: X `Calendar[Month]`, Y `Avg Monthly Return`, Legend `dim_market[country]` (pick 3-4 countries).
- Bar chart: `sector` by `Cumulative Return`, sorted.
- Matrix: rows `sector`, columns `Calendar[Year]`, values `Avg Monthly Return`, with conditional formatting (a background colour scale, red to green). This is a classic analyst heatmap.
- Cards: `Volatility (ann.)`, `Return / Risk`, `% Up Months`.

**Page 3: Forecast monitor (be honest)**
- Cards: `Tested Accuracy 20d` next to `Always-Up Accuracy 20d`, with a text box: *"The direction call matches 'always up' on 553,211 unseen predictions. Trust the range, not the direction."*
- Table from `fact_forecast`: ticker, name, close, `price_low_20d`, `price_mid_20d`, `price_high_20d`, `chance_up_20d`.
- Histogram: `chance_up_20d` binned (right-click the field → New group → bins of 0.02). Most stocks sit near 50-55%, which is itself the story.
- Clustered column from `fact_model_test`: `horizon_days` with `direction_accuracy` vs `always_up_accuracy`.

**Page 4: Company drill-through**
- Add `dim_company[name]` to the **Drill-through** well.
- Line chart of `fact_daily_1y[close]` by `date`, cards for P/E, beta and dividend yield, the forecast range as three cards, and the `industry` and `city` text.
- Now right-clicking a company anywhere → Drill through → Company.

## Step 6: polish and publish
- Add a title bar on each page and the line *"Data: Yahoo Finance via Bonrein. Educational, not investment advice."*
- Save as `Bonrein_Markets.pbix`.
- For your portfolio: **File → Export → PDF**, take screenshots for LinkedIn, and add them to the Bonrein README. (Publishing to the web needs a Power BI account, and "Publish to web" makes it public.)
- To refresh later: rerun `bi\export_bi.py`, then Home → **Refresh** in Power BI.

## Interview talking points
- "I modelled it as a **star schema** with a proper date table, so the time-intelligence measures work."
- "Returns are **compounded** with PRODUCTX, not summed, and volatility is annualised with √12."
- "I didn't mix currencies: market caps are only compared within one market."
- "The forecast page shows the model's sealed-test accuracy next to the naive baseline, so nobody over-reads it."

## Doing it in Tableau instead
Connect → Text file → `fact_monthly.csv`, then add the others with **Relationships** on `ticker` (and `market` for `dim_market`). Calculated fields:
- Cumulative return: `EXP(WINDOW_SUM(LN(1 + [Monthly Return]))) - 1` (a table calculation along month)
- Volatility: `STDEV([Monthly Return]) * SQRT(12)`
The same four sheets work as dashboards, and **Tableau Public** (free) can host it online.
