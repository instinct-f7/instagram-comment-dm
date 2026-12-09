"""Instagram webhook endpoints.

GET  /webhook/instagram  - Facebook's subscription challenge
POST /webhook/instagram  - comment events, verified with X-Hub-Signature-256
"""

import hashlib
import hmac
import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import instagram
from database import get_db
from models import Campaign, Config, ProcessedComment

router = APIRouter(tags=["webhook"])
log = logging.getLogger("webhook")


# --------------------------------------------------------------------------- #
# security
# --------------------------------------------------------------------------- #
def verify_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Recompute the HMAC Facebook sent and compare it in constant time."""
    secret = (os.getenv("FACEBOOK_APP_SECRET") or "").strip()
    if not secret:
        log.error("FACEBOOK_APP_SECRET is not set - rejecting webhook (cannot verify signature)")
        return False
    if not signature_header or not signature_header.startswith("sha256="):
        log.warning("Webhook rejected: missing or malformed X-Hub-Signature-256 header")
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature_header.strip()):
        log.warning("Webhook rejected: signature mismatch")
        return False
    return True


@router.get("/webhook/instagram", response_class=PlainTextResponse)
def verify_webhook(request: Request):
    """Answer Facebook's verification challenge."""
    params = request.query_params
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge", "")
    expected = (os.getenv("WEBHOOK_VERIFY_TOKEN") or "").strip()

    if mode == "subscribe" and expected and token == expected:
        log.info("Webhook verified by Facebook")
        return PlainTextResponse(challenge, status_code=200)

    log.warning("Webhook verification failed (mode=%r, token match=%s)", mode, token == expected)
    raise HTTPException(status_code=403, detail="Verification failed")


# --------------------------------------------------------------------------- #
# event processing
# --------------------------------------------------------------------------- #
def _own_account_id(db: Session) -> str | None:
    row = db.get(Config, 1)
    if row and row.instagram_business_account_id:
        return row.instagram_business_account_id
    return (os.getenv("INSTAGRAM_BUSINESS_ACCOUNT_ID") or "").strip() or None


def _keyword_hit(keywords: list[str], text: str) -> bool:
    haystack = (text or "").casefold()
    return any(keyword.casefold() in haystack for keyword in keywords if keyword)


def _match_campaign(db: Session, post_id: str, text: str) -> Campaign | None:
    campaigns = (
        db.query(Campaign)
        .filter(Campaign.post_id == post_id, Campaign.is_active.is_(True))
        .order_by(Campaign.id.asc())
        .all()
    )
    for campaign in campaigns:
        if _keyword_hit(campaign.keyword_list(), text):
            return campaign
    return None


def _claim_comment(db: Session, comment_id: str, campaign_id: int) -> bool:
    """Insert the comment id. False means another delivery already handled it."""
    db.add(ProcessedComment(comment_id=comment_id, campaign_id=campaign_id))
    try:
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        log.info("Comment %s was already processed - ignoring duplicate delivery", comment_id)
        return False


def _new_stats() -> dict:
    return {
        "comments_seen": 0,
        "matched": 0,
        "replied": 0,
        "dm_sent": 0,
        "duplicates": 0,
        "skipped": 0,
        "errors": [],
    }


def _process_comment(value: dict, db: Session, stats: dict) -> None:
    comment_id = str(value.get("id") or "").strip()
    text = value.get("text") or ""
    media = value.get("media") or {}
    post_id = str(media.get("id") or "").strip()
    sender = value.get("from") or {}
    sender_id = str(sender.get("id") or "").strip()
    username = sender.get("username")

    if not comment_id or not post_id or not sender_id:
        stats["skipped"] += 1
        log.warning("Skipping incomplete comment event: %s", value)
        return

    if _own_account_id(db) == sender_id:
        stats["skipped"] += 1
        log.info("Skipping comment %s because it was written by the account itself", comment_id)
        return

    campaign = _match_campaign(db, post_id, text)
    if campaign is None:
        stats["skipped"] += 1
        log.info("Comment %s on post %s matched no active campaign keyword", comment_id, post_id)
        return

    if not _claim_comment(db, comment_id, campaign.id):
        stats["duplicates"] += 1
        return

    stats["matched"] += 1
    log.info(
        "Comment %s by %s matched campaign %s (keyword hit on post %s)",
        comment_id,
        username or sender_id,
        campaign.id,
        post_id,
    )

    reply = instagram.reply_to_comment(comment_id, campaign.comment_reply)
    if reply["ok"]:
        stats["replied"] += 1
        log.info("Public reply posted on comment %s", comment_id)
    else:
        message = f"public reply on {comment_id} failed: {reply['error']}"
        stats["errors"].append(message)
        log.error(message)

    dm = instagram.send_dm(sender_id, campaign.dm_message)
    if dm["ok"]:
        stats["dm_sent"] += 1
        log.info("DM sent to %s", sender_id)
    else:
        message = f"DM to {sender_id} failed: {dm['error']}"
        stats["errors"].append(message)
        log.error(message)


def process_payload(payload: dict, db: Session) -> dict:
    stats = _new_stats()
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            if change.get("field") != "comments":
                continue
            stats["comments_seen"] += 1
            _process_comment(change.get("value") or {}, db, stats)
    return stats


@router.post("/webhook/instagram")
async def receive_webhook(request: Request, db: Session = Depends(get_db)):
    """Receive comment events. Always 200 once the signature checks out, so
    Facebook does not retry on an application error it cannot fix."""
    raw_body = await request.body()
    if not verify_signature(raw_body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=403, detail="Invalid signature")

    try:
        payload = json.loads(raw_body or b"{}")
    except json.JSONDecodeError:
        log.warning("Webhook body was not valid JSON")
        return {"status": "ignored", "reason": "invalid json"}

    if not isinstance(payload, dict):
        return {"status": "ignored", "reason": "unexpected payload shape"}

    stats = process_payload(payload, db)
    log.info(
        "Webhook done: %d comment(s) seen, %d matched, %d replied, %d DM(s), %d duplicate(s), %d skipped",
        stats["comments_seen"],
        stats["matched"],
        stats["replied"],
        stats["dm_sent"],
        stats["duplicates"],
        stats["skipped"],
    )
    return {"status": "ok", **stats}
