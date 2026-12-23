"""Every private message and callback must come from an active administrator."""
from __future__ import annotations

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message

from core.logging import get_logger

log = get_logger("security")


class AuthMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = event.from_user
        message = event if isinstance(event, Message) else event.message
        if user is None or message is None or message.chat.type != "private":
            return None
        admin = await data["c"].admins.authenticate(user.id)
        if admin is None:
            log.warning("unauthorized telegram_id=%s", user.id)
            text = f"⛔️ دسترسی ندارید. شناسه‌ی شما: {user.id}"
            if isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            else:
                await event.answer(text)
            return None
        data["admin"] = admin
        return await handler(event, data)
