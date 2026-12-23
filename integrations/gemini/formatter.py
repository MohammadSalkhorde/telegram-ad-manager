"""AI formatting use case: retrieve knowledge, build prompt, generate, validate."""
from __future__ import annotations

from core.exceptions import AIUnavailable, ValidationError
from integrations.gemini.key_manager import GeminiKeyManager
from integrations.gemini.prompt_builder import build_prompt, build_system
from integrations.gemini.schemas import FormattedResponse, SourceItem, parse_response
from language.retrieval import Retriever


class Formatter:
    def __init__(self, keys: GeminiKeyManager, retriever: Retriever, enabled: bool) -> None:
        self.keys, self.retriever, self.enabled = keys, retriever, enabled

    async def format(self, profile, sources: list[SourceItem]) -> dict[int, str]:
        if not self.enabled:
            raise AIUnavailable("هوش مصنوعی در تنظیمات غیرفعال است.")
        if not profile.uses_ai:
            raise ValidationError("این پروفایل از هوش مصنوعی استفاده نمی‌کند.")
        if not sources:
            raise ValidationError("متنی برای پردازش وجود ندارد.")
        knowledge = await self.retriever.retrieve(
            "\n".join(s.text for s in sources), profile.dialect)
        raw = await self.keys.execute(build_prompt(profile, knowledge, sources),
                                      build_system(profile),
                                      FormattedResponse.model_json_schema())
        return parse_response(raw, sources)
