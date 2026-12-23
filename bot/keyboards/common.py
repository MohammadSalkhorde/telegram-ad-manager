"""Inline keyboard helpers and the role-aware main menu."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from core.constants import PAGE_SIZE

CANCEL = ("✖️ انصراف", "menu:cancel")
HOME = ("🏠 منوی اصلی", "menu:home")


def kb(*rows) -> InlineKeyboardMarkup:
    """Each row is a (label, callback) tuple or a list of them; None/empty rows are skipped."""
    markup = []
    for row in rows:
        if not row:
            continue
        items = [row] if isinstance(row, tuple) else [i for i in row if i]
        markup.append([InlineKeyboardButton(text=t[:64], callback_data=d) for t, d in items])
    return InlineKeyboardMarkup(inline_keyboard=markup)


def pager(prefix: str, page: int, total: int, size: int = PAGE_SIZE) -> list:
    last = max((total - 1) // size, 0)
    row = []
    if page > 0:
        row.append(("◀️ قبلی", f"{prefix}:{page - 1}"))
    if page < last:
        row.append(("بعدی ▶️", f"{prefix}:{page + 1}"))
    return row


def confirm(yes_data: str, no_data: str) -> InlineKeyboardMarkup:
    return kb([("✅ بله، انجام شود", yes_data), ("✖️ خیر", no_data)])


def main_menu(owner: bool) -> InlineKeyboardMarkup:
    return kb(
        ("➕ افزودن تبلیغ", "ad:new"),
        [("📝 تبلیغات آماده", "ad:list:ready:0"), ("🗂 همه تبلیغات", "ad:list:all:0")],
        [("📤 تبلیغات ارسال‌شده", "job:list"), ("📅 تبلیغات زمان‌بندی‌شده", "sch:list")],
        ("📡 مدیریت کانال‌ها", "ch:list:all:0"),
        ("👥 مدیریت مدیران", "adm:list") if owner else None,
        ("🤖 تنظیمات هوش مصنوعی", "ai:menu") if owner else None,
        ("🗣 آموزش و حافظه زبان اچمی", "lang:menu") if owner else None,
        ("📚 فرهنگ لغات محلی", "lang:list:word:approved:0") if owner else None,
        ("📊 آمار و گزارشات", "rep:menu"),
        ("⚙️ تنظیمات سیستم", "sys:menu") if owner else None,
    )
