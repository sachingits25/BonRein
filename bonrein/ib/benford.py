"""Benford's Law fraud checker: a forensic audit test on any list of amounts (ledger, invoices, expenses, payments).

In many naturally occurring sets of amounts the leading digit is 1 about 30.1% of the time and 9 only 4.6% of the time:
P(first digit = d) = log10(1 + 1/d). Invented or manipulated numbers usually break this pattern, for example many
payments just under an approval limit (lots of 4s when the limit is 5,000). The thresholds below are the ones
published by Mark Nigrini for auditors (mean absolute deviation, MAD) and the usual z-test per digit.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy import stats

from . import charts
from .core import Field, Result, Table, Tool, register

# Nigrini's MAD conformity ranges: (upper bound, verdict)
MAD_RANGES = {
    "first": [(0.006, "Close conformity"), (0.012, "Acceptable conformity"), (0.015, "Marginally acceptable"), (np.inf, "Nonconformity")],
    "two": [(0.0012, "Close conformity"), (0.0018, "Acceptable conformity"), (0.0022, "Marginally acceptable"), (np.inf, "Nonconformity")],
}
TONE = {"Close conformity": "up", "Acceptable conformity": "up", "Marginally acceptable": "amber", "Nonconformity": "down"}
RAG = {"up": "green", "amber": "amber", "down": "red"}
TESTS = ["First digit", "First two digits"]
AMOUNT_WORDS = ["amount", "amt", "value", "debit", "credit", "total", "net", "gross", "paid", "payment", "invoice", "sum", "rs", "inr", "usd"]
GROUP_WORDS = ["vendor", "supplier", "party", "payee", "customer", "employee", "user", "approver", "account", "ledger", "name"]
MIN_RECORDS = 50  # below this Benford tests say very little


# ------------------------------------------------------------------ pure maths
def expected(test: str = "first") -> pd.Series:
    """Benford's expected proportions: digits 1-9 (first) or 10-99 (first two). P(d) = log10(1 + 1/d)."""
    d = np.arange(1, 10) if test == "first" else np.arange(10, 100)
    return pd.Series(np.log10(1 + 1 / d), index=d)


def leading(values, test: str = "first") -> pd.Series:
    """Leading digit(s) of each amount. Signs are ignored; zero, blanks and (for two digits) amounts below 10 are dropped."""
    x = pd.to_numeric(pd.Series(values), errors="coerce").abs()
    x = x[np.isfinite(x) & (x > 0)]
    if test == "two":
        x = x[x >= 10]
    if x.empty:
        return pd.Series(dtype=int, index=x.index)
    k = 1 if test == "first" else 2
    e = np.floor(np.log10(x.to_numpy())) - (k - 1)
    lead = np.floor(x.to_numpy() / 10.0 ** e + 1e-9).astype(int)  # 1e-9: 2.9999999 from float error is still 3
    lo, hi = (1, 9) if k == 1 else (10, 99)
    lead = np.where(lead > hi, hi, np.where(lead < lo, lo, lead))  # guard against float rounding at the edges
    return pd.Series(lead, index=x.index)


def digit_table(digits: pd.Series, test: str = "first") -> pd.DataFrame:
    """Observed vs expected counts with a z-statistic per digit (with continuity correction 1/(2n))."""
    exp = expected(test)
    n = len(digits)
    cnt = digits.value_counts().reindex(exp.index, fill_value=0)
    obs = cnt / n if n else cnt * 0.0
    diff = (obs - exp).abs()
    corr = 1 / (2 * n) if n else 0
    num = np.where(diff > corr, diff - corr, diff)
    z = num / np.sqrt(exp * (1 - exp) / n) if n else exp * np.nan
    df = pd.DataFrame({"Digit": exp.index, "Count": cnt.values, "Expected count": (exp * n).values, "Actual %": obs.values,
                       "Expected %": exp.values, "Difference": (obs - exp).values, "Z-stat": np.asarray(z, dtype=float)})
    df["Flag"] = np.where((df["Z-stat"] > 1.96) & (df["Difference"] > 0), "Too many",
                          np.where((df["Z-stat"] > 1.96) & (df["Difference"] < 0), "Too few", ""))
    return df


def mad(table: pd.DataFrame) -> float:
    """Mean absolute deviation between actual and expected proportions."""
    return float(table["Difference"].abs().mean())


def verdict(m: float, test: str = "first") -> str:
    for hi, label in MAD_RANGES[test]:
        if m <= hi:
            return label
    return "Nonconformity"


def chi_square(table: pd.DataFrame) -> tuple[float, float]:
    """Chi-square goodness-of-fit statistic and p-value (very sensitive on large files: read with MAD)."""
    n = table["Count"].sum()
    if not n:
        return float("nan"), float("nan")
    e = table["Expected count"].to_numpy()
    chi = float((((table["Count"].to_numpy() - e) ** 2) / e).sum())
    return chi, float(stats.chi2.sf(chi, len(table) - 1))


def analyse(values, test: str = "first") -> dict:
    """Everything for one set of amounts: digits, table, MAD, verdict, chi-square."""
    d = leading(values, test)
    t = digit_table(d, test)
    m = mad(t) if len(d) else float("nan")
    chi, p = chi_square(t)
    return {"digits": d, "table": t, "n": len(d), "mad": m, "verdict": verdict(m, test) if len(d) else "No data", "chi": chi, "p": p}


def by_group(df: pd.DataFrame, amount: str, group: str, test: str = "first", min_n: int = 30) -> pd.DataFrame:
    """MAD per vendor / user / account, worst first, so the reviewer knows whom to look at."""
    rows = []
    for g, sub in df.groupby(group, dropna=True):
        a = analyse(sub[amount], test)
        if a["n"] < min_n:
            continue
        top = a["table"].sort_values("Z-stat", ascending=False).iloc[0]
        rows.append({group: g, "Records": a["n"], "Total amount": float(pd.to_numeric(sub[amount], errors="coerce").abs().sum()),
                     "MAD": a["mad"], "Verdict": a["verdict"], "Most unusual digit": int(top["Digit"]),
                     "Its actual %": top["Actual %"], "Its expected %": top["Expected %"]})
    out = pd.DataFrame(rows)
    return out.sort_values("MAD", ascending=False).reset_index(drop=True) if not out.empty else out


def duplicates(amounts: pd.Series, top: int = 15) -> pd.DataFrame:
    """Number duplication test: the exact amounts that repeat most often (split invoices, copied payments)."""
    a = pd.to_numeric(amounts, errors="coerce").abs()
    a = a[a > 0].round(2)
    vc = a.value_counts()
    vc = vc[vc > 1].head(top)
    return pd.DataFrame({"Amount": vc.index, "Times used": vc.values, "Total": vc.index * vc.values})


# ------------------------------------------------------------------ sample data
def sample_ledger(n: int = 2400, seed: int = 7) -> pd.DataFrame:
    """A made-up payments ledger. Most vendors are genuine (log-uniform amounts follow Benford); one vendor,
    'Sunrise Traders', is paid many amounts just under a 50,000 approval limit, which Benford should catch."""
    rng = np.random.default_rng(seed)
    vendors = ["Apex Stationers", "BlueLine Logistics", "Citrus IT Services", "Delta Power", "Evergreen Foods", "Futura Print",
               "Global Couriers", "Harbor Rentals"]
    genuine = 10 ** rng.uniform(2, 6, n)  # 100 to 1,000,000: spans whole orders of magnitude, so it follows Benford
    v = rng.choice(vendors, n)
    m = 260
    fraud = rng.uniform(45000, 49999, m).round(0)  # just below the 50,000 approval limit
    df = pd.DataFrame({"Date": pd.Timestamp("2025-04-01") + pd.to_timedelta(rng.integers(0, 365, n + m), "D"),
                       "Vendor": np.concatenate([v, np.repeat("Sunrise Traders", m)]),
                       "Amount": np.concatenate([genuine.round(2), fraud])})
    df = df.sample(frac=1, random_state=seed).reset_index(drop=True)
    df.insert(0, "Voucher", [f"PV-{10001 + i}" for i in range(len(df))])
    return df


# ------------------------------------------------------------------ helpers
def pick_column(df: pd.DataFrame, wanted: str, kind: str) -> str | None:
    """A column by name (case-insensitive, partial ok), or a good guess: amount = numeric column named like an amount
    with the most values; group = text column named like a vendor/party."""
    cols = list(df.columns)
    if wanted:
        w = wanted.strip().lower()
        for c in cols:
            if str(c).strip().lower() == w:
                return c
        for c in cols:
            if w in str(c).lower():
                return c
        raise ValueError(f"No column called '{wanted}'. Columns in the file: {', '.join(map(str, cols))}")
    if kind == "amount":
        num = [c for c in cols if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]
        num = [c for c in num if not any(k in str(c).lower() for k in ("id", "no", "number", "code", "year", "qty", "quantity"))] or num
        if not num:
            return None
        named = [c for c in num if any(k in str(c).lower() for k in AMOUNT_WORDS)]
        return max(named or num, key=lambda c: (pd.to_numeric(df[c], errors="coerce").abs() > 0).sum())
    txt = [c for c in cols if (pd.api.types.is_string_dtype(df[c]) or df[c].dtype == object) and 1 < df[c].nunique() <= max(2, len(df) // 5)]
    named = [c for c in txt if any(k in str(c).lower() for k in GROUP_WORDS)]
    return named[0] if named else None


def benford_chart(t: pd.DataFrame, test: str, title: str) -> go.Figure:
    colors = [charts.RED if f == "Too many" else (charts.ORANGE if f == "Too few" else charts.BLUE) for f in t["Flag"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=t["Digit"], y=t["Actual %"], name="Actual", marker_color=colors,
                         hovertemplate="Digit %{x}: %{y:.1%}<extra>Actual</extra>"))
    fig.add_trace(go.Scatter(x=t["Digit"], y=t["Expected %"], name="Benford expected", mode="lines+markers" if test == "first" else "lines",
                             line={"color": charts.GOLD, "width": 3}, hovertemplate="Digit %{x}: %{y:.1%}<extra>Expected</extra>"))
    charts.base(fig, title, 420, "Share of records", "Leading digit" if test == "first" else "First two digits")
    fig.update_yaxes(tickformat=".0%")
    fig.update_xaxes(dtick=1 if test == "first" else 10)
    return fig


# ------------------------------------------------------------------ tool
def run_benford(x: dict) -> Result:
    test = "two" if x.get("test") == "First two digits" else "first"
    if x.get("file"):
        from .api import upload_path
        from .upload import read_table
        df = read_table(upload_path(x["file"]), x.get("sheet") or None)
        src = "your file"
    else:
        df = sample_ledger()
        src = "the sample payments ledger"
    if df.empty:
        raise ValueError("The file has no rows to test.")
    amount = pick_column(df, x.get("amount_col") or "", "amount")
    if amount is None:
        raise ValueError("Could not find a column of amounts. Type its name in 'Amount column'.")
    if not pd.api.types.is_numeric_dtype(df[amount]):
        from .upload import to_number
        df[amount] = to_number(df[amount])
    minimum = float(x.get("min_amount") or 0)
    df = df[pd.to_numeric(df[amount], errors="coerce").abs() >= max(minimum, 1e-12)]
    group = pick_column(df, x.get("group_col") or "", "group")

    a = analyse(df[amount], test)
    t = a["table"]
    r = Result(f"Benford's Law fraud check · {amount}", currency=x.get("currency") or "INR")
    if a["n"] == 0:
        raise ValueError(f"No usable amounts in '{amount}' (all blank, zero or below the minimum).")
    if a["n"] < MIN_RECORDS:
        r.warnings.append(f"Only {a['n']} records. Benford tests need a few hundred amounts to mean much; treat this as a rough guide.")
    tone = TONE.get(a["verdict"], "")
    flagged = t[t["Flag"] == "Too many"].sort_values("Z-stat", ascending=False)
    r.metric("Verdict", a["verdict"], "text", tone=tone, sub="Nigrini MAD test",
             help="Close or acceptable conformity: nothing unusual. Marginal or nonconformity: some amounts may be invented, split or rounded. Investigate the flagged digits.")
    r.metric("Records tested", a["n"], "int", sub=f"from {src}")
    r.metric("MAD", a["mad"], "num", sub=f"nonconformity above {MAD_RANGES[test][2][0]:g}",
             help="Mean absolute deviation: the average gap between the actual and the expected share of each digit.")
    r.metric("Chi-square p-value", a["p"], "num", sub="below 0.05 = differs",
             help="Very sensitive with thousands of records, so auditors give more weight to MAD.")
    r.metric("Suspicious digits", len(flagged), "int", tone="down" if len(flagged) else "up",
             sub=", ".join(str(int(d)) for d in flagged["Digit"].head(5)) or "none")

    items = [{"name": "Overall pattern", "status": RAG.get(tone, "amber"), "value": a["verdict"],
              "explain": f"MAD {a['mad']:.4f} on {a['n']:,} amounts."}]
    for _, row in flagged.head(4).iterrows():
        items.append({"name": f"Digit {int(row['Digit'])} appears too often", "status": "red",
                      "value": f"{row['Actual %']:.1%} vs {row['Expected %']:.1%} expected",
                      "explain": f"z = {row['Z-stat']:.1f}. Look at amounts starting with {int(row['Digit'])}: often amounts just under an approval limit."})

    gtab = by_group(df, amount, group, test) if group else pd.DataFrame()
    if not gtab.empty:
        worst = gtab.iloc[0]
        items.append({"name": f"Most unusual {group}: {worst[group]}", "status": RAG.get(TONE.get(worst["Verdict"], ""), "amber"),
                      "value": worst["Verdict"], "explain": f"MAD {worst['MAD']:.4f} on {int(worst['Records'])} records; digit {int(worst['Most unusual digit'])} "
                                                            f"is {worst['Its actual %']:.0%} of them (expected {worst['Its expected %']:.0%})."})
    dup = duplicates(df[amount])
    if not dup.empty and dup["Times used"].iloc[0] >= 3:
        items.append({"name": "Repeated exact amounts", "status": "amber", "value": f"{len(dup)} amounts repeat",
                      "explain": f"The most common amount is used {int(dup['Times used'].iloc[0])} times. Check for split or duplicate payments."})
    r.blocks.append({"type": "rag", "title": "What the test found", "items": items})

    r.charts.append(("Actual vs expected", benford_chart(t, test, "Leading digits: actual vs Benford's Law (red = too many)")))
    r.tables.append(Table("Digit analysis", t, fmt={"Digit": "int", "Count": "int", "Expected count": "num0", "Actual %": "pct", "Expected %": "pct",
                                                    "Difference": "pct", "Z-stat": "num", "Flag": "text"},
                          note="Z above 1.96 = significant at 95%. Red bars in the chart are digits that appear too often."))
    if not flagged.empty:
        bad = set(flagged["Digit"].astype(int))
        sel = df.loc[a["digits"][a["digits"].isin(bad)].index]
        sel = sel.reindex(sel[amount].abs().sort_values(ascending=False).index)
        r.tables.append(Table("Records to review", sel.head(1000), fmt={amount: "num"},
                              note=f"{len(sel):,} records start with a suspicious digit ({', '.join(map(str, sorted(bad)))}); largest first"
                                   + (", first 1,000 shown." if len(sel) > 1000 else ".")))
    if not gtab.empty:
        r.tables.append(Table(f"By {group}", gtab, fmt={"Records": "int", "Total amount": "num", "MAD": "num", "Most unusual digit": "int",
                                                        "Its actual %": "pct", "Its expected %": "pct", "Verdict": "text"},
                              note="Groups with at least 30 records, worst first."))
        top = gtab.head(12)
        fig = go.Figure(go.Bar(x=top["MAD"], y=top[group].astype(str), orientation="h",
                               marker_color=[charts.RED if v == "Nonconformity" else (charts.ORANGE if v == "Marginally acceptable" else charts.GREEN)
                                             for v in top["Verdict"]]))
        charts.base(fig, f"Which {group} looks least natural (MAD, higher = worse)", 360, "", "MAD", legend=False)
        fig.update_yaxes(autorange="reversed")
        r.charts.append((f"MAD by {group}", fig))
    if not dup.empty:
        r.tables.append(Table("Most repeated amounts", dup, fmt={"Amount": "num", "Times used": "int", "Total": "num"}))
    r.notes += [
        "Benford's Law: in many natural sets of amounts the first digit is 1 about 30% of the time and 9 under 5%, because P(d) = log10(1 + 1/d).",
        "It suits payments, invoices, expenses and sales that span several orders of magnitude. It does not suit amounts with fixed prices, "
        "caps or a narrow range (salaries, petrol bills of ~₹2,000, assigned numbers such as invoice IDs).",
        "A failed test is a reason to look closer, not proof of fraud. Use the flagged records as your audit sample.",
        f"Used column '{amount}'" + (f", grouped by '{group}'" if group else "") + (f", ignoring amounts below {minimum:,.0f}." if minimum else "."),
    ]
    return r


register(Tool(
    id="benford", name="Fraud detector", group="Forensic audit", icon="🔍", order=70,
    desc="Upload a ledger, invoice list or expense file. Bonrein tests the leading digits of every amount against Benford's Law, "
         "gives an auditor's verdict, and lists the vendors and records to review first.",
    fields=[
        Field("file", "Ledger / invoice file (Excel or CSV)", "file", None,
              help="Any file with a column of amounts. Without a file, a sample payments ledger with one planted fraud is used."),
        Field("sheet", "Sheet", "select", "", options=[""], help="Which sheet to read (first by default)."),
        Field("test", "Test", "select", "First digit", options=TESTS,
              help="First digit: the standard test. First two digits: sharper, finds amounts just under a limit (e.g. 49,xxx), needs 1,000+ records."),
        Field("amount_col", "Amount column", "text", "", group="Columns", help="Blank = found automatically (a numeric column named like Amount)."),
        Field("group_col", "Group by (vendor, user...)", "text", "", group="Columns",
              help="Optional. Tests each vendor, employee or account separately and ranks them. Blank = found automatically when possible."),
        Field("min_amount", "Ignore amounts below", "number", 10, group="Columns",
              help="Tiny amounts (bank charges, rounding) distort the test. Auditors usually drop amounts under 10."),
        Field("currency", "Currency", "select", "INR", options=["INR", "USD"], group="Columns"),
    ],
    run=run_benford,
))
