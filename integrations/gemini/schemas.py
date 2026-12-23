"""Structured output schema and content-preservation validation."""
from __future__ import annotations

import re
from collections import Counter

from pydantic import BaseModel, ConfigDict, ValidationError as PydanticError

from core.exceptions import AIOutputRejected
from services.media_service import utf16_len
from core.constants import CAPTION_LIMIT, TEXT_LIMIT


class FormattedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: int
    text: str


class FormattedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[FormattedItem]


class SourceItem(BaseModel):
    index: int
    text: str
    content_type: str = "text"
    links: list[str] = []  # hidden text_link URLs


URL_RE = re.compile(
    r"(?:https?://|tg://|www\.)[^\s<>\"'«»]+"
    r"|(?<![\w@.])(?:t\.me|[A-Za-z0-9-]+\.(?:com|ir|net|org|shop|me|io|co))(?:/[^\s<>\"'«»]*)?",
    re.IGNORECASE)
MENTION_RE = re.compile(r"(?<![\w.])@[A-Za-z][A-Za-z0-9_]{3,}")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+\w")
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _urls(text: str) -> set[str]:
    return {u.rstrip(".,;:!?)،؛؟") for u in URL_RE.findall(EMAIL_RE.sub(" ", text))}


def _numbers(text: str) -> Counter:
    normalized = text.translate(_DIGITS)
    normalized = re.sub(r"(?<=\d)[,٬،](?=\d{3})", "", normalized)  # thousands separators
    normalized = re.sub("[\uFE0F\u20E3]", "", normalized)
    return Counter(re.findall(r"\d+", normalized))


def preservation_errors(source: SourceItem, output: str) -> list[str]:
    errors = []
    required = _urls(source.text) | set(source.links)
    produced = _urls(output)
    if missing := {u for u in required if u not in output}:
        errors.append(f"لینک حذف یا تغییر کرده: {', '.join(sorted(missing))}")
    if added := produced - required:
        errors.append(f"لینک جدید اضافه شده: {', '.join(sorted(added))}")
    for label, pattern in (("ایمیل", EMAIL_RE), ("آیدی", MENTION_RE)):
        if set(pattern.findall(source.text)) != set(pattern.findall(output)):
            errors.append(f"{label} تغییر کرده است")
    before, after = _numbers(source.text), _numbers(output)
    if set(before) - set(after):
        errors.append(f"عدد حذف شده: {', '.join(sorted(set(before) - set(after)))}")
    if set(after) - set(before):
        errors.append(f"عدد جدید اضافه شده: {', '.join(sorted(set(after) - set(before)))}")
    return errors


def parse_response(raw: str, sources: list[SourceItem]) -> dict[int, str]:
    """Validate JSON structure, completeness, limits and factual tokens."""
    try:
        data = FormattedResponse.model_validate_json(raw)
    except PydanticError as exc:
        raise AIOutputRejected("پاسخ هوش مصنوعی ساختار معتبر نداشت.") from exc
    result = {item.index: item.text.strip() for item in data.items}
    if len(result) != len(data.items) or set(result) != {s.index for s in sources}:
        raise AIOutputRejected("پاسخ هوش مصنوعی ناقص یا اضافی است.")
    for source in sources:
        output = result[source.index]
        limit = TEXT_LIMIT if source.content_type == "text" else CAPTION_LIMIT
        if not output or utf16_len(output) > limit:
            raise AIOutputRejected("متن تولیدشده خالی یا بیش از حد مجاز تلگرام است.")
        if errors := preservation_errors(source, output):
            raise AIOutputRejected("متن تولیدشده رد شد: " + "؛ ".join(errors))
    return result
