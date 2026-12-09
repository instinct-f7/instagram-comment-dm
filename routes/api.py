"""REST API used by the dashboard: credentials and campaigns."""

import logging
import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

import instagram
from database import get_db
from models import Campaign, Config

router = APIRouter(prefix="/api", tags=["api"])
log = logging.getLogger("api")


# --------------------------------------------------------------------------- #
# schemas
# --------------------------------------------------------------------------- #
class ConfigIn(BaseModel):
    access_token: str | None = None
    page_id: str | None = None
    instagram_business_account_id: str | None = None


class CampaignIn(BaseModel):
    post_id: str
    keywords: str
    comment_reply: str
    dm_message: str
    is_active: bool = True

    @field_validator("post_id")
    @classmethod
    def _clean_post_id(cls, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError("Post ID is required")
        if not value.isdigit():
            raise ValueError("Post ID must be the numeric media ID, for example 17912345678901234")
        return value

    @field_validator("keywords")
    @classmethod
    def _clean_keywords(cls, value: str) -> str:
        parts = [part.strip() for part in (value or "").split(",") if part.strip()]
        if not parts:
            raise ValueError("Add at least one keyword")
        return ", ".join(parts)

    @field_validator("comment_reply", "dm_message")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError("This field cannot be empty")
        return value


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _get_or_create_config(db: Session) -> Config:
    row = db.get(Config, 1)
    if row is None:
        row = Config(id=1)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def _mask(token: str | None) -> str:
    if not token:
        return ""
    if len(token) <= 10:
        return "*" * len(token)
    return f"{token[:6]}...{token[-4:]}"


def _get_campaign(db: Session, campaign_id: int) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


# --------------------------------------------------------------------------- #
# config
# --------------------------------------------------------------------------- #
@router.get("/config")
def read_config(db: Session = Depends(get_db)):
    row = _get_or_create_config(db)
    env_token = (os.getenv("INSTAGRAM_ACCESS_TOKEN") or "").strip()
    effective_token = row.access_token or env_token
    return {
        "page_id": row.page_id or "",
        "instagram_business_account_id": row.instagram_business_account_id or "",
        "has_access_token": bool(effective_token),
        "access_token_preview": _mask(effective_token),
        "access_token_source": "database" if row.access_token else ("environment" if env_token else None),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.post("/config")
def save_config(payload: ConfigIn, db: Session = Depends(get_db)):
    row = _get_or_create_config(db)

    # A blank token means "keep the one already saved", so the form never wipes
    # a token just because the browser only ever saw a masked preview.
    if payload.access_token is not None and payload.access_token.strip():
        row.access_token = payload.access_token.strip()
    if payload.page_id is not None:
        row.page_id = payload.page_id.strip() or None
    if payload.instagram_business_account_id is not None:
        row.instagram_business_account_id = payload.instagram_business_account_id.strip() or None

    db.commit()
    db.refresh(row)
    log.info("Settings updated (token set: %s)", bool(row.access_token))
    return read_config(db)


# --------------------------------------------------------------------------- #
# campaigns
# --------------------------------------------------------------------------- #
@router.get("/campaigns")
def list_campaigns(db: Session = Depends(get_db)):
    campaigns = db.query(Campaign).order_by(Campaign.id.desc()).all()
    return {"campaigns": [c.to_dict() for c in campaigns]}


@router.get("/campaigns/{campaign_id}")
def read_campaign(campaign_id: int, db: Session = Depends(get_db)):
    return _get_campaign(db, campaign_id).to_dict()


@router.post("/campaigns", status_code=201)
def create_campaign(payload: CampaignIn, db: Session = Depends(get_db)):
    campaign = Campaign(
        post_id=payload.post_id,
        keywords=payload.keywords,
        comment_reply=payload.comment_reply,
        dm_message=payload.dm_message,
        is_active=payload.is_active,
    )
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    log.info("Campaign %s created for post %s", campaign.id, campaign.post_id)
    return campaign.to_dict()


@router.put("/campaigns/{campaign_id}")
def update_campaign(campaign_id: int, payload: CampaignIn, db: Session = Depends(get_db)):
    campaign = _get_campaign(db, campaign_id)
    campaign.post_id = payload.post_id
    campaign.keywords = payload.keywords
    campaign.comment_reply = payload.comment_reply
    campaign.dm_message = payload.dm_message
    campaign.is_active = payload.is_active
    db.commit()
    db.refresh(campaign)
    log.info("Campaign %s updated", campaign.id)
    return campaign.to_dict()


@router.delete("/campaigns/{campaign_id}")
def delete_campaign(campaign_id: int, db: Session = Depends(get_db)):
    campaign = _get_campaign(db, campaign_id)
    db.delete(campaign)
    db.commit()
    log.info("Campaign %s deleted", campaign_id)
    return {"deleted": True, "id": campaign_id}


@router.post("/campaigns/{campaign_id}/toggle")
def toggle_campaign(campaign_id: int, db: Session = Depends(get_db)):
    campaign = _get_campaign(db, campaign_id)
    campaign.is_active = not bool(campaign.is_active)
    db.commit()
    db.refresh(campaign)
    log.info("Campaign %s is now %s", campaign.id, "active" if campaign.is_active else "inactive")
    return campaign.to_dict()


# --------------------------------------------------------------------------- #
# post preview
# --------------------------------------------------------------------------- #
@router.get("/posts/{post_id}/preview")
def post_preview(post_id: str):
    post_id = (post_id or "").strip()
    if not post_id.isdigit():
        raise HTTPException(status_code=400, detail="Post ID must be the numeric media ID")
    result = instagram.get_post_details(post_id)
    if not result["ok"]:
        raise HTTPException(status_code=502, detail=result["error"] or "Instagram did not return the post")
    return {"ok": True, "post": result["post"]}
