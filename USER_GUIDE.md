# Bonrein IB Suite: user guide

Bonrein is an investment-banking workspace that runs on your own computer. It needs no API keys and sends nothing anywhere except requests for market data to Yahoo Finance.

*For educational and analytical use only. Not investment advice.*

## Start it
1. Double-click `run.bat` (or run `.venv\Scripts\python -m uvicorn app:app --app-dir src --port 8000`).
2. Open http://localhost:8000 (`run.bat` does this for you). You land on the animated Bonrein home page: live index ticker, "pick up where you left off", your recent bookmarks and every tool group. Click the **BONREIN** logo at any time to come back to it.
3. **World View** (the animated button at the top right of every page) opens the live 3D globe at http://localhost:8000/world. Its floating **← Bonrein** button (bottom left, on every globe screen, including company pages) takes you back to the exact page you left, with your inputs, result and scroll position. Going to World View again reopens the same market or company, tab and scroll.
4. **Bookmarks:** press **🔖 Bookmark** in any tool's toolbar to save the tool, its inputs and the result on screen. In World View, press **🔖 Save view** to save a market or company (with the open tab). Everything is listed on the **🔖 Bookmarks** page (top bar), where you can search, filter, add notes, rename, delete and reopen. Bookmarks are stored in the app's database (`data/bonrein.db`), so they survive closing the browser or restarting the computer. Old /ib links still work.

## The screen
- **Top bar**
  - **Company:** type a name or ticker. Indian stocks end in `.NS` (NSE) or `.BO` (BSE), e.g. `RELIANCE.NS`; US stocks have no suffix. The company you pick carries over to every page.
  - **⌕ Tools (Ctrl+K):** jump to any tool by typing its name.
  - **₹ Cr:** show Indian amounts in lakh/crore (₹1 Cr = ₹10 million) instead of millions/billions.
  - **Offline:** use the saved data and demo companies (DEMO, DEMO-A…DEMO-E, DEMOIN.NS). These companies are fictional, so every page works without internet.
  - **◐:** switch between dark and light themes.
- **Left menu:** tools grouped by Home, Company, Valuation, Markets, Deals, Credit & derivatives and Tools.
- **Inputs:** every number can be edited. Hover a **?** to see what an input means. Percentages are typed as percentages (8 means 8%). Big numbers accept commas and ₹/$ signs. Your inputs are remembered per page.
- **Toolbar**
  - **Run ▸** (Ctrl+Enter).
  - **↻ Load company data:** fill the inputs from live data.
  - **Reset inputs.**
  - **☆ Save scenario / Load scenario:** save named input sets such as Base, Bull and Bear.
  - **Excel / PDF / PowerPoint** downloads.
- **Results:** headline figures, notes, charts (each with **⬇ PNG**) and tables (click a header to sort; **⬇ Excel** per table).

## A typical valuation in ten minutes
1. **Company tearsheet**: price, market cap, multiples, business description and the price chart.
2. **Financial statements** and **Ratios & DuPont**: five years of income statement, balance sheet and cash flow; growth, common-size, ratio and DuPont tables.
3. **Comparable companies**: peers are suggested from the same industry and country (edit the list). You get EV/EBITDA, P/E and other multiples with median, mean and quartiles, and outliers are flagged and left out. The implied value per share comes from the peer medians. The Excel file uses live MEDIAN/QUARTILE formulas.
4. **Precedent transactions**: a deal database. The sample deals are fictional and marked "Sample:"; replace them with real deals or import a spreadsheet. Filter it, then read off the implied value from deal multiples.
5. **DCF valuation**: click *Load company data* for history-based assumptions, then adjust growth, margins, capex, WACC inputs and the terminal method. Includes WACC × growth sensitivities and base/bull/bear scenarios. **The Excel download is a working model**: change a yellow assumption and every number recalculates.
6. **LBO model** and **Merger model**: returns to a buyout investor, and whether a deal raises or lowers the buyer's earnings per share.
7. **Football field**: every method's value range on one chart against today's price. Dividend discount and residual income are optional extra methods.
8. **Pitch book generator**: one click builds a branded PowerPoint deck, the same as a PDF, and all tables in one Excel workbook. You can upload your own .pptx template.

## Other tools
- **Market dashboard:**
  - indices, USD/INR, gold, crude and the US 10-year yield;
  - your watchlist with gainers and losers;
  - a sector heatmap (India or US);
  - links to every tool, recent deals and alerts.
- **Stock forecasting:**
  - technical indicators;
  - several models (ARIMA, Holt-Winters, regression, machine learning, optional Prophet);
  - a Monte Carlo price range;
  - a walk-forward backtest that compares each model with "no change". Most models do not beat it, and the page says so.
- **Risk analytics / Portfolio optimiser:**
  - volatility, beta vs the Nifty 50 or S&P 500, Sharpe, Sortino, drawdowns and VaR/CVaR;
  - correlations, the efficient frontier, and maximum-Sharpe and minimum-variance weights.
- **Competitor tracker:**
  - saved peer groups with performance rebased to 100;
  - multiples, margins and growth with rankings;
  - news tagged Results / Acquisition / Rating / Expansion / Management change;
  - alert rules (e.g. any company moving more than 5% in a day);
  - a daily snapshot history.
- **Earnings calendar** and **Shareholders:**
  - next results dates and the record of beating or missing estimates;
  - insider and institutional ownership. Yahoo rarely has Indian shareholding data, so type the shareholding pattern from the exchange filing.
- **Deal pipeline:**
  - deals and tasks in editable tables;
  - a Kanban board (drag a card to change stage), a Gantt timeline and standard task templates per deal type;
  - time per stage, stuck deals, workload per person, overdue tasks, probability-weighted fees and suggestions.
- **Due diligence & red flags:**
  - Altman Z, Piotroski F and Beneish M scores, plus cash-conversion, receivables, debt and margin checks, shown as a red/amber/green list;
  - a financial, legal, operational, tax, HR and IT checklist, saved per deal.
- **Analyst note generator:** a one-page note with a rule-based call (Buy above +15% blended upside, Sell below −10%) and a target price from the DCF and comps. It also includes business, valuation and risk paragraphs. Add your own view and download it as a PDF.
- **Credit & derivatives:**
  - a bond calculator (price ↔ yield, accrued interest, duration, convexity, DV01);
  - Black-Scholes options (Greeks, implied volatility);
  - credit analysis (ratios by year, synthetic rating, cost of debt);
  - a capital structure optimiser (the debt ratio with the lowest WACC).
- **Valuation extras:**
  - dividend discount model (Gordon, two- and three-stage);
  - sum of the parts with a value bridge;
  - residual income and EVA;
  - an IPO pricing helper (price band, dilution, float; for India, lot size and the SEBI QIB/NII/retail split).
- **Excel upload & auto charts:** upload any spreadsheet. Title rows and merged headers are cleaned up, column types are detected, and suitable charts are drawn with insights. Presets cover sales, expenses, P&L and budget vs actual. Your chart choices are remembered for files with the same layout.
- **Scenario manager:** compare saved scenarios for any tool side by side.
- **Report scheduler:** produce any tool's PDF, Excel or PowerPoint daily, on weekdays, weekly or monthly. Files go to the `reports` folder while the server is running.
- **User profiles:** your name for reports, default company, risk-free rate and premium, watchlist and theme. The active profile fills empty inputs everywhere; reload the page after switching.

## Using your own data
Every page works without live data:
- Type the numbers into the inputs.
- On statement-based pages (Financial statements, Ratios, Due diligence, Credit analysis), upload a spreadsheet whose first column holds line items and whose other columns hold years. Common labels are recognised, such as Revenue / Net Sales, PAT / Net income and Borrowings / Total debt.
- Grids (peers, deals, segments, manual ranges) accept pasted rows. **+ Add row** adds one, and **✕** deletes one.

## Where things are saved
- `data/bonrein.db` (SQLite): cached market data, deals, tasks, peer groups, alerts, snapshots, checklists, scenarios, schedules and profiles. Back up this file to keep your work.
- `data/uploads/`: files you uploaded.
- `reports/`: scheduled reports.
- Your browser stores the last inputs on each page and your display settings.

## Limits of free data
- Yahoo Finance is unofficial, can be delayed (NSE/BSE about 15 minutes) and has gaps. These are most common for Indian statements, segment data, shareholding and earnings dates. Pages warn you when data is missing and use cached copies when Yahoo is down.
- Precedent deals are not available free. The sample deals are fictional, so add real ones from press releases and filings.
- India's 10-year government bond yield is not on Yahoo. Type the rate you want into each tool.
- Ratings in Credit analysis are synthetic (from interest coverage), not agency ratings.
- Forecasts are statistical estimates; the backtest on the Forecasting page shows how often they were right in the past.
