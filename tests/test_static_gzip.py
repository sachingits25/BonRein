"""Slow-phone round: the site's own files are gzipped (plotly 4.7 MB -> 1.4 MB); API JSON never is (no compression
side channel on vault data). Plotly is loaded on first chart, not by the page."""
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient


def _app():
    import importlib.util
    import sys
    src = Path(__file__).resolve().parents[1] / "src" / "app.py"
    text = src.read_text(encoding="utf-8")
    start = text.index("class StaticGzip:")
    end = text.index("app.add_middleware(StaticGzip)")
    ns: dict = {}
    exec(text[start:end], ns)                      # the real class, without starting the whole market app
    big = "x" * 50_000
    paths = ["/api/me/home", "/api/company/AAPL", "/api/globe/US", "/api/ib/run/dcf", "/api/ask", "/api/me/export"]
    inner = Starlette(routes=[Route("/vendor/big.js", lambda r: PlainTextResponse(big))]
                      + [Route(p, lambda r: JSONResponse({"pad": big}), methods=["GET", "POST"]) for p in paths])
    return ns["StaticGzip"](inner)


def test_static_is_gzipped_api_is_not():
    c = TestClient(_app())
    r = c.get("/vendor/big.js", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"
    r = c.get("/api/me/home", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in r.headers


def test_plotly_not_loaded_by_the_page():
    web = Path(__file__).resolve().parents[1] / "web"
    assert "plotly.min.js" not in (web / "ib.html").read_text(encoding="utf-8")
    assert "function ensurePlotly" in (web / "ib.js").read_text(encoding="utf-8")


def test_public_market_data_is_gzipped_personal_and_ib_never():
    """Speed round: a company page was 748 KB (3.8 s on a slow phone link), 221 KB gzipped. Only public market data
    is compressed; the vault (/api/me), the IB suite (uploads) and the AI chat stay uncompressed."""
    c = TestClient(_app())
    for path in ("/api/company/AAPL", "/api/globe/US"):
        assert c.get(path, headers={"Accept-Encoding": "gzip"}).headers.get("content-encoding") == "gzip", path
    for path in ("/api/me/home", "/api/me/export", "/api/ib/run/dcf", "/api/ask"):
        assert "content-encoding" not in c.get(path, headers={"Accept-Encoding": "gzip"}).headers, path
        assert "content-encoding" not in c.post(path, headers={"Accept-Encoding": "gzip"}).headers, path
