"""Rotating, secret-masking logging with one file per category."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from core.security import mask_secrets

CATEGORIES = ("application", "telegram", "advertisement", "broadcast", "gemini",
              "language", "database", "scheduler", "security")


class MaskingFormatter(logging.Formatter):
    def __init__(self, fmt: str, secrets: tuple[str, ...]) -> None:
        super().__init__(fmt)
        self._secrets = secrets

    def format(self, record: logging.LogRecord) -> str:
        return mask_secrets(super().format(record), self._secrets)


def setup_logging(log_dir: Path, level: str, secrets: tuple[str, ...] = ()) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    formatter = MaskingFormatter("%(asctime)s %(levelname)s [%(name)s] %(message)s", secrets)

    def file_handler(name: str) -> RotatingFileHandler:
        handler = RotatingFileHandler(log_dir / f"{name}.log", maxBytes=2_000_000,
                                      backupCount=5, encoding="utf-8")
        handler.setFormatter(formatter)
        return handler

    root = logging.getLogger()
    root.setLevel(level.upper())
    root.handlers.clear()
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)
    root.addHandler(file_handler("all"))
    for category in CATEGORIES:
        logger = logging.getLogger(f"app.{category}")
        logger.handlers.clear()
        logger.addHandler(file_handler(category))
    aiogram_logger = logging.getLogger("aiogram")
    aiogram_logger.handlers.clear()
    aiogram_logger.addHandler(file_handler("telegram"))


def get_logger(category: str) -> logging.Logger:
    return logging.getLogger(f"app.{category}")
