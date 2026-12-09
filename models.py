"""SQLAlchemy models: Config, Campaign, ProcessedComment."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Config(Base):
    """Single-row table (id=1) holding the Instagram credentials."""

    __tablename__ = "config"

    id = Column(Integer, primary_key=True)
    access_token = Column(Text, nullable=True)
    page_id = Column(String(64), nullable=True)
    instagram_business_account_id = Column(String(64), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Campaign(Base):
    """A tracked post plus the keyword list and the two messages to send."""

    __tablename__ = "campaigns"

    id = Column(Integer, primary_key=True, autoincrement=True)
    post_id = Column(String(64), nullable=False, index=True)
    keywords = Column(Text, nullable=False)          # comma separated
    comment_reply = Column(Text, nullable=False)     # public reply on the comment
    dm_message = Column(Text, nullable=False)        # private message to the commenter
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    processed_comments = relationship("ProcessedComment", back_populates="campaign")

    def keyword_list(self) -> list[str]:
        """Split the comma separated field into clean, non-empty keywords."""
        return [k.strip() for k in (self.keywords or "").split(",") if k.strip()]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "post_id": self.post_id,
            "keywords": self.keywords,
            "keyword_list": self.keyword_list(),
            "comment_reply": self.comment_reply,
            "dm_message": self.dm_message,
            "is_active": bool(self.is_active),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ProcessedComment(Base):
    """One row per handled comment id. The unique index is the dedup guarantee."""

    __tablename__ = "processed_comments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    comment_id = Column(String(128), nullable=False, unique=True, index=True)
    campaign_id = Column(Integer, ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True)
    processed_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    campaign = relationship("Campaign", back_populates="processed_comments")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "comment_id": self.comment_id,
            "campaign_id": self.campaign_id,
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
        }
