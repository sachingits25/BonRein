"""The forecast screen's data: every number and every sentence comes from the trained models' output
(data/quant/forecast_today.parquet) and their sealed final-test track record (data/quant/forecast_meta.json).

Order of explanation (MISSION, Outcome 2): likely range -> how sure -> what Rs 10,000 could become -> 3 strongest reasons
-> what could make it wrong -> real track record. Nothing here says buy or sell (tests/test_forecast_view.py checks).

The models forecast 1, 5 and 20 trading days ahead. For the days in between, the range is interpolated between those
horizons in volatility units (the range grows with the square root of time), and the screen says so.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
Q = ROOT / "data" / "quant"
PRICES = ROOT / "data" / "prices"
HORIZONS = (1, 5, 20)
CUR = {"US": "$", "IN": "₹", "JP": "¥", "KR": "₩", "CN": "¥", "HK": "HK$", "TW": "NT$", "GB": "£", "DE": "€", "FR": "€", "NL": "€",
       "CH": "CHF ", "IT": "€", "ES": "€", "SE": "kr ", "CA": "C$", "BR": "R$", "MX": "MX$", "AU": "A$", "SG": "S$", "SA": "SAR ",
       "ZA": "R ", "ID": "Rp "}
MARKET_NAME = {"US": "US", "IN": "Indian"}
CAL = {"US": "XNYS", "IN": "XBOM", "JP": "XTKS", "KR": "XKRX", "CN": "XSHG", "HK": "XHKG", "TW": "XTAI", "GB": "XLON", "DE": "XFRA",
       "FR": "XPAR", "NL": "XAMS", "CH": "XSWX", "IT": "XMIL", "ES": "XMAD", "SE": "XSTO", "CA": "XTSE", "BR": "BVMF", "MX": "XMEX",
       "AU": "XASX", "SG": "XSES", "SA": "XSAU", "ZA": "XJSE", "ID": "XIDX"}


def trading_days(mk: str, after: pd.Timestamp, n: int) -> list[pd.Timestamp]:
    """The next n sessions of the stock's own exchange (holidays skipped); plain weekdays if no calendar is known."""
    start = after + pd.Timedelta(days=1)
    days: list[pd.Timestamp] = []
    try:
        import exchange_calendars as xc
        cal = xc.get_calendar(CAL[mk])          # holidays are only known as far as the exchange has published them
        last = pd.Timestamp(cal.last_session).tz_localize(None) if pd.Timestamp(cal.last_session).tzinfo else pd.Timestamp(cal.last_session)
        if start <= last:
            s = cal.sessions_in_range(start, last)
            days = [pd.Timestamp(d).tz_localize(None) if pd.Timestamp(d).tzinfo else pd.Timestamp(d) for d in s][:n]
    except Exception:
        days = []
    if len(days) < n:                            # beyond the published calendar: weekdays
        nxt = (days[-1] if days else after) + pd.Timedelta(days=1)
        days += list(pd.bdate_range(nxt, periods=n - len(days)))
    return days


@lru_cache(maxsize=2)
def _load(stamp: float):
    f = pd.read_parquet(Q / "forecast_today.parquet").set_index("t")
    meta = json.loads((Q / "forecast_meta.json").read_text())
    return f, meta


def available() -> bool:
    return (Q / "forecast_today.parquet").exists() and (Q / "forecast_meta.json").exists()


def table():
    p = Q / "forecast_today.parquet"
    return _load(p.stat().st_mtime)


def _half_up(v: float, places: int) -> float:
    from decimal import ROUND_HALF_UP, Decimal
    return float(Decimal(repr(v)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _money(v: float, sym: str) -> str:
    v = _half_up(v, 2 if v < 1000 else 0)
    if sym == "₹":
        s = f"{v:,.2f}" if v < 1000 else f"{v:,.0f}"
        # Indian grouping for the integer part
        whole, _, frac = s.partition(".")
        digits = whole.replace(",", "")
        if len(digits) > 3:
            head, tail = digits[:-3], digits[-3:]
            head = ",".join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
            whole = head + "," + tail
        return "₹" + whole + ("." + frac if frac else "")
    return f"{sym}{v:,.2f}" if v < 1000 else f"{sym}{v:,.0f}"


def _rs(v: float) -> str:
    return _money(round(v), "₹")


def sureness(p: float) -> str:
    d = abs(p - 0.5)
    if d < 0.04:
        return "close to a coin toss"
    if d < 0.08:
        return "a slight lean, still not far from a coin toss"
    if d < 0.15:
        return "a lean, but wrong often"
    return "a strong lean for a stock forecast, and still wrong often"


def _interp_z(qz: dict, d: int) -> tuple[float, float, float]:
    """Quantiles in volatility units (q / (sigma*sqrt(h))) interpolated over log(days) between the model horizons."""
    hs = np.log(np.array(HORIZONS, float))
    x = math.log(d)
    return tuple(float(np.interp(x, hs, [qz[h][i] for h in HORIZONS])) for i in range(3))


def _history(t: str, n: int = 120) -> tuple[list[str], list[float]]:
    p = PRICES / f"{t}.parquet"
    if not p.exists() or not p.resolve().is_relative_to(PRICES.resolve()):
        return [], []
    d = pd.read_parquet(p)
    c = (d["Close"] if "Close" in d.columns else d.iloc[:, 0]).dropna().tail(n)
    return [str(i)[:10] for i in c.index], [float(x) for x in c]


def build(ticker: str, name: str | None = None) -> dict:
    if not available():
        raise FileNotFoundError("Forecasts are not trained yet: run `python -m quant train`.")
    f, meta = table()
    if ticker not in f.index:
        raise KeyError(ticker)
    r = f.loc[ticker]
    mk = str(r["mk"])
    sym = CUR.get(mk, "")
    last = float(r["close"])
    sigma = float(r["sigma"])
    asof = pd.Timestamp(r["date"])
    nm = name or ticker
    qz = {h: [float(r[f"q{a}_{h}"]) / (sigma * math.sqrt(h)) for a in (10, 50, 90)] for h in HORIZONS}
    dates = trading_days(mk, asof, 20)
    days = []
    for d in range(1, 21):
        z = _interp_z(qz, d)
        lo, mid, hi = (last * math.exp(zz * sigma * math.sqrt(d)) for zz in z)
        near = min(HORIZONS, key=lambda h: (abs(math.log(h) - math.log(d)), h))
        days.append({"day": d, "date": str(dates[d - 1].date()), "low": lo, "mid": mid, "high": hi,
                     "model_horizon": d in HORIZONS, "p_up": float(r[f"p{near}"]), "p_from": near})
    tr = meta.get("track_record", {})
    hz = {}
    for h in HORIZONS:
        p = float(r[f"p{h}"])
        base = float(r[f"base{h}"])
        lo, mid, hi = (last * math.exp(float(r[f"q{a}_{h}"])) for a in (10, 50, 90))
        rec = tr.get(str(h), {})
        why = json.loads(r[f"why{h}"]) if isinstance(r[f"why{h}"], str) else []
        cal = _calibrated(rec.get("calibration"), p)
        hz[str(h)] = {"p_up": p, "p_up_came_true": cal["rose"] if cal else None, "base_rate": base, "low": lo, "mid": mid, "high": hi, "reasons": why, "record": rec,
                      "sentences": sentences(nm, h, str(dates[h - 1].date()), p, base, lo, mid, hi, last, sym, sigma, why, rec, mk)}
    hist_d, hist_c = _history(ticker)
    return {"ticker": ticker, "name": nm, "market": mk, "currency_symbol": sym, "last_price": last, "as_of": str(asof.date()),
            "sigma_daily": sigma, "history": {"d": hist_d, "c": hist_c}, "days": days, "horizons": hz,
            "trained": meta.get("trained"), "models": meta.get("chosen"),
            "method": "LightGBM direction model pulled toward the base rate, and LightGBM quantile ranges with conformal widening, "
                      "trained on 23 markets; ranges between 1, 5 and 20 days are interpolated."}


def _calibrated(cal, p, slack=0.005):
    """The final-test group whose chances included p. Outside what the model ever said in testing: None (no evidence)."""
    for c in cal or []:
        if c["lo"] - slack <= p <= c["hi"] + slack:
            return c
    return None


def _date_words(iso: str) -> str:
    return pd.Timestamp(iso).strftime("%d %b").lstrip("0")


def sentences(nm, h, date, p, base, lo, mid, hi, last, sym, sigma, why, rec, mk) -> dict:
    days = f"{h} market day{'s' if h != 1 else ''}"
    out = {}
    out["range"] = (f"By {_date_words(date)} ({days}), {nm} will most likely be between {_money(lo, sym)} and {_money(hi, sym)}, "
                    f"around {_money(mid, sym)} in the middle. At the last close it was {_money(last, sym)}.")
    n = round(p * 100)
    out["sure"] = (f"{n} in 100 chance it ends higher: {sureness(p)}. "
                   f"For comparison, any stock in these markets ended higher {round(base * 100)} times in 100 over {days}.")
    cal = (rec or {}).get("calibration") or []
    c = _calibrated(cal, p)
    if cal and not c:
        out["sure"] += (f" In testing it never gave a chance this {'low' if p < cal[0]['lo'] else 'high'} "
                        f"(its chances ran from {round(cal[0]['lo'] * 100)} to {round(cal[-1]['hi'] * 100)} in 100), "
                        "so there is no record of how a chance like this turns out.")
    if c:
        said, rose = round(c["said"] * 100), round(c["rose"] * 100)
        out["sure"] += (f" When it said about {said} in 100 on markets it had never seen (2020-2026), the price really rose "
                        f"{rose} times in 100" + (", so read this chance as a little too hopeful." if said - rose >= 2 else
                                                  ", so read this chance as a little too gloomy." if rose - said >= 2 else ", about right."))
    a, m, b = (10000 * x / last for x in (lo, mid, hi))
    fx = "" if mk == "IN" else f" (if the rupee's value against the {'dollar' if sym == '$' else 'local currency'} stays the same)"
    out["money"] = (f"₹10,000 put in today would most likely be about {_rs(m)} after {days}{fx}, "
                    f"and 8 times in 10 somewhere between {_rs(a)} and {_rs(b)}.")
    if why:
        parts = [f"{w['words']} (points to {'higher' if w['toward'] == 'up' else 'lower'})" for w in why[:3]]
        out["reasons"] = ("The three things the model weighed most: " + "; ".join(parts) + ". These are patterns it found in "
                          "past prices of thousands of stocks (for example, a weak week is often followed by a small bounce), "
                          "not facts about the company.")
    else:
        out["reasons"] = "This model does not break its call into reasons."
    swing = sigma * math.sqrt(h) * 100
    out["wrong"] = (f"Over {days} this stock usually moves up or down by about {swing:.1f}%, so a surprise either way is ordinary. "
                    "The model reads only past prices and how many shares were traded: it knows nothing about results, news, announcements "
                    "or a crash of the whole market, any of which can push the price outside the range (2 times in 10 it lands outside anyway).")
    if rec:
        beats = rec.get("beats_best_rule")
        out["record"] = (f"Tested once on {rec.get('markets', 21)} markets it had never seen ({rec.get('period', '2020-2026')}): "
                         f"its up-or-down call was right {rec['right_per_100']:.0f} times in 100, against "
                         f"{rec['best_rule_per_100']:.0f} for "
                         + ("simply guessing \"up\" every time. " if rec.get("always_up_per_100", 0) >= rec.get("last_week_per_100", 0)
                            else "simply assuming last week's direction continues. ")
                         + ("It beats that guess, but only just. " if beats else "It does not beat that guess, so treat the up-or-down chance as a coin toss. ")
                         + f"Its 8-in-10 range really held {rec['range80_holds_pct']:.0f} times in 100, as it should.")
        out["honest"] = ("Trust the range, not the arrow." if not beats else "The range is reliable; the up-or-down lean is weak.")
    else:
        out["record"] = "No track record yet."
        out["honest"] = "No track record yet."
    return out
