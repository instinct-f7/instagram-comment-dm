"""FastAPI entry point for the Instagram comment-to-DM automation tool."""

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
    if not os.getenv("WEBHOOK_VERIFY_TOKEN"):
        log.warning("WEBHOOK_VERIFY_TOKEN is not set - Facebook webhook verification will fail")
    if not os.getenv("FACEBOOK_APP_SECRET"):
        log.warning("FACEBOOK_APP_SECRET is not set - every webhook POST will be rejected")
