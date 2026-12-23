"""Owner-only Gemini key and AI settings."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from bot.filters.roles import OwnerOnly
from bot.handlers import forms
from bot.handlers.common import args, ints, show
from bot.keyboards.common import HOME, confirm, kb
from core.exceptions import NotFound, ValidationError
from database.base import utcnow
from services.scheduling_service import to_local

router = Router(name="gemini")
router.callback_query.filter(F.data.startswith("ai:"), OwnerOnly())


async def show_menu(event, c) -> None:
    keys = await c.keys.list()
    rows = [(f"{'🟢' if k.is_active and k.health != 'invalid' else '🔴'} {k.name} "
             f"[{k.quota_group}]", f"ai:key:{k.id}") for k in keys]
    status = "روشن" if c.formatter.enabled else "خاموش"
    await show(event, f"🤖 هوش مصنوعی: {status}\nمدل: {c.settings.gemini_model}\n"
                      "کلیدهای یک پروژه‌ی گوگل سهمیه‌ی مشترک دارند؛ آن‌ها را در یک «گروه سهمیه» "
                      "قرار دهید.",
               kb(*rows, ("➕ افزودن کلید", "ai:add"),
                  ("خاموش کردن AI" if c.formatter.enabled else "روشن کردن AI", "ai:switch"), HOME))


@router.callback_query(F.data == "ai:menu")
async def menu(callback: CallbackQuery, c) -> None:
    await show_menu(callback, c)


@router.callback_query(F.data == "ai:switch")
async def switch(callback: CallbackQuery, c) -> None:
    await c.set_ai_enabled(not c.formatter.enabled)
    await show_menu(callback, c)


@router.callback_query(F.data == "ai:add")
async def add(callback: CallbackQuery, state: FSMContext) -> None:
    await forms.start(callback, state, "key")


@forms.register("key",
                forms.Field("name", "نام نمایشی کلید:"),
                forms.Field("api_key", "کلید API (پیام شما بلافاصله حذف می‌شود):", secret=True),
                forms.Field("group", "گروه سهمیه (نام پروژه‌ی گوگل):", optional=True))
async def submit_key(message, c, admin, values, **_) -> None:
    await c.keys.add(admin.telegram_id, values["name"], values["api_key"],
                     values["group"] or "default")
    await show_menu(message, c)


async def show_key(callback: CallbackQuery, c, key_id: int) -> None:
    key = next((k for k in await c.keys.list() if k.id == key_id), None)
    if key is None:
        raise NotFound()
    cooling = key.cooldown_until and key.cooldown_until > utcnow()
    text = "\n".join([
        f"🔑 {key.name}", f"فعال: {'بله' if key.is_active else 'خیر'}",
        f"سلامت: {key.health}", f"گروه سهمیه: {key.quota_group}", f"اولویت: {key.priority}",
        f"تعداد استفاده: {key.usage_count}",
        f"آخرین استفاده: {to_local(key.last_used_at, c.settings.tz) if key.last_used_at else '—'}",
        f"انتظار تا: {to_local(key.cooldown_until, c.settings.tz)}" if cooling else "",
        f"آخرین خطا: {key.last_error[:300]}" if key.last_error else ""])
    await show(callback, text, kb(
        ("⏸ غیرفعال" if key.is_active else "▶️ فعال",
         f"ai:active:{key_id}:{0 if key.is_active else 1}"),
        [("🔁 جایگزینی کلید", f"ai:edit:{key_id}:api_key"),
         ("👥 گروه سهمیه", f"ai:edit:{key_id}:group")],
        [("🔢 اولویت", f"ai:edit:{key_id}:priority"), ("🗑 حذف", f"ai:askdel:{key_id}")],
        ("↩️ بازگشت", "ai:menu")))


@router.callback_query(F.data.startswith("ai:key:"))
async def key_view(callback: CallbackQuery, c) -> None:
    await show_key(callback, c, ints(callback, 1)[0])


@router.callback_query(F.data.startswith("ai:active:"))
async def active(callback: CallbackQuery, c, admin) -> None:
    key_id, value = ints(callback, 2)
    await c.keys.update(admin.telegram_id, key_id, is_active=bool(value))
    await show_key(callback, c, key_id)


@router.callback_query(F.data.startswith("ai:edit:"))
async def edit(callback: CallbackQuery, state: FSMContext) -> None:
    key_id, field = args(callback, 2)
    if field not in {"api_key", "group", "priority"}:
        raise ValidationError("فیلد نامعتبر است.")
    await forms.start(callback, state, f"key_{field}", key_id=int(key_id))


@forms.register("key_api_key", forms.Field("value", "کلید جدید:", secret=True))
async def submit_replace(message, c, admin, values, key_id, **_) -> None:
    await c.keys.replace(admin.telegram_id, key_id, values["value"])
    await show_menu(message, c)


@forms.register("key_group", forms.Field("value", "نام گروه سهمیه:"))
async def submit_group(message, c, admin, values, key_id, **_) -> None:
    await c.keys.update(admin.telegram_id, key_id, quota_group=values["value"])
    await show_menu(message, c)


@forms.register("key_priority", forms.Field("value", "اولویت (عدد کوچک‌تر = اول):"))
async def submit_priority(message, c, admin, values, key_id, **_) -> None:
    if not values["value"].strip().isdigit():
        raise ValidationError("عدد بفرستید.")
    await c.keys.update(admin.telegram_id, key_id, priority=int(values["value"]))
    await show_menu(message, c)


@router.callback_query(F.data.startswith("ai:askdel:"))
async def ask_delete(callback: CallbackQuery) -> None:
    key_id = ints(callback, 1)[0]
    await show(callback, "کلید حذف شود؟", confirm(f"ai:del:{key_id}", f"ai:key:{key_id}"))


@router.callback_query(F.data.startswith("ai:del:"))
async def delete(callback: CallbackQuery, c, admin) -> None:
    await c.keys.remove(admin.telegram_id, ints(callback, 1)[0])
    await show_menu(callback, c)
