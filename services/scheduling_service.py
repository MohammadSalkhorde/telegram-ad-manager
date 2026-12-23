"""Persistent schedules; dates are entered in the configured timezone, stored as UTC."""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from core.constants import AdStatus, TaskStatus
from core.exceptions import AppError, DuplicateCampaign, NotFound, ValidationError
from core.logging import get_logger
from database.base import utcnow
from database.models import Advertisement, ScheduledTask
from database.repositories.repos import ActivityRepo
from database.session import Database
from services.broadcast_service import create_job_in

log = get_logger("scheduler")
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> date:
    """Arithmetic Jalali calendar conversion (accurate for 1178-1633)."""
    if not (1 <= jm <= 12 and 1 <= jd <= (31 if jm <= 6 else 30)):
        raise ValueError("invalid Jalali date")
    jy += 1595
    days = -355668 + 365 * jy + (jy // 33) * 8 + ((jy % 33) + 3) // 4 + jd
    days += (jm - 1) * 31 if jm < 7 else (jm - 7) * 30 + 186
    return date.fromordinal(days - 365)


def parse_local(raw: str, tz: ZoneInfo) -> datetime:
    """Parse 'YYYY-MM-DD HH:MM' (Gregorian or Jalali) and return naive UTC."""
    match = re.fullmatch(r"\s*(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(\d{1,2}):(\d{2})\s*",
                         raw.translate(_DIGITS))
    if not match:
        raise ValidationError("قالب تاریخ: 1405/10/15 18:30 یا 2027-01-05 18:30")
    year, month, day, hour, minute = map(int, match.groups())
    try:
        day_value = (jalali_to_gregorian(year, month, day) if year < 1700
                     else date(year, month, day))
        local = datetime(day_value.year, day_value.month, day_value.day, hour, minute, tzinfo=tz)
    except ValueError as exc:
        raise ValidationError("تاریخ یا ساعت نامعتبر است.") from exc
    return local.astimezone(UTC).replace(tzinfo=None)


def to_local(value: datetime, tz: ZoneInfo) -> str:
    return value.replace(tzinfo=UTC).astimezone(tz).strftime("%Y-%m-%d %H:%M")


class SchedulingService:
    def __init__(self, db: Database, tz: ZoneInfo, grace_hours: int = 24) -> None:
        self.db, self.tz = db, tz
        self.grace = timedelta(hours=grace_hours)

    def _future(self, run_at: datetime) -> None:
        if run_at <= utcnow():
            raise ValidationError("زمان انتخابی گذشته است.")

    async def schedule(self, actor_id: int, ad_id: int, run_at: datetime,
                       channel_ids: list[int] | None = None) -> int:
        self._future(run_at)
        async with self.db.session() as s:
            ad = await s.get(Advertisement, ad_id)
            if ad is None or ad.deleted_at:
                raise NotFound()
            if ad.status in (AdStatus.DRAFT, AdStatus.PENDING_APPROVAL, AdStatus.ARCHIVED,
                             AdStatus.SENDING):
                raise ValidationError("این تبلیغ در وضعیت فعلی قابل زمان‌بندی نیست.")
            if await s.scalar(select(ScheduledTask.id).where(
                    ScheduledTask.advertisement_id == ad_id, ScheduledTask.run_at == run_at,
                    ScheduledTask.status == TaskStatus.SCHEDULED)):
                raise DuplicateCampaign()
            task = ScheduledTask(advertisement_id=ad_id, run_at=run_at, created_by=actor_id,
                                 channel_ids=channel_ids)
            s.add(task)
            ad.status = AdStatus.SCHEDULED
            await s.flush()
            await ActivityRepo(s).record(actor_id, "schedule.create", f"task={task.id}")
        return task.id

    async def _pending(self, s, task_id: int) -> ScheduledTask:
        task = await s.get(ScheduledTask, task_id)
        if task is None or task.status != TaskStatus.SCHEDULED:
            raise ValidationError("این زمان‌بندی دیگر فعال نیست.")
        return task

    async def _release_ad(self, s, ad_id: int) -> None:
        other = await s.scalar(select(ScheduledTask.id).where(
            ScheduledTask.advertisement_id == ad_id,
            ScheduledTask.status == TaskStatus.SCHEDULED).limit(1))
        ad = await s.get(Advertisement, ad_id)
        if not other and ad.status == AdStatus.SCHEDULED:
            ad.status = AdStatus.READY

    async def reschedule(self, actor_id: int, task_id: int, run_at: datetime) -> None:
        self._future(run_at)
        async with self.db.session() as s:
            (await self._pending(s, task_id)).run_at = run_at
            await ActivityRepo(s).record(actor_id, "schedule.edit", str(task_id))

    async def cancel(self, actor_id: int, task_id: int) -> None:
        async with self.db.session() as s:
            task = await self._pending(s, task_id)
            task.status = TaskStatus.CANCELLED
            await s.flush()
            await self._release_ad(s, task.advertisement_id)
            await ActivityRepo(s).record(actor_id, "schedule.cancel", str(task_id))

    async def run_now(self, actor_id: int, task_id: int) -> int:
        async with self.db.session() as s:
            task = await self._pending(s, task_id)
            job = await create_job_in(s, actor_id, task.advertisement_id, task.channel_ids,
                                      f"task:{task.id}")
            task.status, task.job_id, task.executed_at = TaskStatus.DONE, job.id, utcnow()
        return job.id

    async def get(self, task_id: int) -> ScheduledTask:
        async with self.db.session() as s:
            task = await s.get(ScheduledTask, task_id)
        if task is None:
            raise NotFound()
        return task

    async def list(self, history: bool = False, limit: int = 20):
        where = (ScheduledTask.status != TaskStatus.SCHEDULED if history
                 else ScheduledTask.status == TaskStatus.SCHEDULED)
        order = ScheduledTask.id.desc() if history else ScheduledTask.run_at
        async with self.db.session() as s:
            rows = await s.execute(
                select(ScheduledTask, Advertisement.title)
                .join(Advertisement, Advertisement.id == ScheduledTask.advertisement_id)
                .where(where).order_by(order).limit(limit))
            return [(task, title) for task, title in rows]

    async def execute_due(self, now: datetime | None = None) -> list[int]:
        """Turn each due task into a broadcast job atomically. Safe to call repeatedly."""
        now = now or utcnow()
        async with self.db.session() as s:
            ids = list(await s.scalars(select(ScheduledTask.id).where(
                ScheduledTask.status == TaskStatus.SCHEDULED, ScheduledTask.run_at <= now)
                .order_by(ScheduledTask.run_at)))
        jobs = []
        for task_id in ids:
            try:
                async with self.db.session() as s:
                    task = await s.get(ScheduledTask, task_id)
                    if task.status != TaskStatus.SCHEDULED:
                        continue
                    if now - task.run_at > self.grace:
                        raise ValidationError("مهلت اجرای زمان‌بندی گذشته بود.")
                    job = await create_job_in(s, task.created_by, task.advertisement_id,
                                              task.channel_ids, f"task:{task.id}")
                    task.status, task.job_id, task.executed_at = TaskStatus.DONE, job.id, now
                    jobs.append(job.id)
                log.info("task %s executed", task_id)
            except DuplicateCampaign:
                log.info("task %s waits for the active campaign", task_id)
            except AppError as exc:
                async with self.db.session() as s:
                    task = await s.get(ScheduledTask, task_id)
                    task.status, task.error = TaskStatus.FAILED, str(exc)[:512]
                    task.executed_at = now
                    await s.flush()
                    await self._release_ad(s, task.advertisement_id)
                log.warning("task %s failed: %s", task_id, exc)
        return jobs
