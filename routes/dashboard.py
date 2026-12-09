"""Dashboard HTML routes (Jinja2 templates)."""

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from database import get_db
from models import Campaign

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

router = APIRouter(tags=["dashboard"])


@router.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/dashboard")


@router.get("/dashboard", response_class=HTMLResponse)
def settings_page(request: Request):
    webhook_path = "/webhook/instagram"
    return templates.TemplateResponse(
        "settings.html",
        {
            "request": request,
            "active": "settings",
            "webhook_path": webhook_path,
            "webhook_public_url": str(request.base_url).rstrip("/") + webhook_path,
            "verify_token_set": bool((os.getenv("WEBHOOK_VERIFY_TOKEN") or "").strip()),
            "app_secret_set": bool((os.getenv("FACEBOOK_APP_SECRET") or "").strip()),
        },
    )


@router.get("/dashboard/campaigns", response_class=HTMLResponse)
def campaigns_page(request: Request, db: Session = Depends(get_db)):
    campaigns = db.query(Campaign).order_by(Campaign.id.desc()).all()
    return templates.TemplateResponse(
        "campaigns.html",
        {
            "request": request,
            "active": "campaigns",
            "campaigns": campaigns,
        },
    )


@router.get("/dashboard/campaigns/new", response_class=HTMLResponse)
def new_campaign_page(request: Request):
    return templates.TemplateResponse(
        "campaign_form.html",
        {
            "request": request,
            "active": "campaigns",
            "mode": "new",
            "campaign": None,
        },
    )


@router.get("/dashboard/campaigns/{campaign_id}/edit", response_class=HTMLResponse)
def edit_campaign_page(campaign_id: int, request: Request, db: Session = Depends(get_db)):
    campaign = db.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return templates.TemplateResponse(
        "campaign_form.html",
        {
            "request": request,
            "active": "campaigns",
            "mode": "edit",
            "campaign": campaign,
        },
    )
