"""Instagram Graph API client.

Official Instagram Graph API only - no Selenium, no instagrapi, no unofficial
endpoints. Every call logs its response and retries with exponential backoff
when Facebook answers with a rate-limit or a transient server error.

Public functions:
    reply_to_comment(comment_id, message, access_token=None)
    send_dm(instagram_user_id, message, access_token=None, instagram_account_id=None)
    get_post_details(post_id, access_token=None)

Each returns a dict:
    {"ok": bool, "status": int|None, "data": dict|None, "error": str|None}
"""

import logging
import os
import random
import time

import httpx

log = logging.getLogger("instagram")

DEFAULT_API_VERSION = "v21.0"
POST_FIELDS = "id,caption,media_type,media_url,thumbnail_url,permalink,timestamp"

# Graph error codes that mean "slow down" rather than "you did it wrong".
RATE_LIMIT_ERROR_CODES = {4, 17, 32, 341, 613, 80004}
RATE_LIMIT_MARKERS = (
    "rate limit",
    "too many",
    "request limit reached",
    "temporarily blocked",
)
TRANSIENT_STATUS_CODES = {500, 502, 503, 504}

MAX_ATTEMPTS = 3
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_CAP_SECONDS = 8.0
REQUEST_TIMEOUT = 20.0


def graph_base_url() -> str:
    """Base URL for Graph calls.

    INSTAGRAM_GRAPH_API_BASE overrides the whole base URL. It exists so the
    offline test harness can point the client at a local mock; in production
    leave it unset and only INSTAGRAM_GRAPH_API_VERSION applies.
    """
    override = (os.getenv("INSTAGRAM_GRAPH_API_BASE") or "").strip()
    if override:
        return override.rstrip("/")
    version = (os.getenv("INSTAGRAM_GRAPH_API_VERSION") or DEFAULT_API_VERSION).strip()
    return f"https://graph.facebook.com/{version}"


# --------------------------------------------------------------------------- #
# credentials
# --------------------------------------------------------------------------- #
def _token_from_db() -> str | None:
    try:
        from database import SessionLocal
        from models import Config

        with SessionLocal() as db:
            row = db.get(Config, 1)
            if row and row.access_token:
                return row.access_token
    except Exception as exc:  # pragma: no cover - defensive, DB may not exist yet
        log.warning("Could not read the access token from the database: %s", exc)
    return None


def _account_id_from_db() -> str | None:
    try:
        from database import SessionLocal
        from models import Config

        with SessionLocal() as db:
            row = db.get(Config, 1)
            if row and row.instagram_business_account_id:
                return row.instagram_business_account_id
    except Exception as exc:  # pragma: no cover
        log.warning("Could not read the Instagram account id from the database: %s", exc)
    return None


def resolve_access_token(explicit: str | None = None) -> str | None:
    """Explicit argument first, then the Settings page value, then the env var."""
    return explicit or _token_from_db() or (os.getenv("INSTAGRAM_ACCESS_TOKEN") or "").strip() or None


def resolve_instagram_account_id(explicit: str | None = None) -> str | None:
    return explicit or _account_id_from_db() or (os.getenv("INSTAGRAM_BUSINESS_ACCOUNT_ID") or "").strip() or None


# --------------------------------------------------------------------------- #
# low level request with retry
# --------------------------------------------------------------------------- #
def _redact(url: str) -> str:
    """Never let an access token reach a log line."""
    if "access_token=" not in url:
        return url
    head, _, tail = url.partition("access_token=")
    token, sep, rest = tail.partition("&")
    masked = f"{token[:6]}...{token[-4:]}" if len(token) > 12 else "***"
    return f"{head}access_token={masked}{sep}{rest}"


def _json_or_none(response: httpx.Response):
    try:
        return response.json()
    except ValueError:
        return None


def _error_code(payload) -> int | None:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("code"), int):
            return error["code"]
    return None


def _error_message(payload, response: httpx.Response) -> str:
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message") or "unknown Graph API error"
            code = error.get("code")
            return f"{message} (code {code})" if code is not None else str(message)
    body = (response.text or "").strip()
    return body[:300] if body else f"HTTP {response.status_code}"


def _is_rate_limited(status_code: int, payload) -> bool:
    if status_code == 429:
        return True
    if _error_code(payload) in RATE_LIMIT_ERROR_CODES:
        return True
    text = (str(payload) or "").lower()
    return any(marker in text for marker in RATE_LIMIT_MARKERS)


def _sleep_backoff(attempt: int, retry_after: str | None = None) -> None:
    delay = None
    if retry_after:
        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            delay = None
    if delay is None:
        delay = min(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)), BACKOFF_CAP_SECONDS)
        delay += random.uniform(0, 0.25)
    delay = max(0.0, min(delay, BACKOFF_CAP_SECONDS))
    log.warning("Retrying Graph API call in %.2fs (attempt %d of %d)", delay, attempt, MAX_ATTEMPTS)
    time.sleep(delay)


def _request(method: str, path: str, *, params=None, data=None, json_body=None) -> dict:
    url = f"{graph_base_url()}/{path.lstrip('/')}"
    attempt = 0
    while True:
        attempt += 1
        try:
            with httpx.Client(timeout=REQUEST_TIMEOUT) as client:
                response = client.request(method, url, params=params, data=data, json=json_body)
        except httpx.HTTPError as exc:
            log.error("Graph API %s %s failed: %s", method, _redact(url), exc)
            if attempt < MAX_ATTEMPTS:
                _sleep_backoff(attempt)
                continue
            return {"ok": False, "status": None, "data": None, "error": f"network error: {exc}"}

        payload = _json_or_none(response)
        log.info(
            "Graph API %s %s -> %s %s",
            method,
            _redact(url),
            response.status_code,
            (response.text or "")[:600],
        )

        rate_limited = _is_rate_limited(response.status_code, payload)
        transient = response.status_code in TRANSIENT_STATUS_CODES
        if response.status_code < 400 and not rate_limited:
            return {"ok": True, "status": response.status_code, "data": payload, "error": None}
        if (rate_limited or transient) and attempt < MAX_ATTEMPTS:
            _sleep_backoff(attempt, response.headers.get("Retry-After"))
            continue
        error = _error_message(payload, response)
        if rate_limited:
            error = f"rate limited by Instagram: {error}"
        log.error("Graph API %s %s gave up: %s", method, _redact(url), error)
        return {"ok": False, "status": response.status_code, "data": payload, "error": error}


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #
def reply_to_comment(comment_id: str, message: str, access_token: str | None = None) -> dict:
    """Post a public reply under a comment: POST /{comment-id}/replies."""
    token = resolve_access_token(access_token)
    if not token:
        return {
            "ok": False,
            "status": None,
            "data": None,
            "error": "no Instagram access token configured (Settings page or INSTAGRAM_ACCESS_TOKEN)",
        }
    if not comment_id:
        return {"ok": False, "status": None, "data": None, "error": "comment_id is required"}
    log.info("Replying publicly to comment %s", comment_id)
    return _request(
        "POST",
        f"{comment_id}/replies",
        data={"message": message, "access_token": token},
    )


def send_dm(
    instagram_user_id: str,
    message: str,
    access_token: str | None = None,
    instagram_account_id: str | None = None,
) -> dict:
    """Send a private message: POST /{ig-user-id}/messages."""
    token = resolve_access_token(access_token)
    if not token:
        return {
            "ok": False,
            "status": None,
            "data": None,
            "error": "no Instagram access token configured (Settings page or INSTAGRAM_ACCESS_TOKEN)",
        }
    account_id = resolve_instagram_account_id(instagram_account_id)
    if not account_id:
        return {
            "ok": False,
            "status": None,
            "data": None,
            "error": "no Instagram business account id configured (Settings page or INSTAGRAM_BUSINESS_ACCOUNT_ID)",
        }
    if not instagram_user_id:
        return {"ok": False, "status": None, "data": None, "error": "instagram_user_id is required"}

    body = {
        "recipient": {"id": instagram_user_id},
        "message": {"text": message},
    }
    log.info("Sending DM to %s from account %s", instagram_user_id, account_id)
    return _request("POST", f"{account_id}/messages", params={"access_token": token}, json_body=body)


def get_post_details(post_id: str, access_token: str | None = None) -> dict:
    """Fetch thumbnail, caption and permalink for a post: GET /{post-id}?fields=..."""
    token = resolve_access_token(access_token)
    if not token:
        return {
            "ok": False,
            "status": None,
            "post": None,
            "error": "no Instagram access token configured (Settings page or INSTAGRAM_ACCESS_TOKEN)",
        }
    result = _request(
        "GET",
        str(post_id),
        params={"fields": POST_FIELDS, "access_token": token},
    )
    if not result["ok"]:
        return {"ok": False, "status": result["status"], "post": None, "error": result["error"]}

    raw = result["data"] if isinstance(result["data"], dict) else {}
    thumbnail = raw.get("thumbnail_url") or raw.get("media_url")
    post = {
        "id": raw.get("id") or str(post_id),
        "caption": raw.get("caption") or "",
        "media_type": raw.get("media_type") or "MEDIA",
        "media_url": raw.get("media_url"),
        "thumbnail_url": thumbnail,
        "permalink": raw.get("permalink"),
        "timestamp": raw.get("timestamp"),
    }
    return {"ok": True, "status": result["status"], "post": post, "error": None}
