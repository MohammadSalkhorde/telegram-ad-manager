"""Owner-only administrator management."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from bot.filters.roles import OwnerOnly
from bot.handlers import forms
from bot.handlers.common import ints, show
from bot.keyboards.common import HOME, confirm, kb
from core.constants import Role
from core.exceptions import NotFound, ValidationError

router = Router(name="administrators")
router.callback_query.filter(F.data.startswith("adm:"), OwnerOnly())


async def show_list(event, c) -> None:
    rows = [(f"{'👑' if a.is_owner else '👤'} {a.name or a.telegram_id} ({a.telegram_id})",
             f"adm:v:{a.telegram_id}") for a in await c.admins.list()]
    await show(event, "مدیران:", kb(*rows, ("➕ افزودن مدیر", "adm:add"), HOME))


@router.callback_query(F.data == "adm:list")
async def listing(callback: CallbackQuery, c) -> None:
    await show_list(callback, c)


@router.callback_query(F.data == "adm:add")
async def add(callback: CallbackQuery, state: FSMContext) -> None:
    await forms.start(callback, state, "admin")


@forms.register("admin",
                forms.Field("telegram_id", "شناسه‌ی عددی تلگرام کاربر:"),
                forms.Field("name", "نام نمایشی:", optional=True))
async def submit_admin(message, c, admin, values, **_) -> None:
    if not values["telegram_id"].strip().isdigit():
        raise ValidationError("شناسه باید عددی باشد.")
    await c.admins.add(admin.telegram_id, int(values["telegram_id"]), name=values["name"])
    await show_list(message, c)


@router.callback_query(F.data.startswith("adm:v:"))
async def view(callback: CallbackQuery, c) -> None:
    telegram_id = ints(callback, 1)[0]
    target = next((a for a in await c.admins.list() if a.telegram_id == telegram_id), None)
    if target is None:
        raise NotFound()
    new_role = Role.ADMIN if target.is_owner else Role.OWNER
    await show(callback, f"{target.name}\n{target.telegram_id}\nنقش: {target.role}", kb(
        ("تغییر به مدیر عادی" if target.is_owner else "تغییر به مالک",
         f"adm:askrole:{telegram_id}:{1 if new_role == Role.OWNER else 0}"),
        ("🗑 حذف", f"adm:askdel:{telegram_id}"), ("↩️ بازگشت", "adm:list")))


@router.callback_query(F.data.startswith("adm:askrole:"))
async def ask_role(callback: CallbackQuery) -> None:
    telegram_id, owner = ints(callback, 2)
    await show(callback, "نقش این کاربر تغییر کند؟",
               confirm(f"adm:role:{telegram_id}:{owner}", "adm:list"))


@router.callback_query(F.data.startswith("adm:role:"))
async def role(callback: CallbackQuery, c, admin) -> None:
    telegram_id, owner = ints(callback, 2)
    await c.admins.set_role(admin.telegram_id, telegram_id, Role.OWNER if owner else Role.ADMIN)
    await show_list(callback, c)


@router.callback_query(F.data.startswith("adm:askdel:"))
async def ask_delete(callback: CallbackQuery) -> None:
    telegram_id = ints(callback, 1)[0]
    await show(callback, "این مدیر حذف شود؟", confirm(f"adm:del:{telegram_id}", "adm:list"))


@router.callback_query(F.data.startswith("adm:del:"))
async def delete(callback: CallbackQuery, c, admin) -> None:
    await c.admins.remove(admin.telegram_id, ints(callback, 1)[0])
    await show_list(callback, c)
