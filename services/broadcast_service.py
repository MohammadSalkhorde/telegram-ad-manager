"""Creation and control of persistent broadcast jobs."""
from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.constants import AdStatus, DeliveryStatus, JobStatus, TargetStatus
from core.exceptions import DuplicateCampaign, NotFound, ValidationError
from core.logging import get_logger
from database.base import utcnow
from database.models import (Advertisement, BroadcastJob, BroadcastTarget, Channel,
                             MessageDelivery)
from database.repositories.repos import ActivityRepo, ChannelRepo
from database.session import Database
from integrations.telegram.sender import build_payload

log = get_logger("broadcast")
ACTIVE = (JobStatus.PENDING, JobStatus.RUNNING)


async def create_job_in(s: AsyncSession, actor_id: int, ad_id: int,
                        channel_ids: list[int] | None, dedupe_key: str | None) -> BroadcastJob:
    """Create job, targets and delivery rows inside the caller's transaction."""
    ad = await s.get(Advertisement, ad_id)
    if ad is None or ad.deleted_at or ad.status == AdStatus.ARCHIVED:
        raise NotFound("تبلیغ پیدا نشد یا بایگانی شده است.")
    if ad.status in (AdStatus.DRAFT, AdStatus.PENDING_APPROVAL) or not ad.messages:
        raise ValidationError("ابتدا تبلیغ را نهایی و تأیید کنید.")
    busy = await s.scalar(select(BroadcastJob.id).where(
        (BroadcastJob.advertisement_id == ad_id) & BroadcastJob.status.in_(ACTIVE)).limit(1))
    if busy or (dedupe_key and await s.scalar(
            select(BroadcastJob.id).where(BroadcastJob.dedupe_key == dedupe_key))):
        raise DuplicateCampaign()
    channels = await ChannelRepo(s).eligible()
    if channel_ids is not None:
        wanted = set(channel_ids)
        channels = [c for c in channels if c.id in wanted]
    if not channels:
        raise ValidationError("هیچ کانال فعالی با مجوز ارسال انتخاب نشده است.")
    payload = build_payload(ad.messages)
    job = BroadcastJob(advertisement_id=ad_id, created_by=actor_id, payload=payload,
                       dedupe_key=dedupe_key)
    s.add(job)
    await s.flush()
    for channel in channels:
        target = BroadcastTarget(job_id=job.id, channel_id=channel.id)
        s.add(target)
        await s.flush()
        s.add_all(MessageDelivery(target_id=target.id, position=i["position"], unit=i["unit"])
                  for i in payload)
    ad.status = AdStatus.SENDING
    await ActivityRepo(s).record(actor_id, "broadcast.create", f"job={job.id} ad={ad_id}")
    return job


class BroadcastService:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(self, actor_id: int, ad_id: int, channel_ids: list[int] | None = None,
                     dedupe_key: str | None = None) -> int:
        try:
            async with self.db.session() as s:
                job = await create_job_in(s, actor_id, ad_id, channel_ids, dedupe_key)
        except IntegrityError as exc:
            raise DuplicateCampaign() from exc
        log.info("job %s created for ad %s", job.id, ad_id)
        return job.id

    async def get(self, job_id: int) -> BroadcastJob:
        async with self.db.session() as s:
            job = await s.get(BroadcastJob, job_id)
        if job is None:
            raise NotFound()
        return job

    async def recent(self, limit: int = 15):
        async with self.db.session() as s:
            rows = await s.execute(
                select(BroadcastJob, Advertisement.title)
                .join(Advertisement, Advertisement.id == BroadcastJob.advertisement_id)
                .order_by(BroadcastJob.id.desc()).limit(limit))
            return [(job, title) for job, title in rows]

    async def report(self, job_id: int) -> dict:
        async with self.db.session() as s:
            job = await s.get(BroadcastJob, job_id)
            if job is None:
                raise NotFound()
            counts = dict((await s.execute(
                select(BroadcastTarget.status, func.count())
                .where(BroadcastTarget.job_id == job_id)
                .group_by(BroadcastTarget.status))).all())
            problems = (await s.execute(
                select(Channel.title, BroadcastTarget.status, BroadcastTarget.error)
                .join(Channel, Channel.id == BroadcastTarget.channel_id)
                .where(BroadcastTarget.job_id == job_id, BroadcastTarget.status.in_(
                    [TargetStatus.FAILED, TargetStatus.PARTIAL, TargetStatus.AMBIGUOUS]))
                .limit(15))).all()
        return {"job": job, "counts": counts, "problems": [tuple(p) for p in problems]}

    async def cancel(self, actor_id: int, job_id: int) -> None:
        async with self.db.session() as s:
            job = await s.get(BroadcastJob, job_id)
            if job is None or job.status not in ACTIVE:
                raise ValidationError("این کمپین قابل لغو نیست.")
            job.status, job.finished_at = JobStatus.CANCELLED, utcnow()
            await s.execute(update(BroadcastTarget).where(
                BroadcastTarget.job_id == job_id, BroadcastTarget.status == TargetStatus.PENDING)
                .values(status=TargetStatus.CANCELLED))
            ad = await s.get(Advertisement, job.advertisement_id)
            ad.status = AdStatus.READY
            await ActivityRepo(s).record(actor_id, "broadcast.cancel", str(job_id))

    async def retry_failed(self, actor_id: int, job_id: int,
                           include_ambiguous: bool = False) -> int:
        """Re-queue failed targets. Confirmed messages are never sent again."""
        statuses = [TargetStatus.FAILED, TargetStatus.PARTIAL]
        rows = [DeliveryStatus.FAILED]
        if include_ambiguous:
            statuses.append(TargetStatus.AMBIGUOUS)
            rows.append(DeliveryStatus.UNKNOWN)
        try:
            async with self.db.session() as s:
                job = await s.get(BroadcastJob, job_id)
                if job is None or job.status in ACTIVE or job.status == JobStatus.CANCELLED:
                    raise ValidationError("تلاش مجدد فقط برای کمپین پایان‌یافته ممکن است.")
                targets = list(await s.scalars(select(BroadcastTarget).where(
                    BroadcastTarget.job_id == job_id, BroadcastTarget.status.in_(statuses))))
                if not targets:
                    raise ValidationError("مقصد ناموفقی برای تلاش مجدد وجود ندارد.")
                for target in targets:
                    target.status, target.attempts = TargetStatus.PENDING, 0
                    target.next_attempt_at, target.error = None, None
                    await s.execute(update(MessageDelivery).where(
                        MessageDelivery.target_id == target.id, MessageDelivery.status.in_(rows))
                        .values(status=DeliveryStatus.PENDING, error=None))
                job.status, job.finished_at, job.report_sent = JobStatus.PENDING, None, False
                ad = await s.get(Advertisement, job.advertisement_id)
                ad.status = AdStatus.SENDING
                await ActivityRepo(s).record(actor_id, "broadcast.retry", str(job_id))
        except IntegrityError as exc:
            raise DuplicateCampaign() from exc
        return len(targets)
