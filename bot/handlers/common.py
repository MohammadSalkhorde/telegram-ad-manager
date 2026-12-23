"""Small presentation helpers shared by handlers."""
from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.keyboards.common import CANCEL, kb
from core.exceptions import ValidationError

STATUS_FA = {
    "draft": "پیش‌نویس", "pending_approval": "در انتظار تأیید", "ready": "آماده",
    "scheduled": "زمان‌بندی‌شده", "sending": "در حال ارسال", "completed": "ارسال‌شده",
    "partially_completed": "ارسال ناقص", "failed": "ناموفق", "archived": "بایگانی",
    "pending": "در انتظار", "running": "در حال اجرا", "cancelled": "لغوشده", "done": "اجراشده",
    "success": "موفق", "partial": "ناقص", "ambiguous": "نامشخص", "approved": "تأییدشده",
    "rejected": "ردشده", "conflict": "متعارض"}


def fa(status: str) -> str:
    return STATUS_FA.get(status, status)


def chunks(text: str, size: int = 3500):
    for start in range(0, max(len(text), 1), size):
        yield text[start:start + size]


async def show(event: Message | CallbackQuery, text: str, markup=None) -> None:
    """Edit the menu message on callbacks, otherwise send a new one."""
    text = text[:4000] or "—"
    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as exc:
            if "not modified" not in str(exc):
                await event.message.answer(text, reply_markup=markup)
        try:
            await event.answer()
        except TelegramBadRequest:
            pass  # the handler already answered this callback
    else:
        await event.answer(text, reply_markup=markup)


async def ask(event, state: FSMContext, new_state, prompt: str, **data) -> None:
    await state.set_state(new_state)
    if data:
        await state.update_data(**data)
    await show(event, prompt, kb(CANCEL))


def args(callback: CallbackQuery, count: int) -> list[str]:
    """Validated callback arguments after 'area:action'."""
    parts = (callback.data or "").split(":")[2:]
    if len(parts) != count:
        raise ValidationError("داده‌ی دکمه نامعتبر است.")
    return parts


def ints(callback: CallbackQuery, count: int) -> list[int]:
    try:
        return [int(p) for p in args(callback, count)]
    except ValueError as exc:
        raise ValidationError("داده‌ی دکمه نامعتبر است.") from exc


def text_of(message: Message) -> str:
    if not message.text:
        raise ValidationError("لطفاً متن بفرستید.")
    return message.text
