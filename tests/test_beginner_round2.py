"""Beginner round, second pass: what a first-time user reads off the /me screens."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"


def _fn(src: str, name: str) -> str:
    m = re.search(rf"^([ \t]*)function {name}\(.*?\n\1}}\n", src, re.S | re.M)
    assert m, name
    return m.group(0)


def _ticks(lo_rupees: float, hi_rupees: float) -> list[dict]:
    js = (WEB / "me.js").read_text(encoding="utf-8")
    prog = _fn(js, "groupIN") + _fn(js, "axisTicks") + (
        f"\nconsole.log(JSON.stringify(axisTicks({lo_rupees * 100}, {hi_rupees * 100})));")
    return json.loads(subprocess.run(["node", "-e", prog], capture_output=True, text=True, encoding="utf-8", check=True).stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
@pytest.mark.parametrize("lo,hi", [
    (1_569_600, 1_569_760),       # the demo net worth: moved Rs 160 over 3 days; every label read "Rs 15.7 L"
    (1_569_000, 1_575_000),
    (1_200_000, 1_900_000),
    (10, 900),
    (-400_000, 250_000),          # a negative net worth crossing zero
    (98_000_000, 131_000_000),    # crores
])
def test_axis_labels_differ_and_sit_inside_the_range(lo, hi):
    t = _ticks(lo, hi)
    labels = [x["label"] for x in t]
    assert 2 <= len(t) <= 6, labels
    assert len(set(labels)) == len(labels), labels
    assert all(lo * 100 - 1 <= x["v"] <= hi * 100 + 1 for x in t), labels
    steps = {t[i + 1]["v"] - t[i]["v"] for i in range(len(t) - 1)}
    assert len(steps) == 1, labels            # evenly spaced round numbers


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_small_moves_are_labelled_in_whole_rupees():
    labels = [x["label"] for x in _ticks(1_569_600, 1_569_760)]
    assert labels[0].startswith("₹15,69,"), labels
    assert " L" not in "".join(labels)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_net_worth_chart_draws_with_round_labels_on_real_days():
    """Runs the real lineChart against a stub element: a margin used before it was set had blanked Home."""
    js = (WEB / "me.js").read_text(encoding="utf-8")
    lines = js.splitlines()
    helpers = "\n".join(l for l in lines if l.startswith(("const esc =", "const dfmt =", "const mfmt =")))
    stub = r"""
const S = { hide: false }, REDUCED = true;
const el = { clientWidth: 640, clientHeight: 260, innerHTML: '', setAttribute() {},
  querySelector() { return { setAttribute() {}, addEventListener() {} }; }, getBoundingClientRect() { return { left: 0, width: 640 }; } };
const $ = (s, e) => e.querySelector(s);
const pts = [{ x: '2026-12-20', y: 156960000 }, { x: '2026-12-21', y: 156965000 }, { x: '2026-12-23', y: 156976000 }];
lineChart(el, pts, {});
const labels = [...el.innerHTML.matchAll(/<text[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]);
console.log(JSON.stringify(labels));
"""
    prog = helpers + "\n" + _fn(js, "groupIN") + _fn(js, "axisTicks") + _fn(js, "lineChart") + stub
    labels = json.loads(subprocess.run(["node", "-e", prog], capture_output=True, text=True, encoding="utf-8",
                                       check=True).stdout)
    money = [l for l in labels if l.startswith("₹")]
    dates = [l for l in labels if not l.startswith("₹")]
    assert len(money) >= 2 and len(set(money)) == len(money), labels
    assert "22 Dec 2026" not in dates, dates          # no label on a day with no point
    assert dates[0] == "20 Dec 2026" and dates[-1] == "23 Dec 2026", dates


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_quick_add_date_is_today_in_india_after_midnight():
    """toISOString() is UTC: at 1 am IST it gave yesterday, so a quick add defaulted to the wrong day and the
    date picker's max refused today."""
    import os
    line = next(l for l in (WEB / "me.js").read_text(encoding="utf-8").splitlines() if l.startswith("const localDay ="))
    prog = line + "\nconsole.log(localDay(new Date(2026, 11, 25, 1, 0)) + ' ' + new Date(2026, 11, 25, 1, 0).toISOString().slice(0, 10));"
    out = subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True,
                         env={**os.environ, "TZ": "Asia/Kolkata"}).stdout.split()
    assert out == ["2026-12-25", "2026-12-24"]            # the old way was a day behind
    assert "toISOString().slice(0, 10)" not in (WEB / "me.js").read_text(encoding="utf-8")
