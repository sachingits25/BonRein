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
