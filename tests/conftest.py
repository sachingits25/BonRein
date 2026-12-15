"""Tests run offline against a throwaway database, using the synthetic DEMO companies and hand-checked numbers."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["BONREIN_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ["BONREIN_OFFLINE"] = "1"
