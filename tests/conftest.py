"""Shared fixtures. No real Telegram or Gemini credentials are ever used."""
from __future__ import annotations

import json
import shutil

import pytest
from cryptography.fernet import Fernet

from config import Settings
from container import Container
from services.channel_service import ChatInfo
from services.media_service import MessageContent

OWNER, ADMIN, STRANGER = 111, 222, 999


class FakeGemini:
    """Returns queued results/exceptions; by default echoes the input items."""

    def __init__(self) -> None:
        self.queue: list = []
        self.calls: list[dict] = []

    async def generate(self, api_key, prompt, system, schema):
        self.calls.append({"key": api_key, "prompt": prompt, "system": system})
        if self.queue:
            item = self.queue.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        items = json.loads(prompt.rsplit("\n", 1)[1])
        return json.dumps({"items": [{"index": i["index"], "text": "✨ " + i["text"]}
                                     for i in items]})


class Member:
    def __init__(self, status="administrator", can_post_messages=True):
        self.status, self.can_post_messages = status, can_post_messages


def make_settings(path, **extra) -> Settings:
    values = dict(database_path=str(path), owner_ids=str(OWNER),
                  master_key=Fernet.generate_key().decode(), gemini_api_keys="")
    values.update(extra)
    return Settings(_env_file=None, **values)


@pytest.fixture(scope="session")
def migrated_db(tmp_path_factory):
    import asyncio

    path = tmp_path_factory.mktemp("template") / "template.db"

    async def build():
        c = Container(make_settings(path), FakeGemini())
        await c.db.migrate()
        async with c.db.engine.connect() as connection:
            await connection.exec_driver_sql("SELECT 1")
        await c.close()

    asyncio.run(build())
    return path


@pytest.fixture
async def c(tmp_path, migrated_db):
    path = tmp_path / "test.db"
    shutil.copy(migrated_db, path)
    container = Container(make_settings(path), FakeGemini())
    container.keys.sleep = _no_sleep
    await container.start()
    await container.admins.add(OWNER, ADMIN)
    yield container
    await container.close()


async def _no_sleep(_seconds):
    return None


async def add_channel(c, chat_id: int, **member):
    channel, _ = await c.channels.register(
        ChatInfo(chat_id, f"ch{chat_id}", None, "channel"), Member(**member), OWNER)
    return channel


def text(body="سلام https://example.com قیمت 1200", **extra) -> MessageContent:
    return MessageContent("text", body, **extra)


def photo(caption="عکس", group=None, message_id=None) -> MessageContent:
    return MessageContent("photo", caption, media_group_id=group, source_message_id=message_id,
                          media={"file_id": "F" + str(message_id), "file_unique_id": "U",
                                 "width": 10, "height": 20})


async def ready_ad(c, *contents):
    ad = await c.ads.create(OWNER, "تبلیغ")
    for content in contents or (text(),):
        await c.ads.add_message(ad.id, content)
    await c.ads.mark_ready(OWNER, ad.id)
    return await c.ads.get(ad.id)
