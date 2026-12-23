"""Gemini keys and AI request log."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base, IdMixin


class GeminiKey(IdMixin, Base):
    __tablename__ = "gemini_keys"

    name: Mapped[str] = mapped_column(String(64), unique=True)
    encrypted_key: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    priority: Mapped[int] = mapped_column(default=100)
    is_active: Mapped[bool] = mapped_column(default=True)
    quota_group: Mapped[str] = mapped_column(String(64), default="default")
    usage_count: Mapped[int] = mapped_column(default=0)
    last_used_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(String(512))
    cooldown_until: Mapped[datetime | None]
    health: Mapped[str] = mapped_column(String(16), default="unknown")


class AIRequest(IdMixin, Base):
    __tablename__ = "ai_requests"

    operation_id: Mapped[str] = mapped_column(String(32), index=True)
    key_id: Mapped[int | None] = mapped_column(
        ForeignKey("gemini_keys.id", ondelete="SET NULL"), index=True)
    success: Mapped[bool]
    error_type: Mapped[str | None] = mapped_column(String(32))
    failover: Mapped[bool] = mapped_column(default=False)
    duration_ms: Mapped[int] = mapped_column(default=0)
