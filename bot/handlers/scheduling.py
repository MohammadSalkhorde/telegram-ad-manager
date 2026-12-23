"""Scheduled publications."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import ask, fa, ints, show, text_of
from bot.keyboards.common import HOME, confirm, kb
from bot.states.states import Publish
from services.scheduling_service import parse_local, to_local

router = Router(name="scheduling")


@router.message(Publish.when)
async def got_time(message: Message, state: FSMContext, c, admin) -> None:
    data = await state.get_data()
    run_at = parse_local(text_of(message), c.settings.tz)
    task_id = await c.schedules.schedule(admin.telegram_id, data["ad_id"], run_at,
                                         data["selected"])
    await state.clear()
    await show(message, f"📅 زمان‌بندی #{task_id} برای {to_local(run_at, c.settings.tz)} ثبت شد.",
               kb(("📅 فهرست زمان‌بندی‌ها", "sch:list"), HOME))


async def show_list(callback: CallbackQuery, c, history: bool) -> None:
    rows = [(f"#{t.id} {title[:25]} · {to_local(t.run_at, c.settings.tz)} · {fa(t.status)}",
             f"sch:v:{t.id}") for t, title in await c.schedules.list(history)]
    await show(callback, "تاریخچه‌ی اجرا:" if history else "زمان‌بندی‌های فعال:", kb(
        *rows, ("فعال‌ها", "sch:list") if history else ("🕘 تاریخچه", "sch:history"), HOME))


@router.callback_query(F.data.in_({"sch:list", "sch:history"}))
async def listing(callback: CallbackQuery, c) -> None:
    await show_list(callback, c, callback.data == "sch:history")


@router.callback_query(F.data.startswith("sch:v:"))
async def view(callback: CallbackQuery, c) -> None:
    task = await c.schedules.get(ints(callback, 1)[0])
    ad = await c.ads.get(task.advertisement_id)
    lines = [f"📅 زمان‌بندی #{task.id}", f"تبلیغ: {ad.title}",
             f"زمان: {to_local(task.run_at, c.settings.tz)} ({c.settings.timezone})",
             f"کانال‌ها: {len(task.channel_ids) if task.channel_ids else 'همه'}",
             f"وضعیت: {fa(task.status)}", task.error or ""]
    active = task.status == "scheduled"
    await show(callback, "\n".join(lines), kb(
        [("✏️ تغییر زمان", f"sch:edit:{task.id}"), ("⛔️ لغو", f"sch:askcancel:{task.id}")]
        if active else None,
        ("🚀 انتشار فوری", f"sch:asknow:{task.id}") if active else None,
        ("📊 گزارش ارسال", f"job:v:{task.job_id}") if task.job_id else None,
        ("↩️ بازگشت", "sch:list")))


@router.callback_query(F.data.startswith("sch:edit:"))
async def edit(callback: CallbackQuery, state: FSMContext) -> None:
    await ask(callback, state, Publish.reschedule, "زمان جدید (مثل 1405/10/15 18:30):",
              task_id=ints(callback, 1)[0])


@router.message(Publish.reschedule)
async def got_new_time(message: Message, state: FSMContext, c, admin) -> None:
    task_id = (await state.get_data())["task_id"]
    await c.schedules.reschedule(admin.telegram_id, task_id,
                                 parse_local(text_of(message), c.settings.tz))
    await state.clear()
    await show(message, "زمان به‌روزرسانی شد.", kb(("📅 مشاهده", f"sch:v:{task_id}"), HOME))


@router.callback_query(F.data.startswith("sch:askcancel:") | F.data.startswith("sch:asknow:"))
async def ask_action(callback: CallbackQuery) -> None:
    task_id = ints(callback, 1)[0]
    action = "cancel" if "askcancel" in callback.data else "now"
    await show(callback, "مطمئنید؟", confirm(f"sch:{action}:{task_id}", f"sch:v:{task_id}"))


@router.callback_query(F.data.startswith("sch:cancel:"))
async def cancel(callback: CallbackQuery, c, admin) -> None:
    await c.schedules.cancel(admin.telegram_id, ints(callback, 1)[0])
    await show_list(callback, c, False)


@router.callback_query(F.data.startswith("sch:now:"))
async def now(callback: CallbackQuery, c, admin) -> None:
    job_id = await c.schedules.run_now(admin.telegram_id, ints(callback, 1)[0])
    await show(callback, f"کمپین #{job_id} در صف ارسال است.",
               kb(("📊 گزارش", f"job:v:{job_id}"), HOME))
