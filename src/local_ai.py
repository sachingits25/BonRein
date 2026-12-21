"""Built-in analyst: answers chat questions from the app's own data. No API key or internet AI needed.

How it works (explainable in an interview):
1. Find which company the question is about (the open company page, or names / tickers in the text).
2. Detect what kind of question it is: forecast, CEO change, recession, other "what if" shock,
   worst crashes, comparison, risk, "should I buy", or a general overview.
3. Measure the answer from the stock's own full price history (the same functions the Claude tools use)
   and the ML forecast, then write it up from templates with bear / base / bull scenarios.
"""
import re
import time

import numpy as np

import ai
import forecast as fc

TOPFC_FN = None  # set by app.py: returns the pre-computed home-page forecasts

STOP = set("""what if the a an of is are be will would could should to for in on at and or vs versus with its it this that
my me i you how why when who which next week month year years day days tomorrow today happen happens happened price stock
stocks share shares company companies ceo cfo chairman founder removed fired resigns resign leaves left quits buy sell hold
good bad risk risky riskier safer more less than does do did can about tell explain forecast predict prediction outlook
market markets crash crashes worst best recession war oil rate rates interest inflation from into up down rise fall higher
lower now india indian usa us american bank banks energy tech sector new big biggest after before during get gets got
much many some any all there their they them our was were has have had not no yes give show compare between other
suppose imagine scenario double doubles halves happen""".split())
ALIAS = {"google": "GOOGL", "facebook": "META", "insta": "META", "whatsapp": "META"}

CRISES = {
    "US": [("Dot-com bust", "2000-03-24", "2002-10-09"), ("2008 financial crisis", "2007-10-09", "2009-03-09"),
           ("COVID crash", "2020-02-19", "2020-03-23"), ("2022 rate-hike bear market", "2022-01-03", "2022-10-12")],
    "IN": [("2008 financial crisis", "2008-01-08", "2009-03-09"), ("2015-16 slowdown", "2015-03-04", "2016-02-25"),
           ("COVID crash", "2020-01-14", "2020-03-23"), ("2024-25 correction", "2024-09-26", "2025-03-03")],
}
OIL = {"Energy": "usually **gains**: higher oil prices lift producers' profits",
       "Industrials": "usually **hurt**: fuel and input costs rise (airlines most of all)",
       "Consumer Cyclical": "usually **hurt**: shoppers spend more on fuel and less on everything else",
       "Basic Materials": "**mixed**: some chemicals/paints lose margin, miners can gain",
       "Utilities": "**mildly hurt** if fuel costs can't be passed on",
       "Technology": "**little direct effect**, mostly through the wider market mood"}

DISCLAIMER = "\n\n*Built-in analyst: measured from this stock's own price history and the ML model. Not financial advice.*"


# ------------------------------------------------------------------ helpers
def p(x, d=1):
    """fraction -> signed percent text"""
    return "–" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x * 100:+.{d}f}%"


def pp(x):
    return "–" if x is None else f"{round(x * 100)}%"


def money(v, t):
    return "–" if v is None else ("₹" if t.endswith(".NS") else "$") + f"{v:,.2f}"


def find_companies(q: str) -> list[dict]:
    found = []
    for w in re.findall(r"[A-Za-z][A-Za-z&\-]*(?:\.NS)?", q):
        lw = w.lower()
        if lw in STOP or (len(lw) < 3 and not w.isupper()):
            continue
        lw = ALIAS.get(lw, lw).lower()
        hits = ai.SEARCH_FN(lw)
        hit = next((h for h in hits if h["sym"].lower() == lw or h["t"].lower() == lw), None)
        if not hit and len(lw) >= 4:
            hit = next((h for h in hits if re.search(r"\b" + re.escape(lw), h["n"].lower())), None)
        if hit and hit["t"] not in [f["t"] for f in found]:
            found.append(hit)
    return found


def kind(q: str, n_comp: int) -> str:
    ql = q.lower()
    if n_comp >= 2 and re.search(r"riskier|safer|compare|\bvs\b|versus|better|\bor\b", ql):
        return "compare"
    if re.search(r"\bceo|chairman|founder|management|leadership|resign|fired|steps? down|removed|ousted|boss", ql):
        return "leader"
    if re.search(r"(worst|biggest|largest) (crash|fall|drop|day)|drawdown|crashed", ql):
        return "history"
    if re.search(r"recession|bear market|downturn|crisis|depression|slowdown|market (crash|falls)|pandemic|covid", ql):
        return "recession"
    if re.search(r"what if|suppose|imagine|scenario|happens? if|\bif\b", ql):
        return "shock"
    if re.search(r"forecast|predict|next (week|month)|tomorrow|outlook|go up|go down|expected|chance", ql):
        return "forecast"
    if re.search(r"should i|\bbuy\b|\bsell\b|invest", ql):
        return "buy"
    if re.search(r"risk|volatil|safe", ql):
        return "risk"
    return "overview"


def shock_profile(t: str, n: int = 12) -> list[dict]:
    """The stock's biggest one-day falls (at least ~6 weeks apart) and what happened afterwards."""
    c = ai._close(t)
    r = c.pct_change().dropna()
    r = r[r.abs() < 0.8]
    days = []
    for d, v in r.nsmallest(120).items():
        if all(abs((d - x).days) > 45 for x, _ in days):
            days.append((d, v))
        if len(days) == n:
            break
    rows = []
    for d, v in days:
        pos = c.index.get_loc(d)
        fwd = lambda k: c.iloc[pos + k] / c.iloc[pos] - 1 if pos + k < len(c) else np.nan
        pre = c.iloc[pos - 1]
        after = c.iloc[pos:]
        rec = after[after >= pre]
        rows.append({"date": str(d.date()), "day": v, "w1": fwd(5), "m1": fwd(21), "m3": fwd(63), "y1": fwd(252),
                     "rec": (c.index.get_loc(rec.index[0]) - pos) if len(rec) else None})
    return rows


def shock_table(rows, k=6):
    out = "| Date | That day | 1 week later | 1 month | 3 months | Back to pre-fall price |\n|---|---|---|---|---|---|\n"
    for r in rows[:k]:
        rec = "not yet" if r["rec"] is None else (f"{r['rec']} days" if r["rec"] < 60 else f"{r['rec'] / 21:.0f} months")
        out += f"| {r['date']} | {p(r['day'])} | {p(r['w1'])} | {p(r['m1'])} | {p(r['m3'])} | {rec} |\n"
    return out


def shock_summary(rows):
    m3 = np.array([r["m3"] for r in rows if not np.isnan(r["m3"])])
    recs = [r["rec"] for r in rows if r["rec"] is not None]
    return {"m3_q25": np.percentile(m3, 25), "m3_med": np.median(m3), "m3_q75": np.percentile(m3, 75),
            "up_share": float((m3 > 0).mean()), "rec_med": int(np.median(recs)) if recs else None,
            "n": len(m3), "never": sum(r["rec"] is None for r in rows)}


def scenarios(t, price, cases):
    out = "| Scenario | Rough odds | Day 1 | In ~3 months | Price then |\n|---|---|---|---|---|\n"
    for name, odds, d1, m3 in cases:
        total = (1 + d1) * (1 + m3) - 1
        out += f"| **{name}** | {odds} | {p(d1)} | {p(total)} | {money(price * (1 + total), t)} |\n"
    return out


def forecast_line(t):
    s = fc.summary(t)
    if "error" in s:
        return ""
    w, m = s["next_week"], s["next_month"]
    return (f"**Baseline with no event (ML model):** {pp(w['p_up'])} chance higher in 1 week, {pp(m['p_up'])} in 1 month, "
            f"median 1-month move {p(m['median_ret'])}.")


OIL_NAMES = {
    "IN": {"hurt": "oil marketing companies (BPCL, HPCL, Indian Oil) when they can't pass on prices, airlines (InterGlobe/IndiGo), "
                   "paints (Asian Paints, Berger), tyres (MRF, Apollo), chemicals, and the rupee: India imports ~85% of its oil",
           "help": "oil producers (ONGC, Oil India); Reliance is mixed (refining margins vs retail and telecom)"},
    "US": {"hurt": "airlines (Delta, United), cruise lines, truckers and parcel firms, chemical makers, and shoppers' spending (retailers)",
           "help": "oil producers and services (ExxonMobil, Chevron, ConocoPhillips, Schlumberger), refiners for a while"},
}


def a_oil_market(q):
    mk = "IN" if re.search(r"india|nifty|sensex|rupee", q.lower()) else "US"
    n = OIL_NAMES[mk]
    sectors = "\n".join(f"- **{k}:** {v}" for k, v in OIL.items())
    return f"""## What if oil prices double? ({'India' if mk == 'IN' else 'USA'})
**Likely hurt:** {n['hurt']}.

**Likely helped:** {n['help']}.

**By sector, in general:**
{sectors}

**The bigger picture:** a sudden doubling of oil has usually come with a falling stock market (1973, 1990, 2008, 2022), because it pushes up inflation and interest rates.
{'For India it also widens the trade deficit and weakens the rupee.' if mk == 'IN' else ''}

Name one company (e.g. *"What if oil doubles: what happens to {'Asian Paints' if mk == 'IN' else 'Delta'}?"*) and I'll measure how it handled its past shocks."""


# ------------------------------------------------------------------ answers
def a_forecast(t, name, snap):
    s = fc.summary(t)
    if "error" in s:
        return f"Not enough clean price history to forecast {name}."
    w, m = s["next_week"], s["next_month"]
    price = s["last_price"]
    edge = (m.get("model_test_accuracy") or 0) - (m.get("always_up_accuracy") or 0)
    return f"""## {name}: what the model expects
Last price {money(price, t)} ({s['as_of']}).

| | Next week | Next month |
|---|---|---|
| Chance price is higher | **{pp(w['p_up'])}** | **{pp(m['p_up'])}** |
| Most likely move (median) | {p(w['median_ret'])} | {p(m['median_ret'])} |
| Chance of +5% or more | {pp(w['p_gain_5'])} | {pp(m['p_gain_5'])} |
| Chance of −5% or worse | {pp(w['p_loss_5'])} | {pp(m['p_loss_5'])} |
| 90% likely range | {money(w['range_90'][0], t)} – {money(w['range_90'][1], t)} | {money(m['range_90'][0], t)} – {money(m['range_90'][1], t)} |

**Compared with usual:** stocks in this market are higher after a month {pp(m.get('usual_chance_up'))} of the time, so the model is {'a bit more hopeful than' if m['p_up'] > (m.get('usual_chance_up') or 0.5) + 0.01 else 'a bit more cautious than' if m['p_up'] < (m.get('usual_chance_up') or 0.5) - 0.01 else 'about in line with'} usual.
**How much to trust it:** on years it never saw, it called 1-month direction right {pp(m.get('model_test_accuracy'))} of the time, vs {pp(m.get('always_up_accuracy'))} for always guessing "up" ({'a small edge' if edge > 0.01 else 'no real edge'}). Treat these as odds, not a prediction.

Open the company page and scroll to **AI / ML forecast** to watch the animated version."""


def a_leader(t, name, snap):
    rows = shock_profile(t)
    s = shock_summary(rows)
    price = ai._close(t).iloc[-1]
    vol = snap["stats"]["vol"] or 0.3
    big = max(0.04, 2.2 * vol / np.sqrt(252))
    return f"""## What if {name}'s CEO is removed?
The offline data has no list of past CEO changes, so I use the next best evidence: **how {name} behaved after its {s['n']} biggest sudden shocks**,
i.e. the days bad news hit hardest.

{shock_table(rows)}
After those shocks the stock was **higher 3 months later {pp(s['up_share'])} of the time** (median {p(s['m3_med'])}),
and usually got back to its pre-fall price in about **{s['rec_med']} trading days**{f" ({s['never']} times it never did)" if s['never'] else ""}.

**What usually matters:** a *planned* handover to a known successor often moves a large company less than 2%.
A *sudden* exit (scandal, board fight, health) more often costs about 3–8% on day one. The bigger risk is the months after, if strategy or key people change.

{scenarios(t, price, [("Bear: messy, sudden exit", "~25%", -big, s['m3_q25']),
                      ("Base: orderly handover", "~55%", -0.02, s['m3_med']),
                      ("Bull: market likes the new CEO", "~20%", 0.02, s['m3_q75'])])}
*Odds are rough judgment; the day-1 and 3-month moves come from {name}'s own history.*

{forecast_line(t)}"""


def a_recession(t, name, snap):
    mk = "IN" if t.endswith(".NS") else "US"
    c = ai._close(t)
    rows, ratios = [], []
    for label, a, b in CRISES[mk]:
        st = ai.period_stats(t, a, b)
        if "error" in st or st["index_return_pct"] is None or st["from"] > a[:4] + "-12-31":
            continue
        sr, ir = st["total_return_pct"] / 100, st["index_return_pct"] / 100
        pre = c.loc[:a].iloc[-1]
        after = c.loc[b:]
        rec = after[after >= pre]
        rows.append(f"| {label} | {st['from']} → {st['to']} | {p(sr, 0)} | {p(ir, 0)} | {str(rec.index[0].date()) if len(rec) else 'not yet'} |")
        if ir < -0.05:
            ratios.append(sr / ir)
    if not rows:
        return f"{name} wasn't listed during any of the crises I track, so I can't measure how it behaves in a recession." + "\n\n" + forecast_line(t)
    ratio = float(np.median(ratios)) if ratios else 1.0
    price = c.iloc[-1]
    idx_fall = -0.25 if mk == "US" else -0.30
    word = "more than" if ratio > 1.1 else "less than" if ratio < 0.9 else "about as much as"
    return f"""## What if a recession hits? ({name})
How {name} did in past market crashes (index peak → bottom, approximate dates):

| Crisis | Period | {name.split()[0]} | Market | Back to pre-crisis price on |
|---|---|---|---|---|
{chr(10).join(rows)}

**Pattern:** in these crashes {name} fell **{word} the market** (median {ratio:.1f}× the index fall).
A typical recession sell-off is around {p(idx_fall, 0)} for the {'S&P 500' if mk == 'US' else 'Nifty'}.

{scenarios(t, price, [("Bear: deep recession", "~25%", 0, ratio * idx_fall * 1.5),
                      ("Base: normal recession", "~50%", 0, ratio * idx_fall),
                      ("Bull: mild slowdown", "~25%", 0, ratio * idx_fall * 0.35)])}
*"Day 1" is 0 because a recession is gradual; the last column is the peak-to-bottom fall. Odds are rough judgment.*
Its beta (sensitivity to the market) is {snap.get('beta') or '–'}. The worst fall in its whole history was {p(snap['stats']['max_dd'], 0)}."""


def a_shock(t, name, snap, q):
    ql = q.lower()
    rows = shock_profile(t)
    s = shock_summary(rows)
    price = ai._close(t).iloc[-1]
    extra, d1 = "", -0.04
    if "oil" in ql:
        sec = snap.get("sector") or ""
        extra = f"**Oil shock and {sec or 'this sector'}:** {OIL.get(sec, 'mostly an indirect effect through the wider market')}.\n\n"
        d1 = 0.02 if sec == "Energy" else -0.02
    elif re.search(r"rate|interest|fed|rbi|inflation", ql):
        extra = "**Rates:** higher rates hit high-growth and high-debt companies hardest; banks can gain from wider margins.\n\n"
        d1 = -0.02
    elif re.search(r"lawsuit|fine|fraud|scandal|probe|sebi|\bsec\b|investigation|ban", ql):
        extra = "**Legal or regulatory hit:** these usually cause a sharp first-day fall; what follows depends on whether the fine is a one-off or changes the business.\n\n"
        d1 = -0.07
    elif re.search(r"earning|result|profit|guidance|miss|beat", ql):
        extra = "**Earnings surprise:** markets react within a day; a miss on *guidance* (future outlook) tends to hurt more than a miss on past numbers.\n\n"
        d1 = -0.06 if "beat" not in ql else 0.05
    elif re.search(r"war|attack|tariff|sanction|election", ql):
        extra = "**Geopolitical shock:** these usually hit the whole market first; companies with overseas sales or supply chains are most exposed.\n\n"
        d1 = -0.03
    return f"""## Scenario: {q.strip().rstrip('?')}?
{extra}I can't look up the future, but I can measure **how {name} reacted to its {s['n']} biggest sudden shocks**:

{shock_table(rows)}
3 months after a shock it was higher **{pp(s['up_share'])}** of the time (median {p(s['m3_med'])}); typical recovery ≈ {s['rec_med']} trading days.

{scenarios(t, price, [("Bear", "~25%", min(d1, 0) * 1.8 or -0.05, s['m3_q25']),
                      ("Base", "~50%", d1, s['m3_med']),
                      ("Bull", "~25%", max(d1, 0) or 0.01, s['m3_q75'])])}
*Day-1 sizes are typical ranges for this kind of news; the 3-month part is measured from {name}'s own history.*

{forecast_line(t)}"""


def a_history(t, name, snap):
    b = ai.biggest_moves(t, 5)
    cr = "\n".join(f"| {x['peak']} | {x['bottom']} | {x['fall_pct']:+.0f}% | {x['recovered_on']} |" for x in b["biggest_crashes"])
    dn = ", ".join(f"{x['date']} ({x['pct']:+.1f}%)" for x in b["biggest_down_days"][:5])
    up = ", ".join(f"{x['date']} ({x['pct']:+.1f}%)" for x in b["biggest_up_days"][:5])
    return f"""## {name}: biggest crashes in its history
| Peak | Bottom | Fall | Recovered on |
|---|---|---|---|
{cr}

**Worst single days:** {dn}
**Best single days:** {up}

Tip: on the company page, click those years in the **Every year's return** chart to zoom the price chart into them."""


def a_compare(comps):
    rows = []
    for c in comps[:4]:
        s = ai.company_snapshot(c["t"])
        st = s["stats"]
        rows.append((c, s, st))
    tbl = "| | " + " | ".join(c["n"] for c, _, _ in rows) + " |\n" + "|---" * (len(rows) + 1) + "|\n"
    def line(label, f):
        return f"| {label} | " + " | ".join(f(s, st) for _, s, st in rows) + " |\n"
    tbl += line("Yearly swings (volatility)", lambda s, st: pp(st["vol"]))
    tbl += line("Worst crash ever", lambda s, st: p(st["max_dd"], 0))
    tbl += line("Beta vs market", lambda s, st: f"{s['beta']:.2f}" if s.get("beta") else "–")
    tbl += line("Worst year", lambda s, st: f"{st['worst_year'][0]} {p(st['worst_year'][1], 0)}" if st.get("worst_year") else "–")
    tbl += line("Growth per year", lambda s, st: p(st["cagr"]))
    tbl += line("Sharpe (return per risk)", lambda s, st: f"{st['sharpe']:.2f}" if st.get("sharpe") is not None else "–")
    riskiest = max(rows, key=lambda r: r[2]["vol"] or 0)
    best = max(rows, key=lambda r: r[2].get("sharpe") or -9)
    return f"""## Comparison
{tbl}
**Riskier:** {riskiest[0]['n']}: its price swings the most ({pp(riskiest[2]['vol'])} a year).
**Best return for the risk taken (Sharpe):** {best[0]['n']}.
Note: an Indian stock's swings are partly the rupee and the market; compare each with its own index for fairness."""


def a_risk(t, name, snap):
    st = snap["stats"]
    lvl = "high" if st["vol"] > 0.4 else "moderate" if st["vol"] > 0.25 else "low"
    return f"""## How risky is {name}?
- **Yearly swings:** {pp(st['vol'])} ({lvl} for a large company; the broad market is around 15–20%).
- **Worst crash ever:** {p(st['max_dd'], 0)}. **Right now:** {p(st['cur_dd'])} below its all-time high.
- **Beta:** {snap.get('beta') or '–'} (1.0 = moves with the market).
- **Worst year:** {st['worst_year'][0]} ({p(st['worst_year'][1], 0)}). **Best year:** {st['best_year'][0]} ({p(st['best_year'][1], 0)}).

{forecast_line(t)}"""


def a_buy(t, name, snap):
    lenses = "\n".join(f"- **{l['fund']}** ({l['idea']}): {l['verdict']}" for l in snap["fund_lenses"])
    return f"""## Should you buy {name}?
I can't give personal investment advice, but here is what the data says:

**Style score:** {round((snap.get('quant_score') or 0) * 100)}/100 (momentum, trend, quality and calm combined). It describes the stock; it has not been tested as a forecast.

**How famous-fund-style rules see it today:**
{lenses}

{forecast_line(t)}

Things only you can decide: how long you'd hold, how much of your money it would be, and whether you could sit through a {p(snap['stats']['max_dd'], 0)} fall, which it has done before."""


def a_overview(t, name, snap):
    st = snap["stats"]
    return f"""## {name} at a glance
{(snap.get('summary') or '')[:300]}{'…' if len(snap.get('summary') or '') > 300 else ''}

- **Growth per year (whole history):** {p(st['cagr'])} over {st['years']} years
- **Last 12 months:** {p(st['ret_1y'])} · **now {p(st['cur_dd'])} below its peak**
- **Yearly swings:** {pp(st['vol'])} · **worst crash ever:** {p(st['max_dd'], 0)}
- **Style score:** {round((snap.get('quant_score') or 0) * 100)}/100 (describes the stock, not a forecast)

{forecast_line(t)}

Try asking: *"What if the CEO is removed?"*, *"What if a recession hits?"*, *"Forecast for next month?"* or *"What was its worst crash?"*"""


def a_home():
    top = TOPFC_FN() if TOPFC_FN else {}
    rows = []
    for mk in ("US", "IN"):
        for f in (top.get(mk) or [])[:5]:
            rows.append(f"| {f['n']} | {mk} | {pp(f['week']['p_up'])} | {pp(f['month']['p_up'])} | {p(f['month']['median_ret'])} |")
    tbl = ("\n**Model view on the largest companies:**\n\n| Company | Market | Higher in 1 week | Higher in 1 month | Median 1-month move |\n|---|---|---|---|---|\n"
           + "\n".join(rows)) if rows else ""
    return f"""## Hi! I'm the built-in yfinance analyst
Name a company (e.g. *Apple*, *Reliance*, *TCS*, *NVDA*) and ask:
- *"What if Apple's CEO is removed?"*: measured from how it handled past shocks
- *"What if a recession hits Infosys?"*: how it did in 2008, COVID, etc.
- *"Forecast for Tesla next month?"*: ML probabilities and price range
- *"Which is riskier: Tesla or Reliance?"*
- *"Worst crash of HDFC Bank?"*
{tbl}"""


def answer(ticker: str, name: str, question: str, history: list[dict]):
    """Generator of events, same format as ai.ask."""
    yield {"type": "status", "text": "Reading the question…"}
    comps = find_companies(question)
    if ticker and ticker not in [c["t"] for c in comps]:
        open_co = {"t": ticker, "sym": ticker.replace(".NS", ""), "n": name or ticker}
        if not comps:  # question is about the company page that's open
            comps = [open_co]
        elif len(comps) == 1 and kind(question, 2) == "compare":  # "is it riskier than Tesla?"
            comps = [open_co] + comps
    if not comps:  # follow-up like "and next month?": reuse the company from earlier in the chat
        for h in reversed(history):
            if h.get("role") == "user":
                comps = find_companies(h.get("text", ""))
                if comps:
                    break
    k = kind(question, len(comps))
    try:
        if not comps:
            text = a_oil_market(question) if "oil" in question.lower() else a_home()
        elif k == "compare":
            yield {"type": "status", "text": "Comparing " + " vs ".join(c["sym"] for c in comps[:4]) + "…"}
            text = a_compare(comps)
        else:
            c = comps[0]
            t, name = c["t"], c["n"]
            yield {"type": "status", "text": f"Measuring {c['sym']}'s full price history…"}
            snap = ai.company_snapshot(t)
            text = {"forecast": lambda: a_forecast(t, name, snap), "leader": lambda: a_leader(t, name, snap),
                    "recession": lambda: a_recession(t, name, snap), "shock": lambda: a_shock(t, name, snap, question),
                    "history": lambda: a_history(t, name, snap), "risk": lambda: a_risk(t, name, snap),
                    "buy": lambda: a_buy(t, name, snap)}.get(k, lambda: a_overview(t, name, snap))()
        text += DISCLAIMER
    except Exception as e:  # never leave the chat hanging
        yield {"type": "error", "message": f"Couldn't analyse that ({e}). Try naming the company, e.g. 'What if Apple's CEO left?'"}
        return
    for i in range(0, len(text), 60):  # stream it out like typing
        yield {"type": "text", "text": text[i:i + 60]}
        time.sleep(0.012)
    yield {"type": "done"}
