"""Generic repository helpers. A repository works inside the caller's transaction."""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import NotFound
from database.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class Repository(Generic[ModelT]):
    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, item_id: int) -> ModelT | None:
        return await self.session.get(self.model, item_id)

    async def require(self, item_id: int) -> ModelT:
        item = await self.get(item_id)
        if item is None:
            raise NotFound()
        return item

    async def add(self, item: ModelT) -> ModelT:
        self.session.add(item)
        await self.session.flush()
        return item

    async def one(self, *where: Any) -> ModelT | None:
        return await self.session.scalar(select(self.model).where(*where).limit(1))

    async def all(self, *where: Any, order: Any = None, limit: int | None = None) -> list[ModelT]:
        query = select(self.model).where(*where)
        query = query.order_by(order if order is not None else self.model.id)
        if limit:
            query = query.limit(limit)
        return list(await self.session.scalars(query))

    async def count(self, *where: Any) -> int:
        query = select(func.count()).select_from(self.model).where(*where)
        return int(await self.session.scalar(query) or 0)

    async def page(self, query: Select, page: int, size: int) -> tuple[list[ModelT], int]:
        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        rows = await self.session.scalars(query.limit(size).offset(max(page, 0) * size))
        return list(rows), int(total or 0)
