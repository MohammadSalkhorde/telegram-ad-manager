"""Composition root: builds and wires every service once."""
from __future__ import annotations

from config import Settings
from core.security import SecretBox
from database.repositories.repos import SettingRepo
from database.session import Database
from integrations.gemini.client import GeminiClient, GenerativeClient
from integrations.gemini.formatter import Formatter
from integrations.gemini.key_manager import GeminiKeyManager
from language.correction_service import CorrectionService
from language.engine import LanguageEngine
from language.evaluation import EvaluationService
from language.feedback_service import FeedbackService
from language.profiles import ProfileService
from language.retrieval import Retriever
from language.vocabulary import KnowledgeService
from services.admin_service import AdminService
from services.advertisement_service import AdvertisementService
from services.broadcast_service import BroadcastService
from services.channel_service import ChannelService
from services.reporting_service import ReportingService
from services.scheduling_service import SchedulingService


class Container:
    def __init__(self, settings: Settings, client: GenerativeClient | None = None) -> None:
        self.settings = settings
        self.db = Database(settings.db_file)
        self.box = SecretBox(settings.master_key.get_secret_value())
        self.admins = AdminService(self.db, settings.owners)
        self.channels = ChannelService(self.db)
        self.ads = AdvertisementService(self.db)
        self.broadcasts = BroadcastService(self.db)
        self.schedules = SchedulingService(self.db, settings.tz, settings.schedule_grace_hours)
        self.reports = ReportingService(self.db)
        self.profiles = ProfileService(self.db)
        self.knowledge = KnowledgeService(self.db)
        self.corrections = CorrectionService(self.knowledge)
        self.feedback = FeedbackService(self.db, self.knowledge)
        self.keys = GeminiKeyManager(self.db, self.box,
                                     client or GeminiClient(settings.gemini_model))
        self.formatter = Formatter(self.keys, Retriever(self.db, self.knowledge),
                                   settings.ai_enabled)
        self.engine = LanguageEngine(self.profiles, self.formatter)
        self.evaluation = EvaluationService(self.db, self.engine)

    async def start(self) -> None:
        await self.db.migrate()
        await self.admins.bootstrap()
        await self.profiles.seed()
        await self.keys.import_env(self.settings.gemini_api_keys.get_secret_value())
        async with self.db.session() as s:
            saved = await SettingRepo(s).read("ai_enabled")
        if saved:
            self.formatter.enabled = saved == "1"

    async def set_ai_enabled(self, enabled: bool) -> None:
        async with self.db.session() as s:
            await SettingRepo(s).write("ai_enabled", "1" if enabled else "0")
        self.formatter.enabled = enabled

    async def close(self) -> None:
        await self.db.dispose()
