"""/api/me: the personal tracker API. Everything here needs an unlocked session, except status and sign-in.

Protection layers:
  * session cookie `bv`: HttpOnly (scripts can't read it), SameSite=Strict, Path=/api/me, Secure under HTTPS;
  * every state-changing request must carry the header `X-Bonrein: 1`. Browsers won't let another site add a custom header
    without a CORS pre-flight, and this server allows no CORS, so cross-site request forgery fails;
  * guards() in security.py rejects unknown Host headers (DNS rebinding) and adds strict security headers to every page.
"""
from __future__ import annotations

import os
import threading
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import security
from .auth import Auth
from .vault import DEFAULT_PATH, Vault, paise

router = APIRouter(prefix="/api/me", tags=["me"])
COOKIE = "bv"
_state: dict = {}
_lock = threading.Lock()


def services() -> tuple[Vault, Auth]:
    with _lock:
        if "vault" not in _state:
            v = Vault(Path(os.environ.get("BONREIN_VAULT", DEFAULT_PATH)))
            _state["vault"], _state["auth"] = v, Auth(v)
        return _state["vault"], _state["auth"]


def reset_services():
    """For tests and for 'delete everything'."""
    with _lock:
        v = _state.pop("vault", None)
        _state.pop("auth", None)
        if v:
            try:
                v.close()
            except Exception:
                pass


def _rp(request: Request) -> tuple[str, str]:
    host = request.url.hostname or "localhost"
    origin = f"{request.url.scheme}://{request.url.netloc}"
    return host, origin


def csrf(request: Request):
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-bonrein") != "1":
        raise HTTPException(403, "Missing X-Bonrein header")


def _token(request: Request) -> str | None:
    return request.cookies.get(COOKIE)


def unlocked(request: Request) -> Vault:
    csrf(request)
    v, a = services()
    if not a.check(_token(request)):
        raise HTTPException(401, "Locked")
    return v


def _set_cookie(resp: Response, request: Request, token: str):
    resp.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/api/me", secure=request.url.scheme == "https")


def _may_add_method(request: Request):
    """Adding a sign-in method: allowed on first run, or from an unlocked session."""
    csrf(request)
    _, a = services()
    if a.is_set_up() and not a.check(_token(request)):
        raise HTTPException(401, "Unlock first to add another sign-in method")
    if not a.is_set_up() and os.environ.get("BONREIN_LAN") == "1" and not security.is_local(request):
        # first-run setup decides who owns the vault: only from this computer, never from a phone on the Wi-Fi
        raise HTTPException(403, "Set up My money on the computer first, then sign in from your phone")
    return a


# ---------------------------------------------------------------- sign-in
@router.get("/status")
def status(request: Request):
    _, a = services()
    return {"set_up": a.is_set_up(), "unlocked": a.check(_token(request), touch=False), "methods": a.methods(), "idle_lock_seconds": a.idle_limit()}


class Code(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    code: str = Field(min_length=6, max_length=8)
    current: str | None = Field(default=None, min_length=6, max_length=8)   # code from the authenticator being replaced


@router.post("/setup/totp/begin")
def totp_begin(a: Auth = Depends(_may_add_method)):
    return a.totp_begin()


@router.post("/setup/totp/confirm")
def totp_confirm(body: Code, request: Request, response: Response, a: Auth = Depends(_may_add_method)):
    if a.methods()["totp"] and not a.verify_current_totp(body.current):
        # an unlocked browser alone must not be able to swap the owner's authenticator and lock them out
        raise HTTPException(403, "To replace your authenticator app, also enter a code from the current one.")
    was_set_up = a.is_set_up()
    if not a.totp_confirm(body.code):
        raise HTTPException(400, "That code didn't match. Check the time on your phone and try the newest code.")
    a.vault.set_setting("totp_last_step", 0)
    tok = a.login_totp(body.code, request.headers.get("user-agent", ""))
    if tok:
        _set_cookie(response, request, tok)
        if was_set_up:
            a.sign_out_others(tok)
    return {"ok": True}


@router.post("/setup/passkey/options")
def passkey_reg_options(request: Request, a: Auth = Depends(_may_add_method)):
    return Response(a.passkey_register_options(_rp(request)[0]), media_type="application/json")


@router.post("/setup/passkey/verify")
async def passkey_reg_verify(request: Request, response: Response, a: Auth = Depends(_may_add_method)):
    rp, origin = _rp(request)
    first = not a.is_set_up()
    if not a.passkey_register_verify(await request.json(), rp, origin, request.headers.get("user-agent", "")):
        raise HTTPException(400, "The passkey couldn't be checked. Try again.")
    if first:  # first sign-in method: sign straight in
        tok = a._new_session(request.headers.get("user-agent", ""), "passkey")
        _set_cookie(response, request, tok)
    return {"ok": True}


@router.post("/login/passkey/options")
def passkey_login_options(request: Request):
    csrf(request)
    _, a = services()
    return Response(a.passkey_login_options(_rp(request)[0]), media_type="application/json")


@router.post("/login/passkey")
async def passkey_login(request: Request, response: Response):
    csrf(request)
    _, a = services()
    rp, origin = _rp(request)
    tok = a.login_passkey(await request.json(), rp, origin, request.headers.get("user-agent", ""))
    if not tok:
        raise HTTPException(401, "Passkey not accepted")
    _set_cookie(response, request, tok)
    return {"ok": True}


@router.post("/login/totp")
def totp_login(body: Code, request: Request, response: Response):
    csrf(request)
    _, a = services()
    wait = a._locked_out()
    if wait:
        raise HTTPException(429, f"Too many wrong codes. Try again in {wait // 60 + 1} min.")
    tok = a.login_totp(body.code, request.headers.get("user-agent", ""))
    if not tok:
        raise HTTPException(401, "Wrong or already-used code")
    _set_cookie(response, request, tok)
    return {"ok": True}


@router.post("/lock")
def lock(request: Request, response: Response):
    csrf(request)
    _, a = services()
    a.lock(_token(request))
    response.delete_cookie(COOKIE, path="/api/me")
    return {"ok": True}


@router.get("/devices")
def devices(request: Request, v: Vault = Depends(unlocked)):
    return services()[1].devices(_token(request))


@router.delete("/devices/{short_id}")
def sign_out_device(short_id: str, v: Vault = Depends(unlocked)):
    services()[1].sign_out_device(short_id)
    return {"ok": True}


# ---------------------------------------------------------------- data
class AccountIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    kind: str = Field(pattern="^(bank|cash|card|loan|demat|mf|fd|ppf|epf|nps|gold|insurance|other)$")
    name: str = Field(min_length=1, max_length=60)
    institution: str | None = Field(default=None, max_length=60)
    mask: str | None = Field(default=None, max_length=12)
    opening: str = "0"


@router.get("/accounts")
def accounts(v: Vault = Depends(unlocked)):
    rows = v.q("select id, kind, name, institution, mask, currency from accounts where archived=0 order by id")
    for r in rows:
        r["balance_paise"] = v.balance_paise(r["id"])
    v.log("read", "accounts")
    return rows


@router.post("/accounts")
def add_account(body: AccountIn, v: Vault = Depends(unlocked)):
    try:
        return {"id": v.add_account(body.kind, body.name, body.institution, body.mask, paise(body.opening))}
    except (ValueError, ArithmeticError) as e:
        raise HTTPException(400, str(e) if isinstance(e, ValueError) and "digits" in str(e) else "Invalid amount")


class TxnIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    account_id: int
    date: date
    amount: str = Field(max_length=20)          # rupees as text, e.g. "-250.50"; never a float
    description: str = Field(default="", max_length=200)
    category: str | None = Field(default=None, max_length=40)


@router.post("/transactions")
def add_txn(body: TxnIn, v: Vault = Depends(unlocked)):
    try:
        amt = paise(body.amount)
    except Exception:
        raise HTTPException(400, "Invalid amount")
    if not v.q("select id from accounts where id=?", (body.account_id,)):
        raise HTTPException(404, "No such account")
    cat = body.category
    if not cat:   # same guesser as imports, so the row, the planner and the charts agree (was saved blank)
        from .importers.categories import FALLBACK, category_guesser
        cat = category_guesser()(body.description or "") or FALLBACK
    v.add_transactions(body.account_id, [{"date": body.date.isoformat(), "amount_paise": amt, "description": body.description,
                                          "category": cat}])
    return {"ok": True, "balance_paise": v.balance_paise(body.account_id)}


@router.get("/transactions")
def list_txns(account_id: int | None = None, limit: int = 200, v: Vault = Depends(unlocked)):
    limit = max(1, min(limit, 2000))
    sql = "select id, account_id, date, amount_paise, description, category, source from transactions"
    args: tuple = ()
    if account_id is not None:
        sql += " where account_id=?"
        args = (account_id,)
    v.log("read", "transactions")
    return v.q(sql + " order by date desc, id desc limit ?", args + (limit,))


MAX_UPLOAD = 20 * 1024 * 1024


@router.post("/import/{account_id}")
async def import_file(account_id: int, file: UploadFile = File(...), password: str | None = Form(default=None, max_length=128),
                      v: Vault = Depends(unlocked)):
    # The file's password arrives in the form body, never the URL, so it can't end up in an access log or history.
    import hashlib

    from . import importers
    if not v.q("select id from accounts where id=?", (account_id,)):
        raise HTTPException(404, "No such account")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File is larger than 20 MB")
    try:
        res = importers.parse(data, file.filename or "upload", password=password)
    except importers.ImportFailed as e:
        raise HTTPException(400, str(e))
    added, skipped = v.add_transactions(account_id, res.transactions, source=res.source)
    if res.holdings:
        _save_holdings(v, account_id, res.holdings)
    with v.tx() as c:
        c.execute("insert into imports(at, filename_hash, source, added, skipped) values(datetime('now'),?,?,?,?)",
                  (hashlib.sha256((file.filename or "").encode()).hexdigest()[:16], res.source, added, skipped))
    return {"source": res.source, "added": added, "skipped_duplicates": skipped, "warnings": res.warnings,
            "holdings": len(res.holdings), "balance_paise": v.balance_paise(account_id)}


def _save_holdings(v: Vault, account_id: int, holdings):
    """CAS funds: one row per scheme (AMFI code, else ISIN), units replaced by the newer statement, NAV kept as a fallback price."""
    from . import ledger
    ledger.migrate(v)
    with v.tx() as c:
        for h in holdings:
            sym = h.amfi_code or h.isin
            if not sym or h.units is None:
                continue
            nav = str(h.nav_paise / 100) if h.nav_paise else None
            c.execute("insert into holdings(account_id, kind, symbol, name, isin, units, as_of, last_price, last_price_at)"
                      " values(?,?,?,?,?,?,?,?,?) on conflict(account_id, kind, symbol) do update set units=excluded.units,"
                      " name=excluded.name, last_price=coalesce(excluded.last_price, holdings.last_price),"
                      " last_price_at=coalesce(excluded.last_price_at, holdings.last_price_at), as_of=excluded.as_of",
                      (account_id, "mf", sym, h.scheme, h.isin, str(h.units), (h.as_of or date.today()).isoformat(), nav,
                       h.as_of.isoformat() if h.as_of else None))
    v.log("import", f"{len(holdings)} holdings")


# ---------------------------------------------------------------- privacy
@router.get("/export")
def export_everything(v: Vault = Depends(unlocked)):
    import json
    data = v.export_all()
    for t in ("auth_sessions", "auth_passkeys", "auth_fails"):
        data.pop(t, None)                     # sign-in secrets are not personal data to carry elsewhere
    data["settings"] = [s for s in data.get("settings", []) if s["k"] not in ("totp_secret", "totp_last_step", "webauthn_user_id")]
    body = json.dumps(data, indent=1, default=str)
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="bonrein-export-{date.today()}.json"', "Cache-Control": "no-store"})


class Confirm(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    confirm: str


@router.post("/delete-everything")
def delete_everything(body: Confirm, response: Response, v: Vault = Depends(unlocked)):
    if body.confirm != "DELETE":
        raise HTTPException(400, 'Type DELETE to confirm')
    v.delete_everything()
    reset_services()
    response.delete_cookie(COOKIE, path="/api/me")
    return {"ok": True, "message": "Everything was deleted from this computer, including the vault key."}


class Pref(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    hide_amounts: bool | None = None
    idle_lock_seconds: int | None = Field(default=None, ge=60, le=3600)
    ai_consent: bool | None = None


@router.get("/prefs")
def prefs(v: Vault = Depends(unlocked)):
    return {"hide_amounts": v.setting("hide_amounts", False), "idle_lock_seconds": services()[1].idle_limit(),
            "ai_consent": v.has_consent("ai_explanations")}


@router.post("/prefs")
def set_prefs(body: Pref, v: Vault = Depends(unlocked)):
    if body.hide_amounts is not None:
        v.set_setting("hide_amounts", body.hide_amounts)
    if body.idle_lock_seconds is not None:
        v.set_setting("idle_lock_seconds", body.idle_lock_seconds)
    if body.ai_consent is not None:
        v.consent("ai_explanations", body.ai_consent)
    return prefs(v)


@router.get("/access-log")
def access_log(v: Vault = Depends(unlocked)):
    return v.q("select at, device, action, what from access_log order by id desc limit 500")
