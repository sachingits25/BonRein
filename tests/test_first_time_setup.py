"""First-time setup: a fresh `pip install -r requirements.txt` must provide every package the app imports.
pdfplumber (bank PDFs) and casparser (mutual-fund CAS) were missing, so on a new computer a PDF statement failed
with 'Something in this file couldn't be understood'."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# import name -> pip name, where they differ; None = standard library, this project, or optional by design
PIP_NAME = {"sklearn": "scikit-learn", "pptx": "python-pptx", "sqlcipher3": "sqlcipher3-wheels", "yaml": "pyyaml",
            "websocket": None,        # broker WebSocket slot: optional until you add a broker key (NEEDS_ME.md #1)
            "joblib": None, "pydantic": None, "starlette": None}   # installed with scikit-learn / fastapi
LOCAL = {"bonrein", "tracker", "quant", "ai", "backtest", "data", "download", "forecast", "forecast_view", "geo",
         "local_ai", "markets", "ml", "strategies", "app", "build_meta"}


def _imports() -> set[str]:
    files = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    names = set()
    for f in files:
        if f.startswith(("tests/", "notebooks/", "_backup/")):
            continue
        for m in re.finditer(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", (ROOT / f).read_text(encoding="utf-8"), re.M):
            names.add(m.group(1))
    return names


def test_every_imported_package_is_in_requirements():
    pinned = {re.split(r"[=<>~!]", l)[0].strip().lower() for l in (ROOT / "requirements.txt").read_text().splitlines()
              if l.strip() and not l.startswith("#")}
    missing = []
    for name in sorted(_imports()):
        if name in sys.stdlib_module_names or name in LOCAL or name == "__future__":
            continue
        pip = PIP_NAME.get(name, name)
        if pip is None:
            continue
        if pip.lower().replace("_", "-") not in {p.replace("_", "-") for p in pinned}:
            missing.append(f"{name} (pip: {pip})")
    assert not missing, f"imported but not in requirements.txt: {missing}"


def test_requirements_are_pinned():
    lines = [l for l in (ROOT / "requirements.txt").read_text().splitlines() if l.strip() and not l.startswith("#")]
    assert all("==" in l for l in lines), [l for l in lines if "==" not in l]
