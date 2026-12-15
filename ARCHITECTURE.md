# Architecture

## The existing app (found on 2026-12-15)
- **Backend:** FastAPI (`src/app.py`), started by `run.bat` with `uvicorn app:app --app-dir src --port 8000`.
  Background threads refresh live quotes (every 20 s), news (5 min), forecasts and the daily price download.
- **Frontend:** one hand-written page (`web/index.html`, `web/app.js`, `web/style.css`): a globe.gl 3D globe,
  home sections (markets, ML forecast, news, Strategy Lab), a full-screen company page and a chatbot.
  Vendored libraries are in `web/vendor/` (globe.gl, TradingView Lightweight Charts, textures).
- **Data:** Yahoo Finance through `yfinance`, no API key.
  - `data/prices/*.parquet`: full daily OHLCV history for ~1,000 S&P 500 and Nifty 500 stocks plus indices (`src/download.py`).
  - `data/universe/*.csv`: ticker, name, sector, industry per market (`src/universe.py`).
  - `data/meta.json`: market cap, sector, industry, multiples, description (`src/build_meta.py`).
  - Live quotes and company details are fetched on demand inside `src/app.py`.
- **Other modules:** `src/backtest.py` + `src/strategies.py` (Strategy Lab), `src/ml.py` (gradient-boosted forecast),
  `src/forecast.py` (Monte Carlo ranges), `src/ai.py` / `src/local_ai.py` (chatbot).

## How the Bonrein IB Suite plugs in
The app is already a web app, so the IB suite is built in the same framework: FastAPI routes plus a new page,
rather than a separate Streamlit app.

```
bonrein/ib/            pure-Python package, no web code in the maths
  core.py              Tool / Field / Result / Table types and the tool registry
  data.py              shared data layer: prices, quotes, info, statements, news; SQLite cache (data/bonrein.db)
  sample.py            deterministic demo companies (ticker DEMO, DEMO-A ...) for offline / demo mode
  fmt.py               currency detection and ₹ (lakh/crore) / $ formatting
  render.py            plotly figure -> PNG (matplotlib) for PDF / PowerPoint export; Excel writers
  store.py             SQLite tables for user data (deals, tasks, peer groups, alerts, preferences, ...)
  <one module per tool> tearsheet, statements, ratios, upload, comps, precedents, dcf, lbo, merger,
                       football, forecast, risk, competitors, pipeline, diligence, dashboard, pitchbook, ...
  api.py               FastAPI APIRouter mounted at /api/ib
web/ib.html, ib.js, ib.css   the "Bonrein IB Suite" page at /ib, linked from the main app
tests/                 pytest, hand-checked numbers for every calculation
```

### The generic tool contract
Every tool declares its inputs (`Field`: name, label, type, default, help text shown as a tooltip) and a
`run(inputs) -> Result`. A `Result` holds metric tiles, tables (pandas DataFrames with column formats),
plotly charts, notes, warnings and optional special blocks (Kanban board, checklist). One generic frontend
renders any tool, so each new tool is mostly finance code.

- `GET  /api/ib/tools`                      tool list and input schemas
- `POST /api/ib/prefill/{tool}`             defaults filled from live data for a ticker (e.g. DCF history)
- `POST /api/ib/run/{tool}`                 run with inputs -> JSON result
- `POST /api/ib/export/{tool}?fmt=xlsx|pdf|pptx` the same result as a file (DCF/LBO/merger Excel has live formulas)
- `POST /api/ib/upload`                     Excel/CSV upload, returns a file id usable as an input
- CRUD routes for deals, tasks, peer groups, alerts and checklists

Charts can be saved as PNG from each chart's toolbar (plotly). Tables export to Excel.
The original tracker is untouched apart from two lines in `src/app.py` (import path + router) and a link in the header.
