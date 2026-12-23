"""Channel registration (automatic and manual) and management."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message

from bot.handlers.common import args, ask, fa, ints, show
from bot.keyboards.common import HOME, confirm, kb, pager
from bot.states.states import Input
from core.exceptions import ValidationError
from core.logging import get_logger
from services.channel_service import ChatInfo
from services.scheduling_service import to_local

log = get_logger("telegram")
router = Router(name="channels")
membership_router = Router(name="membership")  # no admin middleware: Telegram events


@membership_router.my_chat_member(F.chat.type.in_({"channel", "supergroup", "group"}))
async def membership(event: ChatMemberUpdated, c, bot) -> None:
    info = ChatInfo(event.chat.id, event.chat.title or str(event.chat.id), event.chat.username,
                    str(event.chat.type))
    channel, is_new = await c.channels.register(info, event.new_chat_member, event.from_user.id)
    state = "فعال" if channel.is_active else "غیرفعال"
    text = (f"📡 {'کانال جدید' if is_new else 'به‌روزرسانی کانال'}: {channel.title}\n"
            f"وضعیت ربات: {channel.member_status}\n"
            f"مجوز ارسال: {'دارد' if channel.can_post else 'ندارد'}\nکانال: {state}")
    if is_new and not channel.is_active:
        text += "\n⚠️ توسط فردی خارج از مدیران اضافه شده؛ در صورت اطمینان آن را فعال کنید."
    for admin in await c.admins.list():
        if admin.is_owner:
            try:
                await bot.send_message(admin.telegram_id, text, parse_mode=None,
                                       reply_markup=kb(("مشاهده", f"ch:v:{channel.id}")))
            except TelegramAPIError as exc:
                log.warning("cannot notify %s: %s", admin.telegram_id, exc)


async def show_list(event, c, mode: str, page: int, query: str = "") -> None:
    channels, total = await c.channels.search(page, query, failed=mode == "failed")
    rows = [(f"{'🟢' if ch.is_active and ch.can_post else '🔴'} {ch.title[:45]}", f"ch:v:{ch.id}")
            for ch in channels]
    await show(event, f"کانال‌ها ({total}):", kb(
        *rows, pager(f"ch:list:{mode}", page, total) if not query else None,
        [("همه", "ch:list:all:0"), ("⚠️ مشکل‌دار", "ch:list:failed:0"),
         ("🔎 جستجو", "ch:search")],
        ("➕ ثبت دستی کانال", "ch:register"), HOME))


@router.callback_query(F.data.startswith("ch:list:"))
async def listing(callback: CallbackQuery, c) -> None:
    mode, page = args(callback, 2)
    await show_list(callback, c, mode, int(page))


@router.callback_query(F.data == "ch:search")
async def search(callback: CallbackQuery, state: FSMContext) -> None:
    await ask(callback, state, Input.search_channels, "نام یا آیدی کانال:")


@router.message(Input.search_channels)
async def got_search(message: Message, state: FSMContext, c) -> None:
    await state.set_state(None)
    await show_list(message, c, "all", 0, (message.text or "").lstrip("@"))


@router.callback_query(F.data == "ch:register")
async def register(callback: CallbackQuery, state: FSMContext, c, admin) -> None:
    await c.admins.require(admin.telegram_id, owner=True)
    await ask(callback, state, Input.register_channel,
              "ربات را مدیر کانال کنید، سپس @username، شناسه‌ی -100... یا یک پیام فورواردشده "
              "از کانال را بفرستید.")


@router.message(Input.register_channel)
async def got_register(message: Message, state: FSMContext, c, admin, bot) -> None:
    await c.admins.require(admin.telegram_id, owner=True)
    origin = getattr(message.forward_origin, "chat", None)
    raw = (message.text or "").strip()
    if origin is not None:
        chat_id: int | str = origin.id
    elif raw.startswith("@") or raw.lstrip("-").isdigit():
        chat_id = raw if raw.startswith("@") else int(raw)
    else:
        raise ValidationError("ورودی نامعتبر است.")
    try:
        channel, _ = await c.channels.register_by_id(bot, chat_id, admin.telegram_id)
    except TelegramAPIError as exc:
        raise ValidationError("ربات به این کانال دسترسی ندارد.") from exc
    await state.set_state(None)
    await show(message, f"ثبت شد: {channel.title}", kb(("مشاهده", f"ch:v:{channel.id}"), HOME))


async def show_channel(callback: CallbackQuery, c, admin, channel_id: int) -> None:
    ch = await c.channels.get(channel_id)
    local = lambda v: to_local(v, c.settings.tz) if v else "—"  # noqa: E731
    text = "\n".join([
        f"📡 {ch.title}", f"آیدی: @{ch.username}" if ch.username else "آیدی: —",
        f"شناسه: {ch.chat_id}", f"نوع: {ch.chat_type}", f"تاریخ ثبت: {local(ch.created_at)}",
        f"وضعیت عضویت: {ch.member_status}", f"مدیر است: {'بله' if ch.is_admin else 'خیر'}",
        f"مجوز ارسال: {'بله' if ch.can_post else 'خیر'}",
        f"فعال: {'بله' if ch.is_active else 'خیر'}",
        f"آخرین بررسی: {local(ch.last_checked_at)}",
        f"آخرین انتشار: {local(ch.last_published_at)}",
        f"انتشار موفق: {ch.success_count}", ch.last_error or ""])
    owner = admin.is_owner
    await show(callback, text, kb(
        ("⏸ غیرفعال‌سازی" if ch.is_active else "▶️ فعال‌سازی",
         f"ch:active:{ch.id}:{0 if ch.is_active else 1}") if owner else None,
        [("🔄 بررسی مجوز", f"ch:refresh:{ch.id}"), ("🧪 ارسال آزمایشی", f"ch:asktest:{ch.id}")]
        if owner else None,
        ("🕘 تاریخچه‌ی انتشار", f"ch:history:{ch.id}"), ("↩️ بازگشت", "ch:list:all:0")))


@router.callback_query(F.data.startswith("ch:v:"))
async def view(callback: CallbackQuery, c, admin) -> None:
    await show_channel(callback, c, admin, ints(callback, 1)[0])


@router.callback_query(F.data.startswith("ch:active:"))
async def set_active(callback: CallbackQuery, c, admin) -> None:
    await c.admins.require(admin.telegram_id, owner=True)
    channel_id, value = ints(callback, 2)
    await c.channels.set_active(admin.telegram_id, channel_id, bool(value))
    await show_channel(callback, c, admin, channel_id)


@router.callback_query(F.data.startswith("ch:refresh:"))
async def refresh(callback: CallbackQuery, c, admin, bot) -> None:
    await c.admins.require(admin.telegram_id, owner=True)
    channel_id = ints(callback, 1)[0]
    try:
        await c.channels.refresh(bot, channel_id, admin.telegram_id)
    except TelegramAPIError as exc:
        await c.channels.mark_unavailable(channel_id, str(exc))
    await show_channel(callback, c, admin, channel_id)


@router.callback_query(F.data.startswith("ch:asktest:"))
async def ask_test(callback: CallbackQuery) -> None:
    channel_id = ints(callback, 1)[0]
    await show(callback, "یک پیام آزمایشی در کانال منتشر شود؟",
               confirm(f"ch:test:{channel_id}", f"ch:v:{channel_id}"))


@router.callback_query(F.data.startswith("ch:test:"))
async def test(callback: CallbackQuery, c, admin, bot) -> None:
    await c.admins.require(admin.telegram_id, owner=True)
    channel = await c.channels.get(ints(callback, 1)[0])
    try:
        await bot.send_message(channel.chat_id, "✅ پیام آزمایشی ربات تبلیغات", parse_mode=None)
    except TelegramAPIError as exc:
        await c.channels.mark_unavailable(channel.id, str(exc))
        raise ValidationError("ارسال آزمایشی ناموفق بود.") from exc
    await callback.answer("ارسال شد.", show_alert=True)
    await show_channel(callback, c, admin, channel.id)


@router.callback_query(F.data.startswith("ch:history:"))
async def history(callback: CallbackQuery, c) -> None:
    channel_id = ints(callback, 1)[0]
    lines = [f"کمپین #{job.id}: {fa(target.status)} {(target.error or '')[:80]}"
             for target, job in await c.channels.history(channel_id)]
    await show(callback, "\n".join(lines) or "سابقه‌ای نیست.",
               kb(("↩️ بازگشت", f"ch:v:{channel_id}")))
