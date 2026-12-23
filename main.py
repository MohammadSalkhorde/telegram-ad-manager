"""Entry point: python main.py"""
from __future__ import annotations

import asyncio
import sys

from aiogram import Bot
from aiogram.types import BotCommand

from bot.app import build_dispatcher
from bot.handlers.broadcasts import report_menu, report_text
from config import BASE_DIR, Settings
from container import Container
from core.logging import get_logger, setup_logging
from workers.broadcast_worker import BroadcastWorker
from workers.scheduler_worker import run_scheduler

log = get_logger("application")


def check_settings(settings: Settings) -> list[str]:
    problems = []
    if not settings.bot_token.get_secret_value():
        problems.append("BOT_TOKEN is missing")
    if not settings.owners:
        problems.append("OWNER_IDS is missing")
    if settings.gemini_api_keys.get_secret_value() and not settings.master_key.get_secret_value():
        problems.append("MASTER_KEY is required to store Gemini keys")
    return problems


async def run(settings: Settings) -> None:
    container = Container(settings)
    bot = Bot(settings.bot_token.get_secret_value())
    stop = asyncio.Event()
    tasks: list[asyncio.Task] = []
    try:
        await container.start()

        async def notify(job_id: int) -> None:
            report = await container.broadcasts.report(job_id)
            await bot.send_message(report["job"].created_by, report_text(report),
                                   reply_markup=report_menu(report), parse_mode=None)

        worker = BroadcastWorker(container.db, bot, settings.broadcast_concurrency, notify)
        dp = build_dispatcher(container)
        await bot.set_my_commands([BotCommand(command="menu", description="منوی اصلی"),
                                   BotCommand(command="cancel", description="انصراف")])
        tasks = [asyncio.create_task(worker.run(stop)),
                 asyncio.create_task(run_scheduler(container.schedules, stop))]
        log.info("bot started")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        stop.set()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await bot.session.close()
        await container.close()
        log.info("bot stopped")


def main() -> None:
    settings = Settings()
    setup_logging(BASE_DIR / "logs", settings.log_level, tuple(
        s.get_secret_value() for s in (settings.bot_token, settings.master_key)))
    if problems := check_settings(settings):
        sys.exit("Configuration error: " + "; ".join(problems) + " (see .env.example)")
    try:
        asyncio.run(run(settings))
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    main()
