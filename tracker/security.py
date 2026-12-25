"""Site-wide guards: Host allow-list (blocks DNS-rebinding attacks on a localhost server) and security headers."""
from __future__ import annotations

import os
import re

from starlette.responses import PlainTextResponse

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1", "testserver"} | {
    h.strip().lower() for h in os.environ.get("BONREIN_HOSTS", "").split(",") if h.strip()}

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
       "font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; "
       "frame-ancestors 'none'; form-action 'self'")

HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}


# Over Wi-Fi (run_secure.bat --lan) other devices get the personal tracker only: it sits behind its own encrypted
# vault and sign-in. The IB suite and World View have no sign-in, so they stay on this computer.
# Files are matched exactly, never by prefix: StaticFiles (and Windows) resolve '..', so '/static/me.css/../ib.html'
# would otherwise pass a prefix check and serve another page.
LAN_FILES = {"/me", "/static/me.css", "/static/me.js", "/static/favicon.svg", "/static/theme.css", "/static/icons.svg"}
LAN_FONT = re.compile(r"/vendor/fonts/[A-Za-z0-9_-]+\.(otf|woff2?|ttf)")
LAN_API = re.compile(r"/api/me/[A-Za-z0-9_/-]*")
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def is_local(request) -> bool:
    """The request comes from this computer itself (uvicorn trusts forwarded headers only from loopback)."""
    return (request.client.host if request.client else "") in LOOPBACK


def lan_may_serve(request) -> bool:
    if os.environ.get("BONREIN_LAN") != "1":
        return True                                   # not shared: the server listens on this computer only
    if is_local(request):
        return True
    if request.url.scheme != "https":
        return False                                  # never plain HTTP to another device
    raw = request.scope.get("raw_path", b"").decode("latin-1").split("?", 1)[0]
    p = request.url.path
    if raw != p or any(c in p for c in ("%", ":", "\\")) or "/." in p or "//" in p or p.endswith("."):
        return False                                  # no encoded, dotted or back-slashed paths from other devices
    return p in LAN_FILES or bool(LAN_FONT.fullmatch(p)) or bool(LAN_API.fullmatch(p))


def install(app):
    from fastapi.exceptions import RequestValidationError
    from starlette.responses import JSONResponse

    @app.exception_handler(RequestValidationError)
    async def _invalid(request, exc):
        # Say where and what, never echo the submitted value: it may be an amount, or Infinity, which can't be JSON.
        return JSONResponse({"detail": [{"loc": list(e.get("loc", [])), "msg": e.get("msg", "Invalid value")}
                                        for e in exc.errors()]}, status_code=422)

    @app.middleware("http")
    async def guards(request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower() if not (request.headers.get("host") or "").startswith("[") \
            else (request.headers.get("host") or "").split("]")[0] + "]"
        if host not in ALLOWED_HOSTS:
            return PlainTextResponse("Unknown host", status_code=421)
        if not lan_may_serve(request):
            return PlainTextResponse("Over Wi-Fi only My money (/me) is available. Use this computer for the rest.",
                                     status_code=403)
        resp = await call_next(request)
        for k, v in HEADERS.items():
            resp.headers.setdefault(k, v)
        if request.url.scheme == "https" and host not in ("localhost", "127.0.0.1", "[::1]", "::1"):
            # not for localhost: HSTS is per host name, not port, and would force run.bat's http://localhost:8000 to https
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path.startswith("/api/me"):
            resp.headers["Cache-Control"] = "no-store"
        return resp
