"""Facade of the language learning engine used by the rest of the application."""
from __future__ import annotations

from integrations.gemini.formatter import Formatter
from integrations.gemini.schemas import SourceItem
from language.profiles import ProfileService


def sources_from_ad(ad) -> list[SourceItem]:
    """Only text and captions are sent to the model; binary media never leaves Telegram."""
    items = []
    for message in sorted(ad.messages, key=lambda m: m.position):
        if message.text:
            links = [e["url"] for e in message.entities or [] if e.get("type") == "text_link"]
            items.append(SourceItem(index=message.id, text=message.text,
                                    content_type=message.content_type, links=links))
    return items


class LanguageEngine:
    def __init__(self, profiles: ProfileService, formatter: Formatter) -> None:
        self.profiles, self.formatter = profiles, formatter

    async def generate_for_ad(self, ad, profile_id: int) -> dict[int, str]:
        profile = await self.profiles.get(profile_id)
        return await self.formatter.format(profile, sources_from_ad(ad))

    async def generate_text(self, text: str, profile_id: int) -> str:
        profile = await self.profiles.get(profile_id)
        result = await self.formatter.format(profile, [SourceItem(index=0, text=text)])
        return result[0]
