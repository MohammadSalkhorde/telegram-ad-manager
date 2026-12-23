"""Channel registration, permissions and listing."""
from __future__ import annotations

from dataclasses import dataclass

from core.constants import PAGE_SIZE
from core.logging import get_logger
from database.base import utcnow
from database.models import BroadcastJob, BroadcastTarget, Channel
from database.repositories.repos import ActivityRepo, AdminRepo, ChannelRepo
from database.session import Database
from sqlalchemy import select

log = get_logger("telegram")
ADMIN_STATUSES = {"administrator", "creator"}
GONE_STATUSES = {"left", "kicked"}


@dataclass(frozen=True)
class ChatInfo:
    chat_id: int
    title: str
    username: str | None
    chat_type: str


def permissions(member, chat_type: str) -> tuple[bool, bool]:
    """Return (is_admin, can_post) for a ChatMember object."""
    is_admin = member.status in ADMIN_STATUSES
    if not is_admin:
        return False, False
    if chat_type == "channel":
        return True, member.status == "creator" or bool(getattr(member, "can_post_messages", False))
    return True, True


class ChannelService:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def register(self, chat: ChatInfo, member, actor_id: int) -> tuple[Channel, bool]:
        """Create or update a channel from a membership update. Returns (channel, is_new)."""
        is_admin, can_post = permissions(member, chat.chat_type)
        async with self.db.session() as s:
            repo = ChannelRepo(s)
            actor = await AdminRepo(s).by_telegram_id(actor_id)
            trusted = actor is not None and actor.is_active
            channel = await repo.by_chat_id(chat.chat_id)
            is_new = channel is None
            if channel is None:
                channel = await repo.add(Channel(chat_id=chat.chat_id, is_active=trusted))
            was_gone = channel.member_status in GONE_STATUSES
            channel.title, channel.username = chat.title, chat.username
            channel.chat_type = chat.chat_type
            channel.member_status = member.status
            channel.is_admin, channel.can_post = is_admin, can_post
            channel.last_checked_at = utcnow()
            if member.status in GONE_STATUSES:
                channel.is_active = False
            elif was_gone:
                channel.is_active = trusted
            if can_post:
                channel.last_error = None
            await ActivityRepo(s).record(actor_id, "channel.update",
                                         f"{chat.chat_id} {member.status} post={can_post}")
        log.info("channel %s status=%s can_post=%s active=%s", chat.chat_id, member.status,
                 can_post, channel.is_active)
        return channel, is_new

    async def get(self, channel_id: int) -> Channel:
        async with self.db.session() as s:
            return await ChannelRepo(s).require(channel_id)

    async def search(self, page: int = 0, query: str = "", failed: bool = False):
        async with self.db.session() as s:
            return await ChannelRepo(s).search(page, PAGE_SIZE, query, failed)

    async def eligible(self) -> list[Channel]:
        async with self.db.session() as s:
            return await ChannelRepo(s).eligible()

    async def set_active(self, actor_id: int, channel_id: int, active: bool) -> None:
        async with self.db.session() as s:
            channel = await ChannelRepo(s).require(channel_id)
            channel.is_active = active
            await ActivityRepo(s).record(actor_id, "channel.active", f"{channel.chat_id} {active}")

    async def mark_unavailable(self, channel_id: int, error: str) -> None:
        async with self.db.session() as s:
            channel = await ChannelRepo(s).require(channel_id)
            channel.can_post = False
            channel.last_error = error[:512]

    async def history(self, channel_id: int, limit: int = 10):
        async with self.db.session() as s:
            rows = await s.execute(
                select(BroadcastTarget, BroadcastJob)
                .join(BroadcastJob, BroadcastJob.id == BroadcastTarget.job_id)
                .where(BroadcastTarget.channel_id == channel_id)
                .order_by(BroadcastTarget.id.desc()).limit(limit))
            return [(target, job) for target, job in rows]

    async def refresh(self, bot, channel_id: int, actor_id: int) -> Channel:
        """Re-read chat info and the bot's rights from Telegram (no open transaction)."""
        channel = await self.get(channel_id)
        return (await self.register_by_id(bot, channel.chat_id, actor_id))[0]

    async def register_by_id(self, bot, chat_id: int | str, actor_id: int) -> tuple[Channel, bool]:
        chat = await bot.get_chat(chat_id)
        member = await bot.get_chat_member(chat.id, bot.id)
        info = ChatInfo(chat.id, chat.title or str(chat.id), chat.username, str(chat.type))
        return await self.register(info, member, actor_id)
