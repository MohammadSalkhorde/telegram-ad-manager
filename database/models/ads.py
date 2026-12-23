"""Advertisements, their ordered messages, media and templates."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.constants import AdStatus, ContentType
from database.base import Base, IdMixin, enum_check, utcnow


class Advertisement(IdMixin, Base):
    __tablename__ = "advertisements"
    __table_args__ = (enum_check("status", AdStatus),)

    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(24), default=AdStatus.DRAFT, index=True)
    created_by: Mapped[int] = mapped_column(BigInteger, index=True)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(index=True)
    archived_from: Mapped[str | None] = mapped_column(String(24))
    language_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("language_profiles.id", ondelete="SET NULL"))

    messages: Mapped[list[AdMessage]] = relationship(
        back_populates="advertisement", cascade="all, delete-orphan",
        order_by="AdMessage.position", lazy="selectin")


class AdMessage(IdMixin, Base):
    __tablename__ = "advertisement_messages"
    __table_args__ = (UniqueConstraint("advertisement_id", "position"),
                      enum_check("content_type", ContentType))

    advertisement_id: Mapped[int] = mapped_column(
        ForeignKey("advertisements.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    content_type: Mapped[str] = mapped_column(String(16))
    # Original content is never overwritten; AI and manual versions are stored beside it.
    text: Mapped[str | None] = mapped_column(Text)
    entities: Mapped[list | None] = mapped_column(JSON)
    generated_text: Mapped[str | None] = mapped_column(Text)
    final_text: Mapped[str | None] = mapped_column(Text)
    final_entities: Mapped[list | None] = mapped_column(JSON)
    final_source: Mapped[str] = mapped_column(String(8), default="original")
    buttons: Mapped[list | None] = mapped_column(JSON)
    media_group_id: Mapped[str | None] = mapped_column(String(64))
    source_message_id: Mapped[int | None]

    advertisement: Mapped[Advertisement] = relationship(back_populates="messages")
    media: Mapped[MessageMedia | None] = relationship(
        cascade="all, delete-orphan", uselist=False, lazy="selectin")

    @property
    def effective_text(self) -> str | None:
        return self.text if self.final_source == "original" else self.final_text

    @property
    def effective_entities(self) -> list | None:
        return self.entities if self.final_source == "original" else self.final_entities


class MessageMedia(IdMixin, Base):
    __tablename__ = "message_media"

    message_id: Mapped[int] = mapped_column(
        ForeignKey("advertisement_messages.id", ondelete="CASCADE"), unique=True)
    file_id: Mapped[str] = mapped_column(String(256))
    file_unique_id: Mapped[str] = mapped_column(String(128))
    file_name: Mapped[str | None] = mapped_column(String(256))
    mime_type: Mapped[str | None] = mapped_column(String(128))
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    width: Mapped[int | None]
    height: Mapped[int | None]
    duration: Mapped[int | None]


class AdTemplate(IdMixin, Base):
    __tablename__ = "ad_templates"

    name: Mapped[str] = mapped_column(String(200))
    payload: Mapped[list] = mapped_column(JSON)
    created_by: Mapped[int] = mapped_column(BigInteger)
