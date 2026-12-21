"""Step 3: the web app backend (FastAPI).

Run:  .venv\\Scripts\\python -m uvicorn app:app --app-dir src --port 8000
Open: http://localhost:8000
"""
import hashlib
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from fastapi.staticfiles import StaticFiles
from matplotlib.path import Path as MplPath

import ai
import forecast
import local_ai
import ml
import download
from backtest import RESULTS, backtest_market, month_ends
from data import close_panel, daily_returns, load_ticker, universe
from geo import locate
import markets as MK
from strategies import STRATEGIES, _vol

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # project root, for the bonrein package
from bonrein.ib.api import router as ib_router  # noqa: E402  Bonrein IB Suite

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
META_FILE = ROOT / "data" / "meta.json"

LIVE_SYMBOLS = {k: m["live"] for k, m in MK.MARKETS.items()}
PRIMARY = ("US", "IN")  # built first at startup; the ML model, forecasts and backtests cover these two
TAPE_PER_MARKET = 18
TAPE_OTHER = 5  # tape names per market for the other markets
LIVE_EVERY = 20  # seconds between live refreshes

STATE: dict = {"markets": {}, "live": {"quotes": {}, "updated": None}, "quote_cache": {}, "news": [], "news_updated": None, "top_fc": {}}
LOCK = threading.Lock()


# ------------------------------------------------------------------ helpers
def clean(x):
    """Make numpy/pandas values JSON-safe (NaN -> None)."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if (math.isnan(x) or math.isinf(x)) else round(float(x), 6)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, (pd.Timestamp,)):
        return x.strftime("%Y-%m-%d")
    return x


def load_meta() -> dict:
    return json.loads(META_FILE.read_text()) if META_FILE.exists() else {}


# ------------------------------------------------------------------ land made of companies
def country_paths(iso: str) -> list[MplPath]:
    gj = json.loads((WEB / "vendor" / "countries.geojson").read_text(encoding="utf-8"))
    for f in gj["features"]:
        pr = f["properties"]
        if iso in (pr.get("ISO_A3"), pr.get("ADM0_A3")):  # France is -99 in ISO_A3
            g = f["geometry"]
            polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            return [MplPath(np.array(p[0])) for p in polys]  # outer rings, (lng, lat)
    return []


def land_grid(iso: str, step: float) -> np.ndarray:
    """Roughly equal-area grid of (lat, lng) points that fall on the country's land."""
    paths = country_paths(iso)
    if not paths:  # city states missing from the map (Hong Kong, Singapore): companies show as columns only
        return np.zeros((0, 2))
    pts = []
    for lat in np.arange(-60, 75, step):
        lng_step = step / max(math.cos(math.radians(lat)), 0.2)
        for lng in np.arange(-180, 180, lng_step):
            pts.append((lng, lat))
    pts = np.array(pts)
    inside = np.zeros(len(pts), bool)
    for p in paths:
        inside |= p.contains_points(pts)
    return pts[inside][:, ::-1]  # -> (lat, lng)


def assign_land(cells: np.ndarray, comp_lat, comp_lng, mcap) -> np.ndarray:
    """Divide the country's land between companies in proportion to market value.
    1) every company gets 1 cell, the rest is split by valuation (largest-remainder rounding);
    2) each company claims the free cell nearest its HQ;
    3) biggest first, companies grow outward from their HQ until they own their quota."""
    n_cells, n = len(cells), len(mcap)
    spare = n_cells - n
    raw = mcap / mcap.sum() * spare
    quota = np.floor(raw).astype(int)
    quota[np.argsort(-(raw - quota))[: spare - quota.sum()]] += 1
    quota += 1
    cos = np.cos(np.radians(cells[:, 0]))
    owner = np.full(n_cells, -1)
    order = np.argsort(-mcap)
    nearest = {}
    for i in order:
        d = (cells[:, 0] - comp_lat[i]) ** 2 + ((cells[:, 1] - comp_lng[i]) * cos) ** 2
        nearest[i] = np.argsort(d)
    for i in order:  # pass 1: HQ cell
        for c in nearest[i]:
            if owner[c] < 0:
                owner[c] = i
                break
    for i in order:  # pass 2: grow to quota
        need = quota[i] - 1
        if need <= 0:
            continue
        free = nearest[i][owner[nearest[i]] < 0][:need]
        owner[free] = i
    return owner


# ------------------------------------------------------------------ market model (built at startup)
def build_market(market: str, meta: dict) -> dict:
    uni = universe(market)
    px = close_panel(market)
    r = daily_returns(px)
    m = px.loc[month_ends(px)]

    # today's strategy picks (as if we rebalanced on the latest date)
    picks = {}
    for name, fn in STRATEGIES.items():
        if name.startswith("Equal"):
            continue
        w = fn(m, r).iloc[-1]
        picks[name] = w[w > 0].sort_values(ascending=False)

    mom = (m.shift(1) / m.shift(12) - 1).iloc[-1]
    vol = _vol(m, r).iloc[-1]
    last = px.ffill().iloc[-1]
    prev = px.ffill().iloc[-2]
    chg = (last / prev - 1)

    companies = []
    for _, row in uni.iterrows():
        t = row["ticker"]
        if t not in px.columns:
            continue
        info = meta.get(t, {})
        lat, lng = locate(t, info.get("city"), info.get("state"), info.get("country"), market)
        companies.append({
            "t": t, "sym": row["symbol"], "n": info.get("longName") or row["name"],
            "s": info.get("sector") or row["sector"], "mc": info.get("marketCap") or 0,
            "px": last.get(t), "chg": chg.get(t), "lat": lat, "lng": lng,
            "city": info.get("city"), "country": info.get("country"),
        })
    comp = pd.DataFrame(companies)
    comp["mc"] = comp["mc"].astype(float)
    median_cap = comp.loc[comp.mc > 0, "mc"].median() if (comp.mc > 0).any() else 1e9
    comp.loc[comp.mc <= 0, "mc"] = median_cap * 0.3
    comp = comp.sort_values("mc", ascending=False).reset_index(drop=True)

    cfg = MK.MARKETS[market]
    cells = land_grid(cfg["iso"], cfg["step"])
    home = comp["country"].fillna(cfg["country"])
    home_mask = home.isin(MK.home_countries(market)).to_numpy()
    idx_home = np.where(home_mask)[0]
    if len(cells) and len(idx_home) and len(cells) >= len(idx_home):
        owner = idx_home[assign_land(cells, comp.lat.to_numpy()[idx_home], comp.lng.to_numpy()[idx_home],
                                     comp.mc.to_numpy()[idx_home].astype(float))]
    else:
        cells, owner = np.zeros((0, 2)), np.zeros(0, int)
    comp["cells"] = np.bincount(owner, minlength=len(comp))
    comp["mc_usd"] = comp["mc"] / fx_per_usd(cfg["currency"])

    return {
        "px": px, "r": r, "m": m, "picks": picks, "mom": mom, "vol": vol,
        "companies": comp, "cells": np.column_stack([cells.round(3), owner]),
        "as_of": px.index[-1],
    }


FX: dict = {"USD": 1.0}


def fx_per_usd(cur: str) -> float:
    """Units of `cur` per US dollar (latest daily close, cached for the process). 1.0 when unknown."""
    if cur not in FX:
        try:
            p = ROOT / "data" / "prices" / f"{cur}=X.parquet"
            if p.exists():
                FX[cur] = float(pd.read_parquet(p)["Close"].dropna().iloc[-1])
            else:
                h = yf.Ticker(f"{cur}=X").history(period="5d")["Close"].dropna()
                FX[cur] = float(h.iloc[-1])
        except Exception:
            return 1.0  # try again next time
    return FX.get(cur, 1.0)


def build_one(mk: str, meta: dict) -> None:
    t0 = time.time()
    try:
        if not len(universe(mk)):
            return
        built = build_market(mk, meta)
    except Exception as e:  # a market without data yet must not stop the others
        print(f"[startup] {mk} skipped: {type(e).__name__}: {e}", flush=True)
        return
    with LOCK:
        STATE["markets"][mk] = built
    print(f"[startup] {mk} ready in {time.time() - t0:.1f}s, "
          f"{len(built['companies'])} companies, {len(built['cells'])} land cells", flush=True)


def rebuild_all(primary_only: bool = False, others_only: bool = False):
    """USA and India first (the page needs them at once), then every other market."""
    meta = load_meta()
    if not others_only:
        for mk in PRIMARY:
            build_one(mk, meta)
    if not primary_only:
        for mk in MK.MARKETS:
            if mk not in PRIMARY:
                build_one(mk, meta)


def market_open(mk: str, now: float | None = None) -> bool:
    """Is the exchange in its normal trading hours right now (weekdays, local time; holidays not known)?"""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    cfg = MK.MARKETS[mk]
    t = datetime.fromtimestamp(now or time.time(), ZoneInfo(cfg["tz"]))
    if t.weekday() >= (5 if mk != "SA" else 7) or (mk == "SA" and t.weekday() in (4, 5)):
        return False
    hm = t.strftime("%H:%M")
    return cfg["hours"][0] <= hm <= cfg["hours"][1]


# ------------------------------------------------------------------ live prices
def quote(ticker: str) -> dict:
    try:
        fi = yf.Ticker(ticker).fast_info
        lastp = fi.last_price
        # the official close: Yahoo's plain `previous_close` mixes in pre-market trades, giving a wrong % change
        prevc = fi.previous_close if "=X" in ticker else (fi.regular_market_previous_close or fi.previous_close)
        return {"price": lastp, "prev": prevc,
                "chg": (lastp / prevc - 1) if lastp and prevc else None, "ts": time.time()}
    except Exception:
        return {}


def live_loop():
    while True:
        try:
            syms = [s for mk in LIVE_SYMBOLS.values() for s, _ in mk]
            with LOCK:
                for mk in list(STATE["markets"]):
                    if mk in PRIMARY or market_open(mk):  # closed markets don't move: skip them to stay light
                        syms += STATE["markets"][mk]["companies"]["t"].head(TAPE_PER_MARKET if mk in PRIMARY else TAPE_OTHER).tolist()
            syms = list(dict.fromkeys(syms))
            with ThreadPoolExecutor(8) as ex:
                res = dict(zip(syms, ex.map(quote, syms)))
            with LOCK:
                STATE["live"]["quotes"].update({k: v for k, v in res.items() if v})
                STATE["live"]["updated"] = time.time()
        except Exception as e:
            print("[live] error", e, flush=True)
        time.sleep(LIVE_EVERY)


def daily_refresh_loop():
    """Pull new daily candles, then rebuild models. Runs at startup and every 6 hours."""
    while True:
        try:
            for mk in MK.MARKETS:
                try:
                    download.update(mk)
                except Exception as e:
                    print(f"[daily] {mk} download error", e, flush=True)
            rebuild_all()
            for mk in PRIMARY:
                backtest_market(mk)
            if (ml.OUT / "model.joblib").exists():
                ml.predict()  # fresh probabilities from today's prices
                forecast.CACHE.clear()
        except Exception as e:
            print("[daily] error", e, flush=True)
        time.sleep(6 * 3600)


BIG_SOURCES = ("reuters", "bloomberg", "cnbc", "wall street journal", "barron", "associated press", "ap finance", "financial times",
               "marketwatch", "yahoo finance", "investor's business daily", "economic times", "mint")
BIG_WORDS = ("fed ", "federal reserve", "rbi", "inflation", "interest rate", "rate cut", "rate hike", "recession", "tariff", "war", "dow ",
             "s&p", "nasdaq", "nifty", "sensex", "wall st", "plunge", "soar", "tumble", "surge", "record", "crash", "earnings", "ceo", "oil", "jobs")


def news_score(it: dict, hits: int) -> float:
    """How important a headline looks: market-wide news, major outlets, big-event words, several feeds carrying it, and how recent it is."""
    title = " " + it["title"].lower()
    s = 2.0 * (hits - 1) + (2.0 if it["t"].startswith("^") else 0)
    s += 2.0 if any(b in (it["source"] or "").lower() for b in BIG_SOURCES) else 0
    s += min(sum(w in title for w in BIG_WORDS), 3)
    try:
        hours = (pd.Timestamp.now("UTC") - pd.Timestamp(it["date"])).total_seconds() / 3600
        s -= min(hours / 6, 8)
    except (ValueError, TypeError):
        s -= 4
    return round(float(s), 2)


def _news_items(ticker: str) -> list[dict]:
    out = []
    for n in (yf.Ticker(ticker).news or []):
        c = n.get("content", n)
        prov = c.get("provider")
        url = c.get("canonicalUrl")
        title = c.get("title")
        if not title:
            continue
        thumb = (c.get("thumbnail") or {}).get("resolutions") or []
        img = min(thumb, key=lambda x: abs((x.get("width") or 9999) - 200)).get("url") if thumb else None
        out.append({"id": hashlib.md5(title.encode()).hexdigest()[:10], "img": img, "title": title, "date": c.get("pubDate") or "", "summary": c.get("summary") or "",
                    "source": prov.get("displayName") if isinstance(prov, dict) else c.get("publisher"),
                    "url": url.get("url") if isinstance(url, dict) else c.get("link"), "t": ticker})
    return out


def news_loop():
    """Market news from Yahoo Finance for the indices and the biggest companies, refreshed every 5 minutes."""
    while True:
        try:
            tickers = ["^GSPC", "^IXIC", "^NSEI", "^BSESN"]
            with LOCK:
                for mk in list(STATE["markets"]):
                    tickers += STATE["markets"][mk]["companies"]["t"].head(8 if mk in PRIMARY else 2).tolist()
            hits, items = {}, []
            with ThreadPoolExecutor(6) as ex:
                for lst in ex.map(lambda t: _news_items(t) if True else [], tickers):
                    for it in lst:
                        hits[it["title"]] = hits.get(it["title"], 0) + 1
                        if hits[it["title"]] == 1:
                            items.append(it)
            for it in items:
                it["score"] = news_score(it, hits[it["title"]])
            items.sort(key=lambda x: x["date"], reverse=True)
            with LOCK:
                STATE["news"] = items[:80]
                STATE["news_updated"] = time.time()
        except Exception as e:
            print("[news] error", e, flush=True)
        time.sleep(300)


def forecast_loop():
    """Pre-compute forecasts for the 8 largest companies in each market (home page cards)."""
    time.sleep(5)
    while True:
        for mk in PRIMARY:
            if mk not in STATE["markets"]:
                continue
            comp = STATE["markets"][mk]["companies"]
            cards = []
            for r in comp.drop_duplicates("n").head(8).itertuples():
                try:
                    f = forecast.forecast(r.t)
                    if "error" not in f:
                        cards.append({"t": r.t, "sym": r.sym, "n": r.n, "mk": mk, "price": f["last_price"],
                                      "week": {k: f["week"][k] for k in ("p_up", "median_ret")},
                                      "month": {k: f["month"][k] for k in ("p_up", "median_ret", "range_90")},
                                      "p50": f["bands"]["p50"], "p5": f["bands"]["p5"], "p95": f["bands"]["p95"]})
                except Exception as e:
                    print("[forecast]", r.t, e, flush=True)
            STATE["top_fc"][mk] = cards
        time.sleep(6 * 3600)


@asynccontextmanager
async def lifespan(_):
    rebuild_all(primary_only=True)  # the other markets load in the background below
    threading.Thread(target=rebuild_all, kwargs={"others_only": True}, daemon=True).start()
    threading.Thread(target=news_loop, daemon=True).start()
    threading.Thread(target=forecast_loop, daemon=True).start()
    threading.Thread(target=live_loop, daemon=True).start()
    threading.Thread(target=daily_refresh_loop, daemon=True).start()
    yield


app = FastAPI(title="yfinance", lifespan=lifespan)


class StaticGzip:
    """Gzip only the site's own files (/static, /vendor): plotly.min.js is 4.7 MB raw, ~1.4 MB gzipped, and a slow
    phone waited ~30 s for it. Of the API, only World View's public market data is compressed (a company page was
    748 KB, 3.8 s at 1.6 Mbps; gzipped 221 KB, 1.1 s): it holds no session, token or personal number, so a
    compression side channel (BREACH-style) has nothing to find. The personal tracker (/api/me) and the IB suite
    (/api/ib, which can hold uploaded files) are never compressed."""

    PATHS = ("/static/", "/vendor/", "/api/company/", "/api/globe/", "/api/strategy/", "/api/news", "/api/movers/",
             "/api/markets", "/api/forecast/", "/api/qforecast/")

    def __init__(self, app):
        from starlette.middleware.gzip import GZipMiddleware
        self.app, self.gz = app, GZipMiddleware(app, minimum_size=1024, compresslevel=6)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith(self.PATHS):
            await self.gz(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(StaticGzip)


@app.middleware("http")
async def no_stale_pages(request, call_next):
    """Pages, scripts and styles are revalidated on every load, so an update shows without a hard refresh.
    Unchanged files still come back as a quick 304 (ETag); big vendor files and API data are left alone."""
    resp = await call_next(request)
    p = request.url.path
    if not p.startswith(("/api/", "/vendor/")):
        resp.headers["Cache-Control"] = "no-cache"
    elif p.startswith("/vendor/") and resp.status_code == 200:
        resp.headers["Cache-Control"] = "public, max-age=604800"     # third-party bundles change only on upgrade
    return resp
app.include_router(ib_router)
from tracker.api import router as me_router  # noqa: E402  personal tracker (encrypted vault)
from tracker import security  # noqa: E402
app.include_router(me_router)
from tracker.api_money import router as me_screens  # noqa: E402  Home / Money / Invest / Plan data
app.include_router(me_screens)
security.install(app)


def market_of(ticker: str) -> str:
    return MK.market_of(ticker)


def get_market(mk: str) -> dict:
    mk = mk.upper()
    if mk not in STATE["markets"]:
        raise HTTPException(503 if mk in MK.MARKETS else 404, "market still loading" if mk in MK.MARKETS else "unknown market")
    return STATE["markets"][mk]


@app.get("/api/markets")
def api_markets():
    """Every market in the registry, whether its data is ready, how big it is, and whether it is trading now."""
    out = []
    with LOCK:
        ready = dict(STATE["markets"])
    for m in MK.public():
        M = ready.get(m["code"])
        c = M["companies"] if M is not None else None
        out.append({**m, "ready": M is not None, "open": market_open(m["code"]),
                    "companies": int(len(c)) if c is not None else 0,
                    "total_mc_usd": float(c["mc_usd"].sum()) if c is not None else 0.0,
                    "chg": float((c["chg"] * c["mc"]).sum() / c["mc"].sum()) if c is not None and c["mc"].sum() else None})
    return clean(out)


# ------------------------------------------------------------------ API
@app.get("/api/globe/{mk}")
def api_globe(mk: str):
    M = get_market(mk)
    comp = M["companies"]
    cols = ["t", "sym", "n", "s", "mc", "mc_usd", "px", "chg", "lat", "lng", "cells", "city"]
    return clean({
        "companies": comp[cols].to_dict("records"),
        "cells": M["cells"].tolist(),
        "as_of": M["as_of"],
        "total_mc": float(comp.mc.sum()),
    })


@app.get("/api/live")
def api_live():
    with LOCK:
        q = dict(STATE["live"]["quotes"])
        upd = STATE["live"]["updated"]
        tape = []
        for mk in STATE["markets"]:
            if mk in STATE["markets"]:
                c = STATE["markets"][mk]["companies"].head(TAPE_PER_MARKET if mk in PRIMARY else TAPE_OTHER)
                tape += [{"t": t, "sym": s, "mk": mk, **q.get(t, {"price": p, "chg": ch})}
                         for t, s, p, ch in zip(c.t, c.sym, c.px, c.chg)]
    idx = {mk: [{"t": s, "name": n, **q.get(s, {})} for s, n in lst] for mk, lst in LIVE_SYMBOLS.items()}
    return clean({"indices": idx, "tape": tape, "updated": upd, "server_time": time.time()})


@app.get("/api/quote/{ticker}")
def api_quote(ticker: str):
    c = STATE["quote_cache"].get(ticker)
    if not c or time.time() - c["ts"] > 15:
        c = quote(ticker) or (c or {})
        if c:
            STATE["quote_cache"][ticker] = c
    return clean(c)


@app.get("/api/search")
def api_search(q: str, limit: int = 12):
    ql = q.lower().strip()
    out = []
    for mk, M in STATE["markets"].items():
        c = M["companies"]
        hit = c[c.sym.str.lower().str.startswith(ql) | c.n.str.lower().str.contains(ql, regex=False)]
        out += [{"t": r.t, "sym": r.sym, "n": r.n, "mk": mk, "mc": r.mc_usd} for r in hit.itertuples()]
    out.sort(key=lambda x: -(x["mc"] or 0))
    return clean(out[:limit])


def _drawdown(eq: pd.Series) -> pd.Series:
    return eq / eq.cummax() - 1


def _rsi(close: pd.Series, n=14) -> float:
    d = close.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1 / n).mean(), (-d.clip(upper=0)).ewm(alpha=1 / n).mean()
    return float(100 - 100 / (1 + up.iloc[-1] / dn.iloc[-1])) if dn.iloc[-1] else 100.0


@app.get("/api/company/{ticker}")
def api_company(ticker: str):
    mk = market_of(ticker)
    M = get_market(mk)
    comp = M["companies"]
    row = comp[comp.t == ticker]
    if row.empty:
        raise HTTPException(404, "unknown ticker")
    row = row.iloc[0]
    info = load_meta().get(ticker, {})
    df = load_ticker(ticker)
    close = df["Close"]
    ret = close.pct_change(fill_method=None)
    ret = ret.mask(ret.abs() > 0.8).fillna(0)
    years = len(close) / 252
    eq = (1 + ret).cumprod()

    # whole-history stats
    stats = {
        "first_date": close.index[0], "years": round(years, 1),
        "total_return": eq.iloc[-1] - 1,
        "cagr": eq.iloc[-1] ** (1 / years) - 1 if years > 0.5 else None,
        "vol": ret.std() * math.sqrt(252),
        "sharpe": ret.mean() / ret.std() * math.sqrt(252) if ret.std() else None,
        "max_dd": _drawdown(eq).min(),
        "cur_dd": _drawdown(eq).iloc[-1],
        "ret_1y": close.iloc[-1] / close.iloc[-253] - 1 if len(close) > 253 else None,
        "ret_5y": (close.iloc[-1] / close.iloc[-1261]) ** (1 / 5) - 1 if len(close) > 1261 else None,
        "hi_52": close.iloc[-252:].max(), "lo_52": close.iloc[-252:].min(),
        "rsi": _rsi(close.iloc[-300:]),
        "best_year": None, "worst_year": None,
    }
    yearly = (1 + ret).groupby(ret.index.year).prod() - 1
    if len(yearly) > 1:
        stats["best_year"] = [int(yearly.idxmax()), yearly.max()]
        stats["worst_year"] = [int(yearly.idxmin()), yearly.min()]

    # trend rule vs buy & hold on this single stock (Man AHL-style 200-day filter)
    sma = close.rolling(200).mean()
    in_trend = (close > sma).shift(1).fillna(False)
    trend_eq = (1 + ret * in_trend).cumprod()
    wk = eq.resample("W-FRI").last().index
    curves = {
        "dates": [d.strftime("%Y-%m-%d") for d in wk],
        "buy_hold": eq.reindex(wk, method="ffill").tolist(),
        "trend": trend_eq.reindex(wk, method="ffill").tolist(),
    }
    trend_stats = {
        "cagr": trend_eq.iloc[-1] ** (1 / years) - 1 if years > 1 else None,
        "max_dd": _drawdown(trend_eq).min(),
    }

    # fund lenses
    mom_all, vol_all = M["mom"].dropna(), M["vol"].dropna()
    mom_v, vol_v = M["mom"].get(ticker), M["vol"].get(ticker)
    mom_pct = (mom_all < mom_v).mean() if pd.notna(mom_v) else None
    calm_pct = (vol_all > vol_v).mean() if pd.notna(vol_v) else None
    ret5 = close.pct_change(5)
    z5 = (ret5.iloc[-1] - ret5.iloc[-1000:].mean()) / ret5.iloc[-1000:].std()
    uptrend = bool(close.iloc[-1] > sma.iloc[-1]) and (stats["ret_1y"] or 0) > 0
    held = {name: float(w.get(ticker, 0)) for name, w in M["picks"].items()}
    roe, de, pm, pe = (info.get("returnOnEquity"), info.get("debtToEquity"),
                       info.get("profitMargins"), info.get("trailingPE"))
    buffett_checks = {
        "ROE above 15%": roe is not None and roe > 0.15,
        "Debt/Equity below 1": de is not None and de < 100,
        "Profit margin above 10%": pm is not None and pm > 0.10,
        "P/E below 25": pe is not None and 0 < pe < 25,
    }
    lenses = [
        {"fund": "AQR", "idea": "Momentum (12-1 month)", "value": mom_v, "pct": mom_pct,
         "verdict": "Held by this rule" if held.get("Momentum (AQR)") else ("Strong" if (mom_pct or 0) > .7 else "Weak" if (mom_pct or 1) < .3 else "Neutral"),
         "note": f"12-month return (ex last month) beats {round((mom_pct or 0) * 100)}% of the market."},
        {"fund": "Man AHL / Winton", "idea": "Trend following", "value": None, "pct": None,
         "verdict": "HOLD" if uptrend else "CASH",
         "note": "Price is above its 200-day average with a positive year." if uptrend
         else "Not in a confirmed uptrend, so a trend follower would stay out."},
        {"fund": "Renaissance / D.E. Shaw", "idea": "Short-term mean reversion", "value": z5, "pct": None,
         "verdict": "Stretched down" if z5 < -2 else "Stretched up" if z5 > 2 else "Normal",
         "note": f"Last 5 days are {z5:+.1f} standard deviations from normal. RSI {stats['rsi']:.0f}."},
        {"fund": "AQR (Betting Against Beta)", "idea": "Low volatility", "value": vol_v, "pct": calm_pct,
         "verdict": "Held by this rule" if held.get("Low volatility (AQR BAB)") else ("Calm" if (calm_pct or 0) > .6 else "Wild" if (calm_pct or 1) < .3 else "Average"),
         "note": f"Calmer than {round((calm_pct or 0) * 100)}% of the market ({(vol_v or 0) * 100:.0f}% yearly swings)."},
        {"fund": "Bridgewater", "idea": "Risk parity weight", "value": None, "pct": None,
         "verdict": f"{(vol_all.mean() / vol_v):.1f}x avg weight" if vol_v else "n/a",
         "note": "Risk parity gives calmer stocks more money so every holding adds equal risk."},
        {"fund": "Berkshire (Buffett)", "idea": "Quality at a fair price", "value": None,
         "pct": sum(buffett_checks.values()) / 4,
         "verdict": f"{sum(buffett_checks.values())}/4 checks", "checks": buffett_checks,
         "note": "Simplified quality test on current fundamentals (Yahoo data)."},
    ]
    score_parts = [p for p in [mom_pct, calm_pct, 1.0 if uptrend else 0.0, sum(buffett_checks.values()) / 4] if p is not None]

    return clean({
        "ticker": ticker, "sym": row.sym, "market": mk, "name": row.n, "sector": row.s,
        "industry": info.get("industry"), "city": info.get("city"), "country": info.get("country"),
        "website": info.get("website"), "employees": info.get("fullTimeEmployees"),
        "summary": info.get("longBusinessSummary"), "currency": info.get("currency") or MK.CURRENCY_OF.get(mk, "USD"),
        "market_cap": row.mc, "pe": pe, "pb": info.get("priceToBook"), "div_yield": info.get("dividendYield"),
        "roe": roe, "margin": pm, "beta": info.get("beta"),
        "stats": stats, "trend_stats": trend_stats, "curves": curves,
        "lenses": lenses, "held_by": [k for k, v in held.items() if v > 0],
        "quant_score": float(np.mean(score_parts)) if score_parts else None,
        "history": {"d": [d.strftime("%Y-%m-%d") for d in close.index],
                    "o": df["Open"].round(4).tolist(), "h": df["High"].round(4).tolist(),
                    "l": df["Low"].round(4).tolist(), "c": close.round(4).tolist(),
                    "v": df["Volume"].fillna(0).astype("int64").tolist()},
        "yearly": [[int(y), float(v)] for y, v in yearly.items()],
    })


@app.get("/api/strategy/{mk}")
def api_strategy(mk: str):
    M = get_market(mk)
    mk = mk.upper()
    f = RESULTS / f"{mk}_daily_returns.parquet"
    if not f.exists():
        backtest_market(mk)
    daily = pd.read_parquet(f)
    summary = pd.read_csv(RESULTS / f"{mk}_summary.csv", index_col=0)
    eq_d = (1 + daily.fillna(0)).cumprod()
    eq = eq_d.resample("W-FRI").last()
    eq.index = eq.index.where(eq.index <= eq_d.index[-1], eq_d.index[-1])
    names = M["companies"].set_index("t")["n"].to_dict()
    picks = {k: [{"t": t, "n": names.get(t, t), "w": w} for t, w in v.head(12).items()]
             for k, v in M["picks"].items()}
    return clean({
        "dates": [d.strftime("%Y-%m-%d") for d in eq.index],
        "curves": {c: eq[c].tolist() for c in eq.columns},
        "summary": summary.reset_index().rename(columns={"index": "strategy"}).to_dict("records"),
        "picks": picks,
        "survivorship_note": "Backtests use today's index members, so they ignore companies that went bust "
                             "(survivorship bias) and overstate returns. Compare strategies with the equal-weight baseline.",
    })


EXTRA_CACHE: dict = {}


def _df_records(df, max_cols=5):
    """Financial statement DataFrame (rows = items, cols = dates) -> JSON-friendly dict."""
    if df is None or getattr(df, "empty", True):
        return None
    df = df.iloc[:, :max_cols]
    return {"periods": [c.strftime("%Y-%m-%d") if hasattr(c, "strftime") else str(c) for c in df.columns],
            "rows": [{"item": str(i), "values": [None if pd.isna(v) else float(v) for v in row]}
                     for i, row in df.iterrows()]}


@app.get("/api/company/{ticker}/extra")
def api_company_extra(ticker: str):
    """Everything else Yahoo knows about the company (cached 1 hour)."""
    hit = EXTRA_CACHE.get(ticker)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    tk = yf.Ticker(ticker)
    out = {}

    def grab(key, fn):
        try:
            out[key] = fn()
        except Exception:
            out[key] = None

    grab("info", lambda: {k: v for k, v in tk.info.items() if isinstance(v, (int, float, str, bool)) and k not in
                          ("longBusinessSummary", "maxAge", "uuid", "messageBoardId", "gmtOffSetMilliseconds")})
    grab("officers", lambda: [{k: o.get(k) for k in ("name", "title", "age", "totalPay")}
                              for o in (tk.info.get("companyOfficers") or [])[:10]])
    grab("income", lambda: _df_records(tk.income_stmt))
    grab("balance", lambda: _df_records(tk.balance_sheet))
    grab("cashflow", lambda: _df_records(tk.cashflow))
    grab("dividends", lambda: [[d.strftime("%Y-%m-%d"), float(v)] for d, v in tk.dividends.items()])
    grab("splits", lambda: [[d.strftime("%Y-%m-%d"), float(v)] for d, v in tk.splits.items()])
    grab("targets", lambda: {k: float(v) for k, v in (tk.analyst_price_targets or {}).items() if v is not None})
    grab("recommendations", lambda: tk.recommendations.head(4).to_dict("records")
         if tk.recommendations is not None and not tk.recommendations.empty else None)
    grab("holders", lambda: tk.institutional_holders.head(10).assign(
        **{"Date Reported": lambda x: x["Date Reported"].astype(str)}).to_dict("records")
         if tk.institutional_holders is not None and not tk.institutional_holders.empty else None)
    grab("calendar", lambda: {k: (str(v) if not isinstance(v, (int, float)) else v) for k, v in (tk.calendar or {}).items()})

    def news():
        items = []
        for n in (tk.news or [])[:12]:
            c = n.get("content", n)
            items.append({"title": c.get("title"), "date": c.get("pubDate") or c.get("providerPublishTime"),
                          "source": (c.get("provider") or {}).get("displayName") if isinstance(c.get("provider"), dict) else c.get("publisher"),
                          "url": ((c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else c.get("link")),
                          "summary": c.get("summary")})
        return items
    grab("news", news)
    out = clean(out)
    EXTRA_CACHE[ticker] = (time.time(), out)
    return out


@app.get("/api/news")
def api_news():
    with LOCK:
        return clean({"items": STATE["news"], "updated": STATE["news_updated"]})


@app.get("/api/movers/{mk}")
def api_movers(mk: str):
    M = get_market(mk)
    c = M["companies"].dropna(subset=["chg"]).drop_duplicates("n")
    cols = ["t", "sym", "n", "px", "chg", "mc"]
    sec = c.assign(w=c.mc * c.chg).groupby("s").agg(w=("w", "sum"), mc=("mc", "sum"), k=("t", "count"))
    sectors = [{"s": s, "chg": r.w / r.mc, "mc": r.mc, "count": int(r.k)} for s, r in sec.iterrows() if s]
    breadth = {"up": int((c.chg > 0).sum()), "down": int((c.chg < 0).sum())}
    return clean({"gainers": c.nlargest(6, "chg")[cols].to_dict("records"),
                  "losers": c.nsmallest(6, "chg")[cols].to_dict("records"),
                  "biggest": c.nlargest(6, "mc")[cols].to_dict("records"),
                  "sectors": sorted(sectors, key=lambda x: -x["mc"]), "breadth": breadth, "as_of": M["as_of"]})


@app.get("/api/forecast/{ticker}")
def api_forecast(ticker: str):
    try:
        return clean(forecast.forecast(ticker))
    except FileNotFoundError:
        raise HTTPException(404, "unknown ticker")


@app.get("/api/qforecast/{ticker}")
def api_qforecast(ticker: str):
    """Forecast from the trained models (python -m quant train), explained in plain words, with the sealed-test record."""
    import forecast_view
    name = None
    try:
        comp = get_market(market_of(ticker))["companies"]
        hit = comp[comp["t"] == ticker]
        name = str(hit["n"].iloc[0]) if len(hit) else None
    except Exception:
        name = None
    try:
        return clean(forecast_view.build(ticker, name))
    except KeyError:
        raise HTTPException(404, "No forecast for this stock")
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))


@app.get("/api/forecasts/top")
def api_top_forecasts():
    return clean(STATE["top_fc"])


@app.get("/api/ml/report")
def api_ml_report():
    """The model's exam results, plus the stocks it ranks highest and lowest today."""
    f = ml.OUT / "report.json"
    if not f.exists() or not (ml.OUT / "predictions.parquet").exists():
        raise HTTPException(404, "model not trained yet")
    pred = pd.read_parquet(ml.OUT / "predictions.parquet")
    ranks = {}
    for mk in PRIMARY:
        comp = get_market(mk)["companies"].set_index("t")
        g = pred[(pred.mk == mk) & pred.t.isin(comp.index)].sort_values("p_beat_month", ascending=False)
        rows = [{"t": r.t, "sym": comp.at[r.t, "sym"], "n": comp.at[r.t, "n"], "p_beat": r.p_beat_month, "p_up": r.p_up_month} for r in g.itertuples()]
        ranks[mk] = {"top": rows[:8], "bottom": rows[-8:][::-1]}
    return clean({"report": json.loads(f.read_text()), "ranks": ranks})


class AskBody(BaseModel):
    ticker: str = ""
    question: str
    history: list[dict] = []


@app.get("/api/ai/status")
def api_ai_status():
    on = ai.configured()
    return {"configured": on, "model": ai.MODEL if on else "built-in analyst"}


@app.post("/api/ask")
def api_ask(body: AskBody):
    name = ""
    if body.ticker:
        comp = get_market(market_of(body.ticker))["companies"]
        row = comp[comp.t == body.ticker]
        name = row.iloc[0].n if not row.empty else body.ticker

    def events():
        # Claude if a key is set up, otherwise (or if the key fails) the built-in analyst
        src = ai.ask(body.ticker, name, body.history[-8:], body.question[:2000]) if ai.configured() else None
        for ev in (src or []):
            if ev.get("type") == "error" and ev.get("message") == "NO_KEY":
                src = None
                break
            yield f"data: {json.dumps(ev)}{chr(10)}{chr(10)}"
        if src is None:
            for ev in local_ai.answer(body.ticker, name, body.question[:2000], body.history[-8:]):
                yield f"data: {json.dumps(clean(ev))}{chr(10)}{chr(10)}"
    return StreamingResponse(events(), media_type="text/event-stream")


ai.SNAPSHOT_FN = lambda t: api_company(t)
ai.SEARCH_FN = lambda q: api_search(q, 6)
local_ai.TOPFC_FN = lambda: STATE["top_fc"]

app.mount("/vendor", StaticFiles(directory=WEB / "vendor"), name="vendor")
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/")
@app.get("/ib")
def ib_page():
    """Bonrein IB Suite: the home page (/ib kept so old bookmarks work)."""
    return FileResponse(WEB / "ib.html")


@app.get("/me")
def me_page():
    """The personal tracker: Home, Money, Invest, Plan (data in the encrypted vault)."""
    return FileResponse(WEB / "me.html")


@app.get("/world")
@app.get("/globe")
def world_view():
    """World View: the 3D quant globe, one section of the Bonrein site."""
    return FileResponse(WEB / "index.html")
