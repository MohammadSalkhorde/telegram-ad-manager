"""FSM storage in SQLite so unfinished dialogs survive restarts."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StorageKey

from database.base import utcnow
from database.models import FsmRecord
from database.session import Database

EXPIRY = timedelta(hours=24)


class SQLiteStorage(BaseStorage):
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def _key(key: StorageKey) -> str:
        return f"{key.bot_id}:{key.chat_id}:{key.user_id}:{key.destiny}"

    async def _read(self, key: StorageKey) -> FsmRecord | None:
        async with self.db.session() as s:
            record = await s.get(FsmRecord, self._key(key))
            if record and utcnow() - record.updated_at > EXPIRY:
                await s.delete(record)
                return None
        return record

    async def _write(self, key: StorageKey, **values: Any) -> None:
        async with self.db.session() as s:
            record = await s.get(FsmRecord, self._key(key))
            if record is None:
                record = FsmRecord(key=self._key(key), data={})
                s.add(record)
            for name, value in values.items():
                setattr(record, name, value)

    async def set_state(self, key: StorageKey, state: str | State | None = None) -> None:
        await self._write(key, state=state.state if isinstance(state, State) else state)

    async def get_state(self, key: StorageKey) -> str | None:
        record = await self._read(key)
        return record.state if record else None

    async def set_data(self, key: StorageKey, data: dict[str, Any]) -> None:
        await self._write(key, data=dict(data))

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        record = await self._read(key)
        return dict(record.data or {}) if record else {}

    async def close(self) -> None:
        pass
