"""Site-wide guards: Host allow-list (blocks DNS-rebinding attacks on a localhost server) and security headers."""
from __future__ import annotations

import os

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
        resp = await call_next(request)
        for k, v in HEADERS.items():
            resp.headers.setdefault(k, v)
        if request.url.scheme == "https":
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path.startswith("/api/me"):
            resp.headers["Cache-Control"] = "no-store"
        return resp
