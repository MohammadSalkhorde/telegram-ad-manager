"""Dispatcher wiring and global error handling."""
from __future__ import annotations

from aiogram import Dispatcher, Router
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, ErrorEvent

from bot.handlers import (achomi, administrators, advertisements, broadcasts, channels, forms,
                          gemini, reports, scheduling, start)
from bot.middlewares.auth import AuthMiddleware
from bot.states.storage import SQLiteStorage
from container import Container
from core.exceptions import AppError
from core.logging import get_logger

log = get_logger("application")
fallback = Router(name="fallback")


@fallback.callback_query()
async def expired(callback: CallbackQuery) -> None:
    await callback.answer("این دکمه منقضی شده است. /menu را بزنید.", show_alert=True)


@fallback.message()
async def unknown(message) -> None:
    await message.answer("برای شروع /menu را بزنید.")


async def on_error(event: ErrorEvent) -> None:
    exception = event.exception
    if isinstance(exception, AppError):
        text = f"⚠️ {exception}"
    else:
        log.error("unhandled error update=%s", event.update.update_id, exc_info=exception)
        text = f"⚠️ خطای غیرمنتظره رخ داد. کد پیگیری: {event.update.update_id}"
    source = event.update.callback_query or event.update.message
    if source is None:
        return
    try:
        if isinstance(source, CallbackQuery):
            await source.answer()
            if source.message:
                await source.message.answer(text, parse_mode=None)
        else:
            await source.answer(text, parse_mode=None)
    except TelegramAPIError:
        log.warning("could not report error to user", exc_info=True)


def build_dispatcher(container: Container) -> Dispatcher:
    dp = Dispatcher(storage=SQLiteStorage(container.db),
                    events_isolation=SimpleEventIsolation())  # one update per user at a time
    dp["c"] = container
    dp.errors.register(on_error)

    admin_router = Router(name="admin")
    admin_router.message.outer_middleware(AuthMiddleware())
    admin_router.callback_query.outer_middleware(AuthMiddleware())
    # start first so /cancel always works; forms before generic state handlers
    admin_router.include_routers(
        start.router, forms.router, advertisements.router, broadcasts.router, scheduling.router,
        channels.router, administrators.router, gemini.router, achomi.router, reports.router,
        fallback)
    dp.include_routers(channels.membership_router, admin_router)
    return dp
