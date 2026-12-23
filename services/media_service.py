"""Convert Telegram messages to storable content and validate limits."""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

from core.constants import CAPTION_LIMIT, TEXT_LIMIT, ContentType
from core.exceptions import ValidationError

NO_CAPTION = {ContentType.VIDEO_NOTE}
MEDIA_FIELDS = ("file_name", "mime_type", "file_size", "width", "height", "duration")


@dataclass
class MessageContent:
    content_type: ContentType
    text: str | None = None
    entities: list | None = None
    buttons: list | None = None
    media_group_id: str | None = None
    source_message_id: int | None = None
    media: dict | None = field(default=None)


def utf16_len(value: str) -> int:
    """Telegram measures text in UTF-16 code units."""
    return len(value.encode("utf-16-le")) // 2


def validate_text(content_type: str, text: str | None) -> None:
    if content_type == ContentType.TEXT:
        if not text or not text.strip():
            raise ValidationError("متن پیام خالی است.")
        limit = TEXT_LIMIT
    elif content_type in NO_CAPTION:
        if text:
            raise ValidationError("پیام ویدیویی گرد کپشن نمی‌پذیرد.")
        return
    else:
        limit = CAPTION_LIMIT
    if text and utf16_len(text) > limit:
        raise ValidationError(f"طول متن بیشتر از حد تلگرام ({limit} نویسه) است.")


def parse_buttons(raw: str) -> list[list[dict]]:
    """Parse lines of 'label | https://url' (several per line separated by &&)."""
    rows: list[list[dict]] = []
    for line in raw.strip().splitlines():
        row = []
        for part in line.split("&&"):
            label, _, url = part.partition("|")
            label, url = label.strip(), url.strip()
            parsed = urlparse(url)
            if not label or parsed.scheme not in {"http", "https", "tg"} or not (
                    parsed.netloc or parsed.scheme == "tg"):
                raise ValidationError("قالب دکمه نادرست است. نمونه: سایت ما | https://example.com")
            row.append({"text": label[:64], "url": url})
        rows.append(row)
    if not rows or sum(map(len, rows)) > 100:
        raise ValidationError("تعداد دکمه‌ها نامعتبر است.")
    return rows


def _dump_entities(entities) -> list | None:
    return [e.model_dump(mode="json", exclude_none=True) for e in entities] if entities else None


def extract_content(message) -> MessageContent:
    """Build MessageContent from an aiogram Message using file_id (no downloads)."""
    media = None
    # animation must be checked before document: Telegram sets both.
    if message.photo:
        content_type, media = ContentType.PHOTO, message.photo[-1]
    else:
        for name in ("animation", "video", "audio", "voice", "video_note", "document"):
            if getattr(message, name, None):
                content_type, media = ContentType(name), getattr(message, name)
                break
        else:
            if not message.text:
                raise ValidationError("این نوع پیام پشتیبانی نمی‌شود.")
            content_type = ContentType.TEXT

    text = message.text if content_type == ContentType.TEXT else message.caption
    entities = message.entities if content_type == ContentType.TEXT else message.caption_entities
    validate_text(content_type, text)

    buttons = None
    markup = message.reply_markup
    if markup and getattr(markup, "inline_keyboard", None):
        rows = [[{"text": b.text, "url": b.url} for b in row if b.url]
                for row in markup.inline_keyboard]
        buttons = [row for row in rows if row] or None

    info = None
    if media is not None:
        info = {"file_id": media.file_id, "file_unique_id": media.file_unique_id}
        info.update({name: getattr(media, name, None) for name in MEDIA_FIELDS})
    return MessageContent(content_type, text, _dump_entities(entities), buttons,
                          message.media_group_id, message.message_id, info)
