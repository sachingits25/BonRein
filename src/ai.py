"""AI analyst: answers 'what if' questions about a stock, grounded in that company's own price history.

Claude (claude-opus-5-5) gets tools that MEASURE what happened to this stock around past events:
  - web_search (server tool)      -> find dates of past events (e.g. previous CEO changes)
  - price_reaction(ticker, date)  -> how the stock moved after that date, vs its index
  - biggest_moves(ticker)         -> largest daily moves and crashes, with dates
  - period_stats(ticker, a, b)    -> return/risk over any period
  - company_snapshot(ticker)      -> current valuation, trend, risk, fundamentals
Credentials: ANTHROPIC_API_KEY env var or a .env file in the project root (or `ant auth login`).
"""
import json
import os
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import forecast as fc
from data import INDEX, load_ticker

ROOT = Path(__file__).resolve().parent.parent
MODEL = "claude-opus-5-5"


def _load_env():
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()
_client = None


def client():
    """The SDK is imported here, not at the top: it took ~8 s of the app's ~17 s cold start and is only needed
    when someone actually asks the AI a question."""
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic()
    return _client


def configured() -> bool:
    """Credentials present? Checked without importing the SDK (run.bat polls this to know the app is up)."""
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                or (Path.home() / ".config" / "anthropic").exists())


# ------------------------------------------------------------------ tool implementations
def _market(t: str) -> str:
    from markets import market_of
    return market_of(t)


def _close(t: str) -> pd.Series:
    return load_ticker(t)["Close"]


def _r(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x) * 100, 2)


def price_reaction(ticker: str, event_date: str) -> dict:
    c = _close(ticker)
    idx = _close(INDEX[_market(ticker)])
    d = pd.Timestamp(event_date)
    if d < c.index[0] or d > c.index[-1]:
        return {"error": f"{ticker} has price data from {c.index[0].date()} to {c.index[-1].date()} only"}
    pos = c.index.searchsorted(d)  # first trading day on/after the event
    base_pos = max(pos - 1, 0)      # close BEFORE the event
    out = {"ticker": ticker, "event_date": event_date, "first_trading_day": str(c.index[pos].date()),
           "price_before": round(float(c.iloc[base_pos]), 2), "windows_pct": {}}
    for label, n in [("1 day", 1), ("1 week", 5), ("1 month", 21), ("3 months", 63), ("1 year", 252)]:
        end = base_pos + n
        if end >= len(c):
            continue
        stock = c.iloc[end] / c.iloc[base_pos] - 1
        i0 = idx.asof(c.index[base_pos])
        i1 = idx.asof(c.index[end])
        mkt = i1 / i0 - 1 if i0 and i1 else np.nan
        out["windows_pct"][label] = {"stock": _r(stock), "index": _r(mkt), "excess": _r(stock - mkt)}
    if base_pos >= 21:
        out["run_up_1_month_before_pct"] = _r(c.iloc[base_pos] / c.iloc[base_pos - 21] - 1)
    win = c.iloc[base_pos: base_pos + 64]
    out["worst_fall_within_3_months_pct"] = _r((win / win.cummax() - 1).min())
    return out


def biggest_moves(ticker: str, n: int = 10) -> dict:
    c = _close(ticker)
    r = c.pct_change().dropna()
    r = r[r.abs() < 0.8]
    up = r.nlargest(n)
    down = r.nsmallest(n)
    dd = c / c.cummax() - 1
    crashes, seen = [], set()
    for trough in dd.nsmallest(400).index:
        peak = c.loc[:trough].idxmax()
        if peak in seen:
            continue
        seen.add(peak)
        rec = c.loc[trough:][c.loc[trough:] >= c.loc[peak]]
        crashes.append({"peak": str(peak.date()), "bottom": str(trough.date()), "fall_pct": _r(dd.loc[trough]),
                        "recovered_on": str(rec.index[0].date()) if len(rec) else "not yet"})
        if len(crashes) == 5:
            break
    return {"ticker": ticker,
            "biggest_up_days": [{"date": str(k.date()), "pct": _r(v)} for k, v in up.items()],
            "biggest_down_days": [{"date": str(k.date()), "pct": _r(v)} for k, v in down.items()],
            "biggest_crashes": crashes}


def period_stats(ticker: str, start: str, end: str) -> dict:
    c = _close(ticker).loc[start:end]
    if len(c) < 5:
        return {"error": "not enough data in that period"}
    r = c.pct_change().dropna()
    yrs = len(c) / 252
    idx = _close(INDEX[_market(ticker)]).loc[start:end]
    return {"ticker": ticker, "from": str(c.index[0].date()), "to": str(c.index[-1].date()),
            "total_return_pct": _r(c.iloc[-1] / c.iloc[0] - 1),
            "per_year_pct": _r((c.iloc[-1] / c.iloc[0]) ** (1 / yrs) - 1) if yrs > 0.5 else None,
            "index_return_pct": _r(idx.iloc[-1] / idx.iloc[0] - 1) if len(idx) > 1 else None,
            "volatility_pct": _r(r.std() * np.sqrt(252)),
            "worst_fall_pct": _r((c / c.cummax() - 1).min())}


SNAPSHOT_FN = None  # set by app.py: returns the company analysis dict
SEARCH_FN = None    # set by app.py: company name/ticker search


def find_ticker(query: str) -> dict:
    return {"matches": [{"ticker": r["t"], "name": r["n"], "market": r["mk"]} for r in SEARCH_FN(query)]}


def ml_forecast(ticker: str) -> dict:
    return fc.summary(ticker)


def company_snapshot(ticker: str) -> dict:
    d = SNAPSHOT_FN(ticker)
    keep = ["name", "sector", "industry", "country", "market_cap", "pe", "pb", "div_yield", "roe", "margin",
            "beta", "stats", "trend_stats", "held_by", "quant_score"]
    out = {k: d.get(k) for k in keep}
    out["fund_lenses"] = [{k: l.get(k) for k in ("fund", "idea", "verdict", "note")} for l in d.get("lenses", [])]
    out["summary"] = (d.get("summary") or "")[:1200]
    return out


TOOLS = [
    {"name": "price_reaction", "eager_input_streaming": True,
     "description": "Measure how a stock moved after a specific past date (an event): returns for 1 day, 1 week, "
                    "1 month, 3 months, 1 year after, compared with its market index, plus the run-up before and "
                    "the worst fall within 3 months. Use this for EVERY past event you cite.",
     "input_schema": {"type": "object", "properties": {
         "ticker": {"type": "string", "description": "Yahoo ticker, e.g. AAPL or RELIANCE.NS"},
         "event_date": {"type": "string", "description": "YYYY-MM-DD"}},
         "required": ["ticker", "event_date"], "additionalProperties": False}},
    {"name": "biggest_moves", "eager_input_streaming": True,
     "description": "The stock's largest single-day rises and falls and its 5 biggest crashes (peak, bottom, depth, "
                    "recovery date) over its whole history. Useful to find historical shocks to investigate.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}},
                      "required": ["ticker"], "additionalProperties": False}},
    {"name": "period_stats", "eager_input_streaming": True,
     "description": "Return, yearly growth, volatility and worst fall of a stock between two dates, vs its index.",
     "input_schema": {"type": "object", "properties": {
         "ticker": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"}},
         "required": ["ticker", "start", "end"], "additionalProperties": False}},
    {"name": "company_snapshot", "eager_input_streaming": True,
     "description": "Current state of a company: valuation, fundamentals, whole-history stats, trend, and how "
                    "momentum / trend / mean-reversion / low-vol / quality strategies currently rate it.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}},
                      "required": ["ticker"], "additionalProperties": False}},
    {"name": "find_ticker", "eager_input_streaming": True,
     "description": "Find the ticker of a company in the app (S&P 500 and Nifty 500) from its name, e.g. 'tata motors'.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}},
                      "required": ["query"], "additionalProperties": False}},
    {"name": "ml_forecast", "eager_input_streaming": True,
     "description": "The app's machine-learning forecast for the next week and month: probability the price is higher, "
                    "median move, chance of +/-5%, 90% range, plus how the model did on unseen history vs always guessing 'up'.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}},
                      "required": ["ticker"], "additionalProperties": False}},
    {"type": "web_search_20260318", "name": "web_search", "max_uses": 5},
]
FUNCS = {"price_reaction": price_reaction, "biggest_moves": biggest_moves, "period_stats": period_stats,
         "company_snapshot": company_snapshot, "find_ticker": find_ticker, "ml_forecast": ml_forecast}
REQUIRED = {t["name"]: t["input_schema"]["required"] for t in TOOLS if "input_schema" in t}

SYSTEM = """You are the AI analyst inside yfinance, a student-built stock research app covering S&P 500 and Nifty 500 companies.
You are usually asked about one company; if no company is open, use find_ticker to identify it (you can also answer general market questions).
The user asks "what if" questions about a company (e.g. "what if the CEO is removed?", "what if oil doubles?", "what if they lose a big lawsuit?").

Ground every answer in THIS company's own history, measured with the tools:
1. Find comparable past events for this company (use web_search to find exact dates, e.g. previous CEO changes, scandals, demergers). If the company has few, use close peers in the same market.
2. Call price_reaction for each event date you rely on. Never quote a past price move you did not measure.
3. Check the company's current state with company_snapshot (valuation, trend, volatility). The same shock hits a stretched, high-P/E stock differently from a cheap, calm one.
4. For near-term questions also check ml_forecast, and say plainly whether the model beat simply guessing "up" on unseen history.
5. Give a scenario answer: bear / base / bull with rough probabilities and % move ranges over about 1 week, 3 months and 1 year, and what would push it toward each.

For simple factual or quick questions, answer briefly (2-5 sentences) without the full scenario format.
Format for what-if questions (markdown): a one-line bottom line first; a short table of past comparable events with measured reactions (stock vs index); the scenarios; 2-3 key things to watch. Keep it tight, roughly 250-400 words.
Be honest that this is scenario analysis from history, not a prediction, and end with one short line saying it is not financial advice. Write for a smart beginner: explain any jargon in a few words."""


def _valid(name: str, args) -> bool:
    return isinstance(args, dict) and all(isinstance(args.get(k), str) and args.get(k) for k in REQUIRED[name])


def _run_tool(name: str, args: dict) -> str:
    try:
        return json.dumps(FUNCS[name](**args), default=str)
    except FileNotFoundError:
        return json.dumps({"error": f"no price data for {args.get('ticker')}"})
    except Exception as e:  # report back to the model instead of crashing the chat
        return json.dumps({"error": str(e)})


def ask(ticker: str, name: str, history: list[dict], question: str):
    """Generator of event dicts for the frontend: text / status / done / error."""
    import anthropic
    intro = (f"Today is {date.today().isoformat()}. The company open in the app is {name} (ticker {ticker}, "
             f"{'India, NSE' if ticker.endswith('.NS') else 'USA'})." if ticker else
             f"Today is {date.today().isoformat()}. No company is open; the user is on the home page.")
    messages = [{"role": "user", "content": intro + "\n\n" + (history[0]["text"] if history else question)}]
    if history:
        for h in history[1:]:
            messages.append({"role": "assistant" if h["role"] == "ai" else "user", "content": h["text"]})
        messages.append({"role": "user", "content": question})

    try:
        c = client()
    except Exception:
        yield {"type": "error", "message": "NO_KEY"}
        return

    json_retries = 0
    for _ in range(12):  # safety cap on tool rounds
        try:
            with c.beta.messages.stream(
                model=MODEL,
                max_tokens=64000,
                system=SYSTEM,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": "medium"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                for event in stream:
                    if event.type == "text":
                        yield {"type": "text", "text": event.text}
                    elif event.type == "content_block_start":
                        b = event.content_block
                        if b.type == "server_tool_use":
                            yield {"type": "status", "text": "Searching the web for past events…"}
                        elif b.type == "tool_use":
                            yield {"type": "status", "text": f"Measuring: {b.name.replace('_', ' ')}…"}
                        elif b.type == "thinking":
                            yield {"type": "status", "text": "Thinking…"}
                response = stream.get_final_message()
            json_retries = 0
        except ValueError:  # tool input JSON the SDK could not parse at all: re-issue the turn
            json_retries += 1
            if json_retries > 2:
                yield {"type": "error", "message": "The model sent a malformed tool call. Please try again."}
                return
            continue
        except anthropic.AuthenticationError:
            yield {"type": "error", "message": "NO_KEY"}
            return
        except TypeError as e:  # raised by the SDK when no credentials are configured at all
            if "authentication" in str(e).lower():
                yield {"type": "error", "message": "NO_KEY"}
                return
            raise
        except anthropic.RateLimitError:
            yield {"type": "error", "message": "Rate limited by the API. Wait a minute and try again."}
            return
        except anthropic.APIStatusError as e:
            yield {"type": "error", "message": f"API error ({e.status_code}): {e.message}"}
            return
        except anthropic.APIConnectionError:
            yield {"type": "error", "message": "Could not reach the Claude API. Check your internet connection."}
            return

        if response.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": response.content})
            continue
        tool_uses = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason == "refusal":
            yield {"type": "text", "text": "\n\n_The model declined to answer this one. Try rephrasing._"}
            break
        if not tool_uses:
            break
        if response.stop_reason == "max_tokens":
            yield {"type": "error", "message": "The answer was cut off. Please ask a narrower question."}
            return
        results = []
        for b in tool_uses:
            if not _valid(b.name, b.input):
                results.append({"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                                "content": json.dumps({"INVALID_JSON": json.dumps(b.input, default=str)})})
                continue
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": _run_tool(b.name, b.input)})
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": results})
        yield {"type": "text", "text": "\n\n"}
    yield {"type": "done"}
