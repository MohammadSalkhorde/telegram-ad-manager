"""Broadcast jobs, targets, per-message deliveries and schedules."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from core.constants import DeliveryStatus, JobStatus, TargetStatus, TaskStatus
from database.base import Base, IdMixin, enum_check


class BroadcastJob(IdMixin, Base):
    __tablename__ = "broadcast_jobs"
    __table_args__ = (
        enum_check("status", JobStatus),
        Index("uq_active_job_per_ad", "advertisement_id", unique=True,
              sqlite_where=text("status IN ('pending','running')")),
    )

    advertisement_id: Mapped[int] = mapped_column(ForeignKey("advertisements.id"), index=True)
    status: Mapped[str] = mapped_column(String(24), default=JobStatus.PENDING, index=True)
    created_by: Mapped[int] = mapped_column(BigInteger)
    dedupe_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    payload: Mapped[list] = mapped_column(JSON)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    report_sent: Mapped[bool] = mapped_column(default=False)


class BroadcastTarget(IdMixin, Base):
    __tablename__ = "broadcast_targets"
    __table_args__ = (UniqueConstraint("job_id", "channel_id"), enum_check("status", TargetStatus))

    job_id: Mapped[int] = mapped_column(
        ForeignKey("broadcast_jobs.id", ondelete="CASCADE"), index=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=TargetStatus.PENDING, index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(String(512))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class MessageDelivery(IdMixin, Base):
    __tablename__ = "broadcast_message_deliveries"
    __table_args__ = (UniqueConstraint("target_id", "position"),
                      enum_check("status", DeliveryStatus))

    target_id: Mapped[int] = mapped_column(
        ForeignKey("broadcast_targets.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    unit: Mapped[int]  # messages sent in one API call (album) share a unit
    status: Mapped[str] = mapped_column(String(16), default=DeliveryStatus.PENDING)
    telegram_message_id: Mapped[int | None]
    attempts: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None]


class ScheduledTask(IdMixin, Base):
    __tablename__ = "scheduled_tasks"
    __table_args__ = (enum_check("status", TaskStatus),
                      Index("ix_scheduled_due", "status", "run_at"))

    advertisement_id: Mapped[int] = mapped_column(ForeignKey("advertisements.id"), index=True)
    run_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(16), default=TaskStatus.SCHEDULED)
    channel_ids: Mapped[list | None] = mapped_column(JSON)  # None = all eligible at run time
    created_by: Mapped[int] = mapped_column(BigInteger)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("broadcast_jobs.id"))
    error: Mapped[str | None] = mapped_column(String(512))
    executed_at: Mapped[datetime | None]
