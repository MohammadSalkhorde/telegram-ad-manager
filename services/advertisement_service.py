"""Advertisement lifecycle. Original content is never overwritten."""
from __future__ import annotations

import asyncio
from collections import defaultdict

from core.constants import PAGE_SIZE, AdStatus, JobStatus, TaskStatus
from core.exceptions import NotFound, ValidationError
from core.logging import get_logger
from database.base import utcnow
from database.models import (AdMessage, AdTemplate, Advertisement, BroadcastJob, MessageMedia,
                             ScheduledTask)
from database.repositories.base import Repository
from database.repositories.repos import ActivityRepo, AdRepo, TemplateRepo
from database.session import Database
from services.media_service import MEDIA_FIELDS, MessageContent, validate_text

log = get_logger("advertisement")
MAX_MESSAGES = 50


class _MessageRepo(Repository[AdMessage]):
    model = AdMessage


class _JobRepo(Repository[BroadcastJob]):
    model = BroadcastJob


class _TaskRepo(Repository[ScheduledTask]):
    model = ScheduledTask


async def _reposition(session, ordered: list[AdMessage]) -> None:
    """Two-phase update so the (advertisement_id, position) constraint never trips."""
    for index, message in enumerate(ordered):
        message.position = -index - 1
    await session.flush()
    for index, message in enumerate(ordered):
        message.position = index
    await session.flush()


class AdvertisementService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def create(self, actor_id: int, title: str) -> Advertisement:
        title = title.strip()
        if not title or len(title) > 200:
            raise ValidationError("عنوان باید بین ۱ تا ۲۰۰ نویسه باشد.")
        async with self.db.session() as s:
            ad = await AdRepo(s).add(Advertisement(title=title, created_by=actor_id, messages=[]))
            await ActivityRepo(s).record(actor_id, "ad.create", str(ad.id))
        return ad

    async def get(self, ad_id: int) -> Advertisement:
        async with self.db.session() as s:
            ad = await AdRepo(s).get(ad_id)
        if ad is None:
            raise NotFound("تبلیغ پیدا نشد.")
        return ad

    async def search(self, page: int = 0, statuses: list[str] | None = None, query: str = "",
                     deleted: bool = False):
        async with self.db.session() as s:
            return await AdRepo(s).search(page, PAGE_SIZE, statuses, query, deleted)

    async def _editable(self, session, ad_id: int) -> Advertisement:
        ad = await AdRepo(session).require(ad_id)
        if ad.deleted_at or ad.status == AdStatus.ARCHIVED:
            raise ValidationError("ابتدا تبلیغ را بازیابی کنید.")
        if ad.status == AdStatus.SENDING:
            raise ValidationError("تبلیغ در حال ارسال قابل ویرایش نیست.")
        return ad

    async def set_title(self, ad_id: int, title: str) -> None:
        if not title.strip() or len(title) > 200:
            raise ValidationError("عنوان باید بین ۱ تا ۲۰۰ نویسه باشد.")
        async with self.db.session() as s:
            (await self._editable(s, ad_id)).title = title.strip()

    async def add_message(self, ad_id: int, content: MessageContent) -> int:
        """Append a message. Album parts that arrive out of order are sorted by message id."""
        async with self._locks[ad_id], self.db.session() as s:
            ad = await self._editable(s, ad_id)
            if len(ad.messages) >= MAX_MESSAGES:
                raise ValidationError(f"حداکثر {MAX_MESSAGES} پیام مجاز است.")
            message = AdMessage(
                advertisement_id=ad_id, position=len(ad.messages),
                content_type=content.content_type, text=content.text, entities=content.entities,
                buttons=content.buttons, media_group_id=content.media_group_id,
                source_message_id=content.source_message_id, media=None)
            if content.media:
                data = {k: content.media.get(k)
                        for k in ("file_id", "file_unique_id", *MEDIA_FIELDS)}
                message.media = MessageMedia(**data)
            ad.messages.append(message)
            await s.flush()
            group = content.media_group_id
            if group and content.source_message_id:
                ordered = list(ad.messages)
                slots = [i for i, m in enumerate(ordered) if m.media_group_id == group]
                members = sorted((ordered[i] for i in slots),
                                 key=lambda m: m.source_message_id or 0)
                for slot, member in zip(slots, members):
                    ordered[slot] = member
                await _reposition(s, ordered)
            ad.updated_at = utcnow()
            return message.id

    async def remove_message(self, ad_id: int, message_id: int) -> None:
        async with self._locks[ad_id], self.db.session() as s:
            ad = await self._editable(s, ad_id)
            target = next((m for m in ad.messages if m.id == message_id), None)
            if target is None:
                raise NotFound()
            ad.messages.remove(target)
            await s.flush()
            await _reposition(s, sorted(ad.messages, key=lambda m: m.position))
            if not ad.messages:
                ad.status = AdStatus.DRAFT

    async def move_message(self, ad_id: int, message_id: int, delta: int) -> None:
        async with self._locks[ad_id], self.db.session() as s:
            ad = await self._editable(s, ad_id)
            ordered = sorted(ad.messages, key=lambda m: m.position)
            index = next((i for i, m in enumerate(ordered) if m.id == message_id), None)
            if index is None:
                raise NotFound()
            new = max(0, min(len(ordered) - 1, index + delta))
            ordered.insert(new, ordered.pop(index))
            await _reposition(s, ordered)

    async def set_generated(self, ad_id: int, texts: dict[int, str],
                            profile_id: int | None) -> None:
        """Store AI output beside the originals and wait for human approval."""
        async with self.db.session() as s:
            ad = await self._editable(s, ad_id)
            for message in ad.messages:
                if message.id in texts:
                    message.generated_text = texts[message.id]
            ad.language_profile_id = profile_id
            ad.status = AdStatus.PENDING_APPROVAL

    async def choose(self, ad_id: int, source: str) -> None:
        """Select 'original' or 'ai' text for every message."""
        if source not in {"original", "ai"}:
            raise ValidationError("انتخاب نامعتبر است.")
        async with self.db.session() as s:
            ad = await self._editable(s, ad_id)
            for message in ad.messages:
                if source == "ai" and message.generated_text is not None:
                    message.final_source = "ai"
                    message.final_text, message.final_entities = message.generated_text, None
                else:
                    message.final_source = "original"
                    message.final_text, message.final_entities = None, None

    async def set_manual(self, ad_id: int, message_id: int, text: str,
                         entities: list | None = None) -> None:
        async with self.db.session() as s:
            ad = await self._editable(s, ad_id)
            message = next((m for m in ad.messages if m.id == message_id), None)
            if message is None:
                raise NotFound()
            validate_text(message.content_type, text)
            message.final_source = "manual"
            message.final_text, message.final_entities = text, entities

    async def set_buttons(self, ad_id: int, message_id: int, buttons: list | None) -> None:
        async with self.db.session() as s:
            ad = await self._editable(s, ad_id)
            message = next((m for m in ad.messages if m.id == message_id), None)
            if message is None:
                raise NotFound()
            message.buttons = buttons

    async def mark_ready(self, actor_id: int, ad_id: int) -> None:
        async with self.db.session() as s:
            ad = await self._editable(s, ad_id)
            if not ad.messages:
                raise ValidationError("تبلیغ هیچ پیامی ندارد.")
            if ad.status != AdStatus.SCHEDULED:
                ad.status = AdStatus.READY
            await ActivityRepo(s).record(actor_id, "ad.ready", str(ad_id))

    async def _ensure_idle(self, session, ad_id: int) -> None:
        jobs = _JobRepo(session)
        if await jobs.count(BroadcastJob.advertisement_id == ad_id,
                            BroadcastJob.status.in_([JobStatus.PENDING, JobStatus.RUNNING])):
            raise ValidationError("این تبلیغ در حال ارسال است.")
        for task in await _TaskRepo(session).all(ScheduledTask.advertisement_id == ad_id,
                                                 ScheduledTask.status == TaskStatus.SCHEDULED):
            task.status = TaskStatus.CANCELLED

    async def archive(self, actor_id: int, ad_id: int) -> None:
        async with self.db.session() as s:
            ad = await AdRepo(s).require(ad_id)
            await self._ensure_idle(s, ad_id)
            if ad.status != AdStatus.ARCHIVED:
                ad.archived_from, ad.status = ad.status, AdStatus.ARCHIVED
            await ActivityRepo(s).record(actor_id, "ad.archive", str(ad_id))

    async def soft_delete(self, actor_id: int, ad_id: int) -> None:
        async with self.db.session() as s:
            ad = await AdRepo(s).require(ad_id)
            await self._ensure_idle(s, ad_id)
            ad.deleted_at = utcnow()
            await ActivityRepo(s).record(actor_id, "ad.delete", str(ad_id))

    async def restore(self, actor_id: int, ad_id: int) -> None:
        async with self.db.session() as s:
            ad = await AdRepo(s).require(ad_id)
            ad.deleted_at = None
            if ad.status == AdStatus.ARCHIVED:
                ad.status = ad.archived_from or AdStatus.DRAFT
                ad.archived_from = None
            if ad.status == AdStatus.SCHEDULED:  # its schedules were cancelled
                ad.status = AdStatus.READY
            await ActivityRepo(s).record(actor_id, "ad.restore", str(ad_id))

    @staticmethod
    def _serialize(message: AdMessage) -> dict:
        media = None
        if message.media:
            media = {k: getattr(message.media, k)
                     for k in ("file_id", "file_unique_id", *MEDIA_FIELDS)}
        return {"content_type": message.content_type, "text": message.effective_text,
                "entities": message.effective_entities, "buttons": message.buttons,
                "media_group_id": message.media_group_id, "media": media}

    async def _create_from(self, actor_id: int, title: str, payload: list[dict]) -> Advertisement:
        ad = await self.create(actor_id, title[:200])
        for item in payload:
            await self.add_message(ad.id, MessageContent(**item))
        return await self.get(ad.id)

    async def duplicate(self, actor_id: int, ad_id: int) -> Advertisement:
        source = await self.get(ad_id)
        return await self._create_from(actor_id, f"{source.title} (کپی)",
                                       [self._serialize(m) for m in source.messages])

    async def save_template(self, actor_id: int, ad_id: int) -> int:
        ad = await self.get(ad_id)
        async with self.db.session() as s:
            template = await TemplateRepo(s).add(AdTemplate(
                name=ad.title, created_by=actor_id,
                payload=[self._serialize(m) for m in ad.messages]))
        return template.id

    async def templates(self) -> list[AdTemplate]:
        async with self.db.session() as s:
            return await TemplateRepo(s).all(order=AdTemplate.id.desc(), limit=30)

    async def from_template(self, actor_id: int, template_id: int) -> Advertisement:
        async with self.db.session() as s:
            template = await TemplateRepo(s).require(template_id)
        return await self._create_from(actor_id, template.name, template.payload)
