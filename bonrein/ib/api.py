"""FastAPI routes for the Bonrein IB Suite, mounted at /api/ib by src/app.py."""
from __future__ import annotations

import importlib
import logging
import re
import sys
import traceback
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response

from . import data
from .core import REGISTRY, jsonable

log = logging.getLogger("bonrein")


def same_site_only(request: Request) -> None:
    """Every change (POST/PUT/PATCH/DELETE) must carry X-Bonrein: 1, which only this app's own pages send. A custom
    header can't be added by a plain form or by another website without a CORS preflight, which this server never
    approves. Without it, any page open in the browser could upload a sheet or edit deals here."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-bonrein") != "1":
        raise HTTPException(403, "Missing X-Bonrein header")


router = APIRouter(prefix="/api/ib", dependencies=[Depends(same_site_only)])
UPLOADS = data.ROOT / "data" / "uploads"

# every tool module registers itself on import; a broken module must not take the others down
MODULES = ["benford", "tearsheet", "statements", "upload", "comps", "precedents", "dcf", "lbo", "merger", "football", "forecasting",
           "risk", "competitors", "pipeline", "diligence", "dashboard", "pitchbook", "stretch", "fixed_income", "workspace"]
LOAD_ERRORS: dict[str, str] = {}
for _m in MODULES:
    try:
        importlib.import_module(f"bonrein.ib.{_m}")
    except ModuleNotFoundError as e:
        if e.name != f"bonrein.ib.{_m}":
            LOAD_ERRORS[_m] = repr(e)
            log.exception("loading %s", _m)
    except Exception as e:  # pragma: no cover
        LOAD_ERRORS[_m] = repr(e)
        log.exception("loading %s", _m)

MEDIA = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf",
         "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}


def _tool(tid: str):
    t = REGISTRY.get(tid)
    if not t:
        raise HTTPException(404, f"unknown tool {tid}")
    return t


def _run(tid: str, body: dict):
    t = _tool(tid)
    try:
        return t.run(t.inputs(body or {}))
    except HTTPException:
        raise
    except (ValueError, KeyError, ZeroDivisionError) as e:
        log.warning("tool %s: %s", tid, traceback.format_exc())
        raise HTTPException(400, f"Could not run {t.name}: {e}")
    except Exception as e:
        log.error("tool %s failed: %s", tid, traceback.format_exc())
        raise HTTPException(500, f"{t.name} failed: {type(e).__name__}: {e}")


@router.get("/tools")
def tools():
    ts = sorted(REGISTRY.values(), key=lambda t: (t.order, t.name))
    return {"tools": [t.to_json() for t in ts], "offline": data.is_offline(), "errors": LOAD_ERRORS}


@router.post("/run/{tid}")
def run(tid: str, body: dict | None = None):
    return jsonable(_run(tid, body or {}).to_json())


@router.post("/prefill/{tid}")
def prefill(tid: str, body: dict | None = None):
    t = _tool(tid)
    if not t.prefill:
        return {}
    try:
        return jsonable(t.prefill(t.inputs(body or {})))
    except Exception as e:
        log.warning("prefill %s: %s", tid, traceback.format_exc())
        return {"_warning": f"Could not load data automatically ({e}). Enter values manually."}


@router.post("/export/{tid}")
def export(tid: str, body: dict | None = None, fmt: str = "xlsx", table: str | None = None):
    from . import export as ex
    res = _run(tid, body or {})
    if fmt == "xlsx":
        content = ex.tables_to_excel(res, only=table) if table else res.to_excel()
    elif fmt == "pdf":
        content = res.data.get("pdf") or ex.result_to_pdf(res)
    elif fmt == "pptx":
        content = res.data.get("pptx") or ex.result_to_pptx(res)
    else:
        raise HTTPException(400, "fmt must be xlsx, pdf or pptx")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", f"Bonrein_{res.title}")[:80].strip("_")
    if table:
        name += "_" + re.sub(r"[^A-Za-z0-9]+", "_", table)[:30]
    return Response(content, media_type=MEDIA[fmt], headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"'})


@router.get("/search")
def search(q: str, limit: int = 12):
    return data.search(q, limit)


@router.get("/settings")
def get_settings():
    return {"offline": data.is_offline()}


@router.post("/settings")
def set_settings(body: dict):
    if "offline" in body:
        data.set_offline(bool(body["offline"]))
    return get_settings()


@router.post("/upload")
async def upload(file: UploadFile = File(...)):
    """Save an uploaded Excel/CSV and return an id that tools take as an input."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".xlsx", ".xlsm", ".xls", ".csv", ".txt", ".pptx"):
        raise HTTPException(400, "Upload an .xlsx, .xls or .csv file (or a .pptx template)")
    content = await file.read()
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(400, "File is larger than 50 MB")
    UPLOADS.mkdir(parents=True, exist_ok=True)
    fid = uuid.uuid4().hex[:12]
    (UPLOADS / f"{fid}{ext}").write_bytes(content)
    (UPLOADS / f"{fid}{ext}.name").write_text(Path(file.filename or "upload").name[:200], encoding="utf-8")
    from .upload import sheet_names
    sheets = [] if ext == ".pptx" else sheet_names(UPLOADS / f"{fid}{ext}")
    return {"id": fid + ext, "name": file.filename, "sheets": sheets}


def upload_path(fid: str) -> Path:
    if not fid or not re.fullmatch(r"[0-9a-f]{12}\.(xlsx|xlsm|xls|csv|txt|pptx)", fid):
        raise ValueError("No file uploaded yet. Choose a file first.")
    p = UPLOADS / fid
    if not p.exists():
        raise ValueError("The uploaded file is no longer available. Upload it again.")
    return p


# ------------------------------------------------------------------ generic store CRUD (deals, tasks, peer groups, alerts...)
@router.get("/reports/{name}")
def report_file(name: str):
    """Download a report the scheduler saved (only plain file names inside the reports folder)."""
    from fastapi.responses import FileResponse
    from .workspace import REPORTS
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.(pdf|xlsx|pptx)", name):
        raise HTTPException(400, "Bad file name")
    p = REPORTS / name
    if not p.exists():
        raise HTTPException(404, "Report not found")
    return FileResponse(p, filename=name)


@router.get("/profile")
def profile():
    from .workspace import active_profile
    return active_profile() or {}


@router.get("/store/{kind}")
def store_list(kind: str, request: Request):
    from . import store
    return store.list_items(kind, dict(request.query_params))


@router.post("/store/{kind}")
def store_save(kind: str, body: dict):
    from . import store
    try:
        return store.save(kind, body)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/store/{kind}/{item_id}")
def store_delete(kind: str, item_id: int):
    from . import store
    store.delete(kind, item_id)
    return {"ok": True}


if "pytest" not in sys.modules:  # scheduled reports run while the server is up
    try:
        from .workspace import ensure_scheduler
        ensure_scheduler()
    except Exception:  # pragma: no cover
        log.exception("could not start the report scheduler")
