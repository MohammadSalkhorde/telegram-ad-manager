"""Send stored content to a chat, grouping albums only where Telegram allows it."""
from __future__ import annotations

from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup, InputMediaAudio,
                           InputMediaDocument, InputMediaPhoto, InputMediaVideo, MessageEntity)

from core.constants import ALBUM_LIMIT

_INPUT_MEDIA = {"photo": InputMediaPhoto, "video": InputMediaVideo,
                "audio": InputMediaAudio, "document": InputMediaDocument}
_FAMILY = {"photo": "visual", "video": "visual", "audio": "audio", "document": "document"}


def build_payload(messages) -> list[dict]:
    """Immutable snapshot of AdMessage rows with a delivery 'unit' per API call."""
    payload: list[dict] = []
    unit, size, previous = -1, 0, None
    for position, message in enumerate(sorted(messages, key=lambda m: m.position)):
        family = _FAMILY.get(message.content_type)
        key = (message.media_group_id, family) if message.media_group_id and family else None
        # Albums cannot carry inline keyboards.
        if message.buttons:
            key = None
        if key is None or key != previous or size >= ALBUM_LIMIT:
            unit, size = unit + 1, 0
        size, previous = size + 1, key
        payload.append({
            "position": position, "unit": unit, "content_type": str(message.content_type),
            "text": message.effective_text, "entities": message.effective_entities,
            "buttons": message.buttons,
            "file_id": message.media.file_id if message.media else None})
    return payload


def split_units(payload: list[dict]) -> list[list[dict]]:
    units: dict[int, list[dict]] = {}
    for item in payload:
        units.setdefault(item["unit"], []).append(item)
    return [units[key] for key in sorted(units)]


def _entities(item: dict) -> list[MessageEntity] | None:
    return [MessageEntity(**e) for e in item["entities"]] if item.get("entities") else None


def _keyboard(item: dict) -> InlineKeyboardMarkup | None:
    if not item.get("buttons"):
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=b["text"], url=b["url"]) for b in row]
        for row in item["buttons"]])


async def send_unit(bot, chat_id: int, unit: list[dict]) -> list[int]:
    """Send one unit and return the Telegram message IDs, in order."""
    if len(unit) > 1:
        media = [_INPUT_MEDIA[i["content_type"]](
            media=i["file_id"], caption=i["text"], caption_entities=_entities(i),
            parse_mode=None) for i in unit]
        sent = await bot.send_media_group(chat_id, media)
        return [m.message_id for m in sent]

    item = unit[0]
    kind, markup = item["content_type"], _keyboard(item)
    if kind == "text":
        sent = await bot.send_message(chat_id, item["text"], entities=_entities(item),
                                      parse_mode=None, reply_markup=markup)
    elif kind == "video_note":
        sent = await bot.send_video_note(chat_id, item["file_id"], reply_markup=markup)
    else:
        method = getattr(bot, f"send_{kind}")
        sent = await method(chat_id, item["file_id"], caption=item["text"],
                            caption_entities=_entities(item), parse_mode=None,
                            reply_markup=markup)
    return [sent.message_id]
