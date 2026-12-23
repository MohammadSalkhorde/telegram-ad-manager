"""Polls the database for due schedules (no in-memory timers to lose)."""
from __future__ import annotations

import asyncio

from core.logging import get_logger
from services.scheduling_service import SchedulingService

log = get_logger("scheduler")


async def run_scheduler(service: SchedulingService, stop: asyncio.Event,
                        interval: float = 10.0) -> None:
    while not stop.is_set():
        try:
            await service.execute_due()
        except Exception:
            log.exception("scheduler loop error")
        try:
            await asyncio.wait_for(stop.wait(), interval)
        except TimeoutError:
            pass
