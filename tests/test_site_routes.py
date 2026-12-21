"""One website: Bonrein is the home page and the globe is the World View section."""
import os
os.environ.setdefault("BONREIN_OFFLINE", "1")
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fastapi.testclient import TestClient  # noqa: E402
from app import app  # noqa: E402

c = TestClient(app)


def test_home_is_bonrein():
    for path in ("/", "/ib"):
        r = c.get(path)
        assert r.status_code == 200 and "<title>Bonrein IB Suite</title>" in r.text
        assert 'href="/world"' in r.text and "World View" in r.text


def test_world_view_is_globe():
    for path in ("/world", "/globe"):
        r = c.get(path)
        assert r.status_code == 200 and "World View · Bonrein" in r.text
        assert 'id="globe"' in r.text and 'href="/"' in r.text


def test_home_and_bookmark_assets():
    r = c.get("/static/ib-home.js")
    assert r.status_code == 200 and "function showPage" in r.text and "function openBookmark" in r.text
    assert r.headers.get("cache-control") == "no-cache"  # style/script updates show without a hard refresh
    assert 'src="/static/ib-home.js"' in c.get("/").text
    assert 'id="world-bm"' in c.get("/world").text and 'id="bonrein-back"' in c.get("/world").text


def test_bookmarks_persist_in_store():
    from bonrein.ib import store
    b = store.save("bookmark", {"section": "ib", "name": "Test DCF", "tool": "dcf", "inputs": {"ticker": "DEMO"}, "result": {"metrics": []}})
    try:
        r = c.get("/api/ib/store/bookmark")
        got = [x for x in r.json() if x["id"] == b["id"]]
        assert got and got[0]["name"] == "Test DCF" and got[0]["inputs"]["ticker"] == "DEMO"
        c.post("/api/ib/store/bookmark", json={**got[0], "name": "Renamed"})
        assert store.get("bookmark", b["id"])["name"] == "Renamed"
    finally:
        c.delete(f"/api/ib/store/bookmark/{b['id']}")
    assert store.get("bookmark", b["id"]) is None


def test_personal_tracker_is_reachable_from_every_section():
    """First-time-setup round: run.bat opens /, which had no way to reach /me."""
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "web"
    for f in ("ib.html", "index.html", "ib-home.js"):
        assert 'href="/me"' in (web / f).read_text(encoding="utf-8"), f
