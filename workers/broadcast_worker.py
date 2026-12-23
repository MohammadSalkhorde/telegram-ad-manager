"""Processes persistent broadcast targets with per-message tracking.

Guarantee: a message recorded as sent is never sent again; a send whose outcome is
unknown is never repeated automatically.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta

from aiogram.exceptions import (TelegramAPIError, TelegramBadRequest, TelegramForbiddenError,
                                TelegramNotFound, TelegramRetryAfter)
from sqlalchemy import or_, select, update

from core.constants import AdStatus, DeliveryStatus, JobStatus, TargetStatus
from core.logging import get_logger
from core.security import mask_secrets
from database.base import utcnow
from database.models import (Advertisement, BroadcastJob, BroadcastTarget, Channel,
                             MessageDelivery)
from database.session import Database
from integrations.telegram.sender import send_unit, split_units

log = get_logger("broadcast")
ACTIVE = (JobStatus.PENDING, JobStatus.RUNNING)
MAX_FLOOD_WAITS = 10
Notifier = Callable[[int], Awaitable[None]]


class BroadcastWorker:
    def __init__(self, db: Database, bot, concurrency: int = 3, notify: Notifier | None = None,
                 message_delay: float = 1.0, poll_seconds: float = 2.0) -> None:
        self.db, self.bot, self.notify = db, bot, notify
        self.concurrency = max(1, concurrency)
        self.message_delay, self.poll_seconds = message_delay, poll_seconds
        self._pause_until = utcnow()

    async def recover(self) -> None:
        """After a restart: in-flight sends become 'unknown', untouched targets are re-queued."""
        async with self.db.session() as s:
            targets = list(await s.scalars(select(BroadcastTarget).where(
                BroadcastTarget.status == TargetStatus.SENDING)))
            for target in targets:
                rows = list(await s.scalars(select(MessageDelivery).where(
                    MessageDelivery.target_id == target.id,
                    MessageDelivery.status == DeliveryStatus.SENDING)))
                for row in rows:
                    row.status = DeliveryStatus.UNKNOWN
                    row.error = "interrupted by restart"
                if rows:
                    target.status = TargetStatus.AMBIGUOUS
                    target.error = "ارسال هنگام توقف برنامه نامشخص ماند."
                else:
                    job = await s.get(BroadcastJob, target.job_id)
                    target.status = (TargetStatus.CANCELLED
                                     if job.status == JobStatus.CANCELLED
                                     else TargetStatus.PENDING)
        if targets:
            log.warning("recovered %s interrupted targets", len(targets))
        await self._finalize()

    async def _claim(self) -> list[int]:
        now = utcnow()
        async with self.db.session() as s:
            targets = list(await s.scalars(
                select(BroadcastTarget).join(BroadcastJob)
                .where(BroadcastJob.status.in_(ACTIVE),
                       BroadcastTarget.status == TargetStatus.PENDING,
                       or_(BroadcastTarget.next_attempt_at.is_(None),
                           BroadcastTarget.next_attempt_at <= now))
                .order_by(BroadcastTarget.id).limit(self.concurrency)))
            for target in targets:
                target.status = TargetStatus.SENDING
                target.started_at = target.started_at or now
                job = await s.get(BroadcastJob, target.job_id)
                if job.status == JobStatus.PENDING:
                    job.status, job.started_at = JobStatus.RUNNING, job.started_at or now
        return [t.id for t in targets]

    async def run_once(self) -> int:
        """Process one batch of due targets and finalize finished jobs."""
        if utcnow() < self._pause_until:
            return 0
        ids = await self._claim()
        results = await asyncio.gather(*(self._process(i) for i in ids), return_exceptions=True)
        for target_id, result in zip(ids, results):
            if isinstance(result, BaseException):
                log.error("target %s crashed", target_id, exc_info=result)
                await self._abort(target_id, "خطای داخلی")
        await self._finalize()
        return len(ids)

    async def run(self, stop: asyncio.Event) -> None:
        await self.recover()
        while not stop.is_set():
            try:
                processed = await self.run_once()
            except Exception:
                log.exception("broadcast loop error")
                processed = 0
            if not processed:
                try:
                    await asyncio.wait_for(stop.wait(), self.poll_seconds)
                except TimeoutError:
                    pass

    async def _load(self, target_id: int):
        async with self.db.session() as s:
            target = await s.get(BroadcastTarget, target_id)
            job = await s.get(BroadcastJob, target.job_id)
            channel = await s.get(Channel, target.channel_id)
            rows = list(await s.scalars(select(MessageDelivery).where(
                MessageDelivery.target_id == target_id)))
        return target, job, channel, {r.position: r.status for r in rows}

    async def _set_rows(self, s, target_id: int, positions: list[int], **values) -> None:
        await s.execute(update(MessageDelivery).where(
            MessageDelivery.target_id == target_id,
            MessageDelivery.position.in_(positions)).values(**values))

    async def _process(self, target_id: int) -> None:
        _, job, channel, states = await self._load(target_id)
        if not (channel.is_active and channel.can_post):
            await self._end(target_id, TargetStatus.FAILED, "کانال غیرفعال یا بدون مجوز ارسال است.")
            return
        for unit in split_units(job.payload):
            positions = [item["position"] for item in unit]
            current = {states[p] for p in positions}
            if current == {DeliveryStatus.SENT}:
                continue
            if DeliveryStatus.UNKNOWN in current:
                await self._end(target_id, TargetStatus.AMBIGUOUS, "وضعیت ارسال قبلی نامشخص است.")
                return
            async with self.db.session() as s:
                if (await s.get(BroadcastJob, job.id)).status == JobStatus.CANCELLED:
                    (await s.get(BroadcastTarget, target_id)).status = TargetStatus.CANCELLED
                    return
                # Committed BEFORE the API call so a crash leaves evidence.
                await self._set_rows(s, target_id, positions, status=DeliveryStatus.SENDING,
                                     attempts=MessageDelivery.attempts + 1)
            try:
                message_ids = await send_unit(self.bot, channel.chat_id, unit)
            except TelegramRetryAfter as exc:
                await self._flood_wait(target_id, positions, exc.retry_after)
                return
            except (TelegramForbiddenError, TelegramBadRequest, TelegramNotFound) as exc:
                # Telegram rejected the request: nothing was delivered.
                error = mask_secrets(exc.message)[:500]
                async with self.db.session() as s:
                    await self._set_rows(s, target_id, positions,
                                         status=DeliveryStatus.FAILED, error=error)
                    row = await s.get(Channel, channel.id)
                    row.last_error = error
                    lost = ("not enough rights", "chat not found", "need administrator")
                    if isinstance(exc, TelegramForbiddenError) or any(
                            m in error.lower() for m in lost):
                        row.can_post = False
                await self._end(target_id, TargetStatus.FAILED, error)
                return
            except (TelegramAPIError, OSError, TimeoutError) as exc:
                # Network or server error: the message may or may not have arrived.
                error = mask_secrets(f"{type(exc).__name__}: {exc}")[:500]
                async with self.db.session() as s:
                    await self._set_rows(s, target_id, positions,
                                         status=DeliveryStatus.UNKNOWN, error=error)
                await self._end(target_id, TargetStatus.AMBIGUOUS, error)
                return
            async with self.db.session() as s:
                for position, message_id in zip(positions, message_ids):
                    await self._set_rows(s, target_id, [position], status=DeliveryStatus.SENT,
                                         telegram_message_id=message_id, sent_at=utcnow(),
                                         error=None)
            states.update({p: DeliveryStatus.SENT for p in positions})
            await asyncio.sleep(self.message_delay)
        await self._end(target_id, TargetStatus.SUCCESS, None)

    async def _flood_wait(self, target_id: int, positions: list[int], seconds: int) -> None:
        until = utcnow() + timedelta(seconds=seconds + 1)
        self._pause_until = max(self._pause_until, until)
        log.warning("flood wait %ss (target %s)", seconds, target_id)
        async with self.db.session() as s:
            await self._set_rows(s, target_id, positions, status=DeliveryStatus.PENDING)
            target = await s.get(BroadcastTarget, target_id)
            target.attempts += 1
            target.next_attempt_at = until
            job = await s.get(BroadcastJob, target.job_id)
            if job.status == JobStatus.CANCELLED:
                target.status = TargetStatus.CANCELLED
                return
            if target.attempts < MAX_FLOOD_WAITS:
                target.status = TargetStatus.PENDING
                return
            await self._set_rows(s, target_id, positions, status=DeliveryStatus.FAILED)
        await self._end(target_id, TargetStatus.FAILED, "محدودیت ارسال تلگرام ادامه داشت.")

    async def _abort(self, target_id: int, reason: str) -> None:
        async with self.db.session() as s:
            result = await s.execute(update(MessageDelivery).where(
                MessageDelivery.target_id == target_id,
                MessageDelivery.status == DeliveryStatus.SENDING)
                .values(status=DeliveryStatus.UNKNOWN, error=reason))
        status = TargetStatus.AMBIGUOUS if result.rowcount else TargetStatus.FAILED
        await self._end(target_id, status, reason)

    async def _end(self, target_id: int, status: TargetStatus, error: str | None) -> None:
        async with self.db.session() as s:
            target = await s.get(BroadcastTarget, target_id)
            sent = await s.scalar(select(MessageDelivery.id).where(
                MessageDelivery.target_id == target_id,
                MessageDelivery.status == DeliveryStatus.SENT).limit(1))
            if status == TargetStatus.FAILED and sent:
                status = TargetStatus.PARTIAL
            target.status, target.error, target.finished_at = status, error, utcnow()
            if status == TargetStatus.SUCCESS:
                channel = await s.get(Channel, target.channel_id)
                channel.success_count += 1
                channel.last_published_at, channel.last_error = utcnow(), None
        if error:
            log.warning("target %s %s: %s", target_id, status, error)

    async def _finalize(self) -> None:
        finished: list[int] = []
        async with self.db.session() as s:
            jobs = list(await s.scalars(select(BroadcastJob).where(
                BroadcastJob.status.in_(ACTIVE))))
            for job in jobs:
                statuses = list(await s.scalars(select(BroadcastTarget.status).where(
                    BroadcastTarget.job_id == job.id)))
                if {TargetStatus.PENDING, TargetStatus.SENDING} & set(statuses):
                    continue
                if all(x == TargetStatus.SUCCESS for x in statuses):
                    job.status, ad_status = JobStatus.COMPLETED, AdStatus.COMPLETED
                elif any(x in (TargetStatus.SUCCESS, TargetStatus.PARTIAL,
                               TargetStatus.AMBIGUOUS) for x in statuses):
                    job.status, ad_status = JobStatus.PARTIAL, AdStatus.PARTIAL
                else:
                    job.status, ad_status = JobStatus.FAILED, AdStatus.FAILED
                job.finished_at = utcnow()
                (await s.get(Advertisement, job.advertisement_id)).status = ad_status
                finished.append(job.id)
            if self.notify:
                await s.flush()
                pending = list(await s.scalars(select(BroadcastJob).where(
                    BroadcastJob.status.in_([JobStatus.COMPLETED, JobStatus.PARTIAL,
                                             JobStatus.FAILED]),
                    BroadcastJob.report_sent.is_(False))))
                for job in pending:
                    job.report_sent = True
                finished = [j.id for j in pending]
        if self.notify:
            for job_id in finished:
                try:
                    await self.notify(job_id)
                except Exception:
                    log.exception("could not deliver report for job %s", job_id)
