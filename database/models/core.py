"""Administrators, channels, settings, activity log and FSM storage."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from core.constants import Role
from database.base import Base, IdMixin, enum_check, utcnow


class Admin(IdMixin, Base):
    __tablename__ = "admins"
    __table_args__ = (enum_check("role", Role),)

    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    role: Mapped[str] = mapped_column(String(16), default=Role.ADMIN)
    is_active: Mapped[bool] = mapped_column(default=True)
    added_by: Mapped[int | None] = mapped_column(BigInteger)

    @property
    def is_owner(self) -> bool:
        return self.role == Role.OWNER


class Channel(IdMixin, Base):
    __tablename__ = "channels"

    chat_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    title: Mapped[str] = mapped_column(String(256), default="")
    username: Mapped[str | None] = mapped_column(String(64))
    chat_type: Mapped[str] = mapped_column(String(16), default="channel")
    member_status: Mapped[str] = mapped_column(String(16), default="unknown")
    is_admin: Mapped[bool] = mapped_column(default=False)
    can_post: Mapped[bool] = mapped_column(default=False)
    is_active: Mapped[bool] = mapped_column(default=True, index=True)
    last_checked_at: Mapped[datetime | None]
    last_published_at: Mapped[datetime | None]
    success_count: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(String(512))


class ActivityLog(IdMixin, Base):
    __tablename__ = "activity_logs"

    actor_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    details: Mapped[str] = mapped_column(Text, default="")


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class FsmRecord(Base):
    __tablename__ = "fsm_states"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    state: Mapped[str | None] = mapped_column(String(128))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
