"""Async engine, short transactions, migrations and backups."""
from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import BASE_DIR
from core.logging import get_logger

log = get_logger("database")


class Database:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{self.path.as_posix()}")
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.has_fts = False

        @event.listens_for(self.engine.sync_engine, "connect")
        def _connect(connection, _record) -> None:
            connection.isolation_level = None  # we emit BEGIN ourselves
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.close()

        @event.listens_for(self.engine.sync_engine, "begin")
        def _begin(connection) -> None:
            connection.exec_driver_sql("BEGIN IMMEDIATE")

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """One transaction: committed on success, rolled back on error."""
        async with self._sessions() as session, session.begin():
            yield session

    async def migrate(self) -> None:
        def upgrade() -> None:
            cfg = Config(str(BASE_DIR / "alembic.ini"))
            cfg.set_main_option("script_location", str(BASE_DIR / "database" / "migrations"))
            cfg.attributes["db_path"] = str(self.path)
            command.upgrade(cfg, "head")

        await asyncio.to_thread(upgrade)
        async with self.session() as s:
            row = await s.execute(text(
                "SELECT name FROM sqlite_master WHERE name='knowledge_fts'"))
            self.has_fts = row.first() is not None
        log.info("database ready (fts5=%s)", self.has_fts)

    async def backup(self, directory: Path) -> Path:
        from database.base import utcnow

        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"backup-{utcnow():%Y%m%d-%H%M%S-%f}.db"

        def copy() -> None:
            source = sqlite3.connect(self.path)
            destination = sqlite3.connect(target)
            try:
                with destination:
                    source.backup(destination)
            finally:
                destination.close()
                source.close()

        await asyncio.to_thread(copy)
        log.info("backup written: %s", target.name)
        return target

    async def dispose(self) -> None:
        await self.engine.dispose()
