from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from aiogram.exceptions import (TelegramForbiddenError, TelegramNetworkError,
                                TelegramRetryAfter)
from aiogram.methods import SendMessage
from sqlalchemy import select

from core.constants import AdStatus
from core.exceptions import DuplicateCampaign, ValidationError
from database.base import utcnow
from database.models import BroadcastTarget, MessageDelivery, ScheduledTask
from integrations.telegram.sender import build_payload, split_units
from services.scheduling_service import jalali_to_gregorian, parse_local, to_local
from tests.conftest import OWNER, add_channel, photo, ready_ad, text
from workers.broadcast_worker import BroadcastWorker

METHOD = SendMessage(chat_id=1, text="x")


class FakeBot:
    def __init__(self):
        self.sent, self.fail, self.counter = [], {}, 0

    async def _send(self, chat_id, label):
        queue = self.fail.get((chat_id, label))
        if queue:
            raise queue.pop(0)
        self.counter += 1
        self.sent.append((chat_id, label))
        return SimpleNamespace(message_id=self.counter)

    async def send_message(self, chat_id, body, **_):
        return await self._send(chat_id, body)

    async def send_photo(self, chat_id, file_id, **_):
        return await self._send(chat_id, file_id)

    async def send_media_group(self, chat_id, media):
        return [await self._send(chat_id, m.media) for m in media]


def worker(c, bot):
    return BroadcastWorker(c.db, bot, concurrency=5, message_delay=0)


async def setup(c, *contents, channels=2):
    ids = [(await add_channel(c, -100 - i)).id for i in range(channels)]
    ad = await ready_ad(c, *(contents or (text("one"), text("two"))))
    return ad, ids


async def rows(c, model):
    async with c.db.session() as s:
        return list(await s.scalars(select(model).order_by(model.id)))


async def test_job_delivers_everything_once(c):
    ad, ids = await setup(c)
    job = await c.broadcasts.create(OWNER, ad.id)
    bot = FakeBot()
    w = worker(c, bot)
    await w.run_once()
    await w.run_once()
    assert len(bot.sent) == 4 and [b for ch, b in bot.sent if ch == -100] == ["one", "two"]
    assert (await c.broadcasts.get(job)).status == "completed"
    assert all(d.telegram_message_id for d in await rows(c, MessageDelivery))
    assert (await c.channels.get(ids[0])).success_count == 1
    assert (await c.ads.get(ad.id)).status == AdStatus.COMPLETED


async def test_duplicate_campaigns_prevented(c):
    ad, _ = await setup(c)
    await c.broadcasts.create(OWNER, ad.id, dedupe_key="t1")
    with pytest.raises(DuplicateCampaign):
        await c.broadcasts.create(OWNER, ad.id)


async def test_partial_failure_and_retry_never_resends_confirmed(c):
    ad, ids = await setup(c)
    job = await c.broadcasts.create(OWNER, ad.id)
    bot = FakeBot()
    bot.fail[(-100, "two")] = [TelegramForbiddenError(METHOD, "bot was kicked")]
    await worker(c, bot).run_once()
    assert (await c.broadcasts.get(job)).status == "partially_completed"
    assert sorted(t.status for t in await rows(c, BroadcastTarget)) == ["partial", "success"]
    assert not (await c.channels.get(ids[0])).can_post
    await add_channel(c, -100)
    await c.broadcasts.retry_failed(OWNER, job)
    bot.sent.clear()
    await worker(c, bot).run_once()
    assert bot.sent == [(-100, "two")]
    assert (await c.broadcasts.get(job)).status == "completed"


async def test_retry_after_is_respected(c):
    ad, _ = await setup(c, text("one"), channels=1)
    job = await c.broadcasts.create(OWNER, ad.id)
    bot = FakeBot()
    bot.fail[(-100, "one")] = [TelegramRetryAfter(METHOD, "flood", retry_after=30)]
    w = worker(c, bot)
    await w.run_once()
    target = (await rows(c, BroadcastTarget))[0]
    assert target.status == "pending" and target.next_attempt_at > utcnow()
    assert await w.run_once() == 0 and not bot.sent
    w._pause_until = utcnow()
    async with c.db.session() as s:
        (await s.get(BroadcastTarget, target.id)).next_attempt_at = utcnow()
    await w.run_once()
    assert len(bot.sent) == 1 and (await c.broadcasts.get(job)).status == "completed"


async def test_network_error_is_ambiguous_and_not_auto_resent(c):
    ad, _ = await setup(c, text("one"), channels=1)
    job = await c.broadcasts.create(OWNER, ad.id)
    bot = FakeBot()
    bot.fail[(-100, "one")] = [TelegramNetworkError(METHOD, "timeout")]
    w = worker(c, bot)
    await w.run_once()
    await w.run_once()
    assert not bot.sent and (await rows(c, BroadcastTarget))[0].status == "ambiguous"
    with pytest.raises(ValidationError):
        await c.broadcasts.retry_failed(OWNER, job)
    await c.broadcasts.retry_failed(OWNER, job, include_ambiguous=True)
    await w.run_once()
    assert len(bot.sent) == 1


async def test_restart_recovery(c):
    ad, _ = await setup(c)
    await c.broadcasts.create(OWNER, ad.id)
    w = worker(c, FakeBot())
    claimed = await w._claim()  # crash after claiming
    async with c.db.session() as s:
        row = await s.scalar(select(MessageDelivery).where(
            MessageDelivery.target_id == claimed[0], MessageDelivery.position == 0))
        row.status = "sending"  # crashed in the middle of this send
    bot = FakeBot()
    restarted = worker(c, bot)
    await restarted.recover()
    await restarted.run_once()
    assert sorted(t.status for t in await rows(c, BroadcastTarget)) == ["ambiguous", "success"]
    assert [ch for ch, _ in bot.sent] == [-101, -101]


async def test_cancellation_and_channel_selection(c):
    ad, ids = await setup(c)
    job = await c.broadcasts.create(OWNER, ad.id, [ids[1]])
    assert len(await rows(c, BroadcastTarget)) == 1
    await c.broadcasts.cancel(OWNER, job)
    bot = FakeBot()
    await worker(c, bot).run_once()
    assert not bot.sent and (await c.ads.get(ad.id)).status == AdStatus.READY


async def test_albums_and_mixed_content(c):
    ad, _ = await setup(c, photo("a", "g", 1), photo("b", "g", 2), text("t"),
                        photo("c", None, 3), channels=1)
    assert [len(u) for u in split_units(build_payload(ad.messages))] == [2, 1, 1]
    await c.broadcasts.create(OWNER, ad.id)
    bot = FakeBot()
    await worker(c, bot).run_once()
    assert [label for _, label in bot.sent] == ["F1", "F2", "t", "F3"]


def test_timezone_and_jalali():
    tz = ZoneInfo("Asia/Tehran")
    assert parse_local("2027-01-05 18:30", tz) == datetime(2027, 1, 5, 15, 0)
    assert jalali_to_gregorian(1405, 1, 1).isoformat() == "2026-03-21"
    assert jalali_to_gregorian(1403, 12, 30).isoformat() == "2025-03-20"
    assert to_local(parse_local("۱۴۰۵/۱۰/۱۵ ۱۸:۳۰", tz), tz) == "2027-01-05 18:30"
    with pytest.raises(ValidationError):
        parse_local("tomorrow", tz)


async def test_schedule_runs_exactly_once_after_restart(c):
    ad, _ = await setup(c)
    when = utcnow() + timedelta(hours=1)
    task = await c.schedules.schedule(OWNER, ad.id, when)
    with pytest.raises(DuplicateCampaign):
        await c.schedules.schedule(OWNER, ad.id, when)
    assert await c.schedules.execute_due() == []
    later = when + timedelta(minutes=5)
    assert len(await c.schedules.execute_due(later)) == 1
    assert await c.schedules.execute_due(later) == []
    assert (await c.schedules.get(task)).status == "done"


async def test_cancel_reschedule_and_missed(c):
    ad, _ = await setup(c)
    task = await c.schedules.schedule(OWNER, ad.id, utcnow() + timedelta(hours=1))
    await c.schedules.reschedule(OWNER, task, utcnow() + timedelta(hours=2))
    await c.schedules.cancel(OWNER, task)
    assert (await c.ads.get(ad.id)).status == AdStatus.READY
    assert await c.schedules.execute_due(utcnow() + timedelta(hours=3)) == []
    missed = await c.schedules.schedule(OWNER, ad.id, utcnow() + timedelta(hours=1))
    assert await c.schedules.execute_due(utcnow() + timedelta(days=5)) == []
    assert (await c.schedules.get(missed)).status == "failed"
    with pytest.raises(ValidationError):
        await c.schedules.schedule(OWNER, ad.id, utcnow() - timedelta(minutes=1))
    assert len(await rows(c, ScheduledTask)) == 2
