"""Drive the real dispatcher with synthetic updates and a fake Telegram transport."""
from __future__ import annotations

import itertools
import logging
import re
from collections import Counter
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import (AnswerCallbackQuery, DeleteMessage, EditMessageText, GetMe, GetChat, GetChatMember,
                             SendMediaGroup)
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from bot.app import build_dispatcher, fallback
from bot.handlers import (achomi, administrators, advertisements, broadcasts, channels, forms,
                          gemini, reports, scheduling, start)
from tests.conftest import ADMIN, OWNER, STRANGER, Member, add_channel

_ids = itertools.count(1000)


@pytest.fixture(autouse=True)
def detached_routers():
    """Routers are module singletons; detach them so each test can build a dispatcher."""
    modules = (start, forms, advertisements, broadcasts, scheduling, channels, administrators,
               gemini, achomi, reports)
    for router in [m.router for m in modules] + [channels.membership_router, fallback]:
        router._parent_router = None


def make_message(user_id, text=None, **extra):
    return Message(message_id=next(_ids), date=datetime.now(UTC),
                   chat=Chat(id=user_id, type="private"),
                   from_user=User(id=user_id, is_bot=False, first_name="u"), text=text, **extra)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.requests = []

    async def make_request(self, bot, method, timeout=None):
        self.requests.append(method)
        if isinstance(method, (AnswerCallbackQuery, DeleteMessage)):
            return True
        if isinstance(method, GetMe):
            return User(id=42, is_bot=True, first_name="bot")
        chat_id = getattr(method, "chat_id", OWNER)
        if isinstance(method, GetChat):
            return SimpleNamespace(id=int(chat_id), title="ch", username=None, type="channel")
        if isinstance(method, GetChatMember):
            return Member()
        if isinstance(method, SendMediaGroup):
            return [make_message(chat_id).as_(bot) for _ in method.media]
        return make_message(chat_id, "ok").as_(bot)

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        yield b""


class App:
    def __init__(self, c):
        self.c = c
        self.session = FakeSession()
        self.bot = Bot("42:" + "a" * 35, session=self.session)
        self.dp = build_dispatcher(c)

    async def text(self, text, user=OWNER):
        return await self._feed(Update(update_id=next(_ids), message=make_message(user, text)))

    async def press(self, data, user=OWNER):
        query = CallbackQuery(id=str(next(_ids)), chat_instance="x", data=data,
                              from_user=User(id=user, is_bot=False, first_name="u"),
                              message=make_message(user, "menu"))
        return await self._feed(Update(update_id=next(_ids), callback_query=query))

    async def _feed(self, update):
        start = len(self.session.requests)
        await self.dp.feed_update(self.bot, update)
        return self.session.requests[start:]


def said(requests) -> str:
    return "\n".join(getattr(r, "text", None) or "" for r in requests)


def buttons(requests) -> set[str]:
    found = set()
    for r in requests:
        markup = getattr(r, "reply_markup", None)
        for row in getattr(markup, "inline_keyboard", []) or []:
            found |= {b.callback_data for b in row if b.callback_data}
    return found


async def test_authorization_at_the_interface(c):
    app = App(c)
    assert "دسترسی ندارید" in said(await app.text("/start", STRANGER))
    admin_menu = buttons(await app.text("/start", ADMIN))
    assert "ad:new" in admin_menu and "adm:list" not in admin_menu
    for data in ("adm:list", "ai:menu", "lang:menu", "lang:export", "sys:backup", "rep:gemini"):
        assert "اجازه" in said(await app.press(data, ADMIN)), data
    assert "adm:list" in buttons(await app.text("/start"))


async def test_create_publish_and_teach(c):
    app = App(c)
    await add_channel(c, -100)
    await app.press("ad:new")
    await app.text("عنوان")
    assert "ثبت شد" in said(await app.text("متن تبلیغ"))
    ad = (await c.ads.search())[0][0]
    await app.press(f"ad:done:{ad.id}")
    await app.press(f"ad:preview:{ad.id}")
    await app.press(f"ad:ready:{ad.id}")
    assert "pub:next" in buttons(await app.press(f"pub:start:{ad.id}"))
    await app.press("pub:next")
    assert "کمپین" in said(await app.press("pub:confirm"))
    assert len(await c.broadcasts.recent()) == 1
    assert "منقضی" in said(await app.press("pub:confirm")) or len(await c.broadcasts.recent()) == 1

    await app.press("lang:add:word")
    for value in ("w1", "معنی", "-", "-", "-", "-", "-", "-", "a،b", "-"):
        await app.text(value)
    word = (await c.knowledge.list("word", "approved"))[0][0]
    assert word.alt_spellings == ["a", "b"]

    await app.press("lang:correct:new")
    for value in ("x bad y", "bad", "good", "-"):
        await app.text(value)
    await app.press("lang:savecorr")
    assert (await c.knowledge.list("correction", "approved"))[1] == 1


async def test_ai_flow_feedback_and_secret_deletion(c):
    app = App(c)
    await app.press("ai:add")
    await app.text("main")
    requests = await app.text("z" * 30)
    assert any(isinstance(r, DeleteMessage) for r in requests)
    await app.text("-")
    assert (await c.keys.list())[0].name == "main"

    ad = await c.ads.create(OWNER, "t")
    from services.media_service import MessageContent
    await c.ads.add_message(ad.id, MessageContent("text", "سلام"))
    profile = await c.profiles.by_code("achomi_bastaki")
    out = await app.press(f"ad:gen:{ad.id}:{profile.id}")
    assert "✨ سلام" in said(out)
    await app.press("fb:rate:needs_editing")
    await app.press("fb:edit:0")
    await app.text("متن درست")
    assert (await c.knowledge.list("sample", "approved"))[1] == 1
    await app.press(f"ad:use:{ad.id}:ai")
    assert (await c.ads.get(ad.id)).status == "ready"


async def test_every_reachable_button_is_handled(c, caplog):
    """Crawl the menus and press each button once."""
    app = App(c)
    await add_channel(c, -100)
    ad = await c.ads.create(OWNER, "t")
    from services.media_service import MessageContent
    await c.ads.add_message(ad.id, MessageContent("text", "سلام"))
    await c.ads.mark_ready(OWNER, ad.id)
    await c.schedules.schedule(OWNER, ad.id, datetime.now(UTC).replace(tzinfo=None, year=2099))
    await c.keys.add(OWNER, "k", "z" * 30)
    await c.knowledge.add("word", OWNER, {"word": "w", "persian": "p", "dialect": "bastaki"})

    queue = sorted(buttons(await app.text("/start")))
    seen: set[str] = set()
    per_kind: Counter = Counter()
    with caplog.at_level(logging.ERROR):
        while queue and len(seen) < 3000:
            data = queue.pop(0)
            if data in seen:
                continue
            seen.add(data)
            kind = re.sub(r"\d+", "#", data)
            if per_kind[kind] >= 3:
                continue
            per_kind[kind] += 1
            requests = await app.press(data)
            assert "منقضی" not in said(requests) or data.startswith("pub:"), data
            assert "داده‌ی دکمه" not in said(requests), data
            queue += sorted(buttons(requests) - seen)
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert not errors, errors[0].exc_text or errors[0].getMessage()
    assert not queue, "crawl did not finish"
    assert len(per_kind) > 100
    print("button kinds:", len(per_kind), "presses:", sum(per_kind.values()))
