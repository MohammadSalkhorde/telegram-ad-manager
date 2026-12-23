"""Concrete repositories."""
from __future__ import annotations

from sqlalchemy import or_, select

from core.constants import AdStatus
from database.models import (ActivityLog, Admin, Advertisement, AdTemplate, Channel, GeminiKey,
                             SystemSetting)
from database.repositories.base import Repository


def like(column, query: str):
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return column.ilike(f"%{escaped}%", escape="\\")


class AdminRepo(Repository[Admin]):
    model = Admin

    async def by_telegram_id(self, telegram_id: int) -> Admin | None:
        return await self.one(Admin.telegram_id == telegram_id)


class ChannelRepo(Repository[Channel]):
    model = Channel

    async def by_chat_id(self, chat_id: int) -> Channel | None:
        return await self.one(Channel.chat_id == chat_id)

    async def eligible(self) -> list[Channel]:
        return await self.all(Channel.is_active, Channel.is_admin, Channel.can_post,
                              order=Channel.title)

    async def search(self, page: int, size: int, query: str = "", failed: bool = False):
        stmt = select(Channel).order_by(Channel.title, Channel.id)
        if query:
            stmt = stmt.where(or_(like(Channel.title, query), like(Channel.username, query)))
        if failed:
            stmt = stmt.where(or_(~Channel.can_post, Channel.last_error.is_not(None)))
        return await self.page(stmt, page, size)


class AdRepo(Repository[Advertisement]):
    model = Advertisement

    async def search(self, page: int, size: int, statuses: list[str] | None = None,
                     query: str = "", deleted: bool = False):
        stmt = select(Advertisement).order_by(Advertisement.id.desc())
        stmt = stmt.where(Advertisement.deleted_at.is_not(None) if deleted
                          else Advertisement.deleted_at.is_(None))
        if statuses:
            stmt = stmt.where(Advertisement.status.in_(statuses))
        elif not deleted and not query:
            stmt = stmt.where(Advertisement.status != AdStatus.ARCHIVED)
        if query:
            stmt = stmt.where(like(Advertisement.title, query))
        return await self.page(stmt, page, size)


class TemplateRepo(Repository[AdTemplate]):
    model = AdTemplate


class KeyRepo(Repository[GeminiKey]):
    model = GeminiKey


class ActivityRepo(Repository[ActivityLog]):
    model = ActivityLog

    async def record(self, actor_id: int | None, action: str, details: str = "") -> None:
        await self.add(ActivityLog(actor_id=actor_id, action=action, details=details[:2000]))


class SettingRepo(Repository[SystemSetting]):
    model = SystemSetting

    async def read(self, key: str, default: str = "") -> str:
        item = await self.session.get(SystemSetting, key)
        return item.value if item else default

    async def write(self, key: str, value: str) -> None:
        item = await self.session.get(SystemSetting, key)
        if item:
            item.value = value
        else:
            await self.add(SystemSetting(key=key, value=value))
