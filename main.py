"""FastAPI entry point for the Instagram comment-to-DM automation tool."""

import base64
import hmac
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

import models  # noqa: F401  (imported so the tables are registered before create_all)
from database import Base, engine
from routes import api, dashboard, webhook

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)-7s %(name)s :: %(message)s",
)
# httpx logs every request URL at INFO, which would put the access token in the
# log file. Keep those libraries quiet; our own client redacts tokens itself.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

log = logging.getLogger("app")

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="Instagram Comment to DM Automation",
    description="Official Instagram Graph API only. No third-party automation libraries.",
    version="1.0.0",
)


# --------------------------------------------------------------------------- #
# shared-secret gate
# --------------------------------------------------------------------------- #
# The dashboard has no user accounts, so the whole app is put behind one HTTP
# Basic credential pair taken from the environment. /health stays open so a
# platform healthcheck keeps working. Set APP_AUTH_PASSWORD to turn the gate
# on; leave it unset and the app is open (local development only).
class BasicAuthGate:
    """Reject any request without the shared Basic credentials."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        password = (os.getenv("APP_AUTH_PASSWORD") or "").strip()
        path = scope.get("path") or ""
        # /health stays open so a platform healthcheck keeps working.
        # /webhook/* authenticates itself with the X-Hub-Signature-256 HMAC and
        # Meta cannot send Basic credentials, so those paths skip the gate.
        if not password or path == "/health" or path.startswith("/webhook/"):
            await self.app(scope, receive, send)
            return

        username = (os.getenv("APP_AUTH_USERNAME") or "admin").strip()
        header = ""
        for key, value in scope.get("headers") or []:
            if key == b"authorization":
                header = value.decode("latin-1")
                break

        allowed = False
        if header[:6].lower() == "basic ":
            try:
                decoded = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
                user, _, given = decoded.partition(":")
                allowed = hmac.compare_digest(user, username) and hmac.compare_digest(given, password)
            except Exception:  # malformed header
                allowed = False

        if allowed:
            await self.app(scope, receive, send)
            return

        body = b"Authentication required\n"
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"www-authenticate", b'Basic realm="Instagram comment to DM", charset="UTF-8"'),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


app.add_middleware(BasicAuthGate)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

app.include_router(webhook.router)
app.include_router(dashboard.router)
app.include_router(api.router)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """Turn pydantic errors into one readable sentence for the dashboard."""
    first = exc.errors()[0] if exc.errors() else {}
    location = [str(part) for part in first.get("loc", []) if part != "body"]
    message = str(first.get("msg", "Invalid input")).replace("Value error, ", "")
    detail = f"{location[-1]}: {message}" if location else message
    return JSONResponse(status_code=400, content={"detail": detail})


@app.get("/health", tags=["ops"])
def health():
    """Deployment health check."""
    return {"status": "ok"}


@app.on_event("startup")
def on_startup():
    log.info("Database ready: %s", engine.url.render_as_string(hide_password=True))
    if (os.getenv("APP_AUTH_PASSWORD") or "").strip():
        log.info("HTTP Basic gate is ON (user %r); /health and /webhook/* are exempt", os.getenv("APP_AUTH_USERNAME", "admin"))
    else:
        log.warning("APP_AUTH_PASSWORD is not set - the whole app is open to anyone with the URL")
    if not os.getenv("WEBHOOK_VERIFY_TOKEN"):
        log.warning("WEBHOOK_VERIFY_TOKEN is not set - Facebook webhook verification will fail")
    if not os.getenv("FACEBOOK_APP_SECRET"):
        log.warning("FACEBOOK_APP_SECRET is not set - every webhook POST will be rejected")
