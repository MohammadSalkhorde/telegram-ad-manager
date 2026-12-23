"""Statistics computed only from database records."""
from __future__ import annotations

from sqlalchemy import Integer, cast, func, select

from database.models import (AIRequest, Advertisement, BroadcastJob, BroadcastTarget, Channel,
                             DictionaryEntry, GeminiKey, LanguageConversation,
                             LanguageCorrection, LanguageFeedback, LanguageSample,
                             LanguageTestCase)
from database.session import Database


class ReportingService:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def _count(self, s, model, *where) -> int:
        return int(await s.scalar(select(func.count()).select_from(model).where(*where)) or 0)

    async def _grouped(self, s, column, *where) -> dict:
        rows = await s.execute(select(column, func.count()).where(*where).group_by(column))
        return {str(k): v for k, v in rows}

    async def advertisements(self) -> dict:
        async with self.db.session() as s:
            data = await self._grouped(s, Advertisement.status, Advertisement.deleted_at.is_(None))
        return {"total": sum(data.values()), **data}

    async def channels(self) -> dict:
        async with self.db.session() as s:
            return {
                "total": await self._count(s, Channel),
                "active": await self._count(s, Channel, Channel.is_active),
                "inactive": await self._count(s, Channel, ~Channel.is_active),
                "no_permission": await self._count(s, Channel, ~Channel.can_post),
                "successful_deliveries": int(await s.scalar(
                    select(func.coalesce(func.sum(Channel.success_count), 0))) or 0)}

    async def broadcasts(self) -> dict:
        async with self.db.session() as s:
            targets = await self._grouped(s, BroadcastTarget.status)
            seconds = await s.scalar(select(func.avg(
                (func.julianday(BroadcastTarget.finished_at)
                 - func.julianday(BroadcastTarget.started_at)) * 86400.0))
                .where(BroadcastTarget.status == "success"))
            return {"campaigns": await self._count(s, BroadcastJob), "targets": targets,
                    "avg_seconds": round(seconds, 1) if seconds is not None else None}

    async def gemini(self) -> dict:
        async with self.db.session() as s:
            keys = (await s.execute(
                select(GeminiKey.name, func.count(AIRequest.id),
                       func.coalesce(func.sum(cast(AIRequest.success, Integer)), 0))
                .outerjoin(AIRequest, AIRequest.key_id == GeminiKey.id)
                .group_by(GeminiKey.id))).all()
            return {
                "requests": await self._count(s, AIRequest),
                "success": await self._count(s, AIRequest, AIRequest.success),
                "failed": await self._count(s, AIRequest, ~AIRequest.success),
                "quota_errors": await self._count(
                    s, AIRequest, AIRequest.error_type.in_(["rate_limit", "quota_exhausted"])),
                "failovers": await self._count(s, AIRequest, AIRequest.failover),
                "keys": [tuple(k) for k in keys]}

    async def learning(self) -> dict:
        async with self.db.session() as s:
            approved = lambda m: (m.status == "approved", m.deleted_at.is_(None))  # noqa: E731
            data = {
                "samples": await self._count(s, LanguageSample, *approved(LanguageSample)),
                "words": await self._count(s, DictionaryEntry, *approved(DictionaryEntry)),
                "corrections": await self._count(s, LanguageCorrection,
                                                 *approved(LanguageCorrection)),
                "conversations": await self._count(s, LanguageConversation,
                                                   *approved(LanguageConversation)),
                "test_cases": await self._count(s, LanguageTestCase, LanguageTestCase.is_active),
                "feedback": await self._count(s, LanguageFeedback),
                "ratings": await self._grouped(s, LanguageFeedback.rating),
                "monthly": []}
            month = func.strftime("%Y-%m", LanguageFeedback.created_at)
            rows = await s.execute(select(
                month, func.count(), func.sum(cast(
                    LanguageFeedback.rating.in_(["correct", "mostly_correct"]), Integer)))
                .group_by(month).order_by(month.desc()).limit(6))
            data["monthly"] = [tuple(r) for r in rows]
        return data
