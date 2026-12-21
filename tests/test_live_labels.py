"""World View must never call a price live when it isn't: the stock note is judged by the trade's own time,
and the header pill is not hard-coded to LIVE."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"


def _fn(src: str, name: str) -> str:
    m = re.search(rf"^([ \t]*)function {name}\(.*?\n\1}}\n", src, re.S | re.M)   # closing brace at the function's own indent
    assert m, name
    return m.group(0)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_quote_note_follows_trade_age():
    js = _fn((WEB / "app.js").read_text(encoding="utf-8"), "quoteNote")
    now = 1_766_300_000_000
    cases = {"fresh": 0.5, "delayed": 10, "old": 600}
    prog = js + "\nconst now=%d; const out={};\n" % now + "".join(
        f"out[{json.dumps(k)}]=quoteNote((now-{m}*60000)/1000,'US',now);\n" for k, m in cases.items()) + "out.none=quoteNote(null,'IN',now);\nconsole.log(JSON.stringify(out));"
    out = json.loads(subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True).stdout)
    assert out["fresh"].startswith("Live")
    assert out["delayed"].startswith("Delayed 10 min")
    assert out["old"].startswith("Last trade") and "Live" not in out["old"]
    assert out["none"] == "No trade time from the feed"


def test_header_pill_not_hard_coded_live():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    pill = re.search(r'<div class="live-pill".*?</div>', html, re.S).group(0)
    assert "LIVE" not in pill
    js = (WEB / "app.js").read_text(encoding="utf-8")
    body = _fn(js, "liveState")
    assert body.index("age > 60") < body.index('cls: "live"') and body.index("!open.length") < body.index('cls: "live"')


def test_forecast_card_has_one_anchor_and_no_buy_words():
    """Beginner review: the card showed three 'today' prices and two ranges (live re-anchoring vs the model's close),
    a strategy lens said 'BUY LIST', and an untested score was labelled 'QUANT' next to the tested forecast."""
    fc = (WEB / "forecast.js").read_text(encoding="utf-8")
    series = _fn(fc, "series").replace("function series", "")
    assert "st.live / f.last_price" not in series and "d.low * k" not in series      # the range is never rescaled live
    assert "from the close of" in fc
    root = WEB.parent
    app_py = (root / "src" / "app.py").read_text(encoding="utf-8")
    assert "BUY LIST" not in app_py
    app_js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "<small>QUANT</small>" not in app_js and "not been tested as a forecast" in app_js
    assert app_js.index("id=fc-card") < app_js.index("id=price-chart")                 # simple forecast first
