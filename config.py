"""Application configuration loaded from the environment / .env file."""
from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_file_encoding="utf-8",
                                      extra="ignore")

    bot_token: SecretStr = SecretStr("")
    owner_ids: str = ""
    master_key: SecretStr = SecretStr("")
    gemini_api_keys: SecretStr = SecretStr("")
    ai_enabled: bool = True
    gemini_model: str = "gemini-flash-latest"
    database_path: str = "storage/bot.db"
    timezone: str = "Asia/Tehran"
    log_level: str = "INFO"
    broadcast_concurrency: int = 3
    schedule_grace_hours: int = 24

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        ZoneInfo(value)
        return value

    @field_validator("owner_ids")
    @classmethod
    def _valid_owners(cls, value: str) -> str:
        for part in value.split(","):
            if part.strip() and not part.strip().isdigit():
                raise ValueError("OWNER_IDS must be comma separated numeric IDs")
        return value

    @property
    def owners(self) -> list[int]:
        return [int(p) for p in self.owner_ids.split(",") if p.strip()]

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def db_file(self) -> Path:
        path = Path(self.database_path)
        return path if path.is_absolute() else BASE_DIR / path
