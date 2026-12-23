"""Channel selection, confirmation, campaigns and reports."""
from __future__ import annotations

import uuid

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from bot.handlers.common import args, fa, ints, show
from bot.keyboards.common import CANCEL, HOME, confirm, kb, pager
from bot.states.states import Publish
from core.exceptions import ValidationError
from integrations.telegram.sender import build_payload, send_unit, split_units

router = Router(name="broadcasts")


async def show_selection(event, state: FSMContext, c, page: int) -> None:
    data = await state.get_data()
    channels = await c.channels.eligible()
    selected = set(data["selected"])
    size = 8
    rows = [(("✅ " if ch.id in selected else "⬜️ ") + ch.title[:45],
             f"pub:toggle:{ch.id}:{page}") for ch in channels[page * size:(page + 1) * size]]
    await show(event, f"کانال‌ها را انتخاب کنید ({len(selected)} از {len(channels)}):", kb(
        *rows, pager("pub:page", page, len(channels), size),
        [("همه", "pub:all"), ("هیچ‌کدام", "pub:none")], ("ادامه ▶️", "pub:next"), CANCEL))


async def begin(callback: CallbackQuery, state: FSMContext, c, mode: str) -> None:
    ad = await c.ads.get(ints(callback, 1)[0])
    if ad.status in ("draft", "pending_approval") or ad.deleted_at:
        raise ValidationError("ابتدا تبلیغ را «تأیید و ذخیره» کنید.")
    channels = await c.channels.eligible()
    if not channels:
        raise ValidationError("هیچ کانال فعالی با مجوز ارسال وجود ندارد.")
    await callback.answer()
    for unit in split_units(build_payload(ad.messages)):
        await send_unit(callback.bot, callback.message.chat.id, unit)
    await state.set_state(Publish.selecting)
    await state.update_data(ad_id=ad.id, mode=mode, selected=[ch.id for ch in channels],
                            token=uuid.uuid4().hex)
    await show_selection(callback.message, state, c, 0)  # new message below the preview


@router.callback_query(F.data.startswith("pub:start:"))
async def publish(callback: CallbackQuery, state: FSMContext, c) -> None:
    await begin(callback, state, c, "now")


@router.callback_query(F.data.startswith("pub:sched:"))
async def schedule(callback: CallbackQuery, state: FSMContext, c) -> None:
    await begin(callback, state, c, "schedule")


@router.callback_query(Publish.selecting, F.data.startswith("pub:toggle:"))
async def toggle(callback: CallbackQuery, state: FSMContext, c) -> None:
    channel_id, page = ints(callback, 2)
    selected = set((await state.get_data())["selected"])
    selected ^= {channel_id}
    await state.update_data(selected=sorted(selected))
    await show_selection(callback, state, c, page)


@router.callback_query(Publish.selecting, F.data.startswith("pub:page:"))
async def page(callback: CallbackQuery, state: FSMContext, c) -> None:
    await show_selection(callback, state, c, ints(callback, 1)[0])


@router.callback_query(Publish.selecting, F.data.in_({"pub:all", "pub:none"}))
async def select_all(callback: CallbackQuery, state: FSMContext, c) -> None:
    ids = [ch.id for ch in await c.channels.eligible()] if callback.data == "pub:all" else []
    await state.update_data(selected=ids)
    await show_selection(callback, state, c, 0)


@router.callback_query(Publish.selecting, F.data == "pub:next")
async def proceed(callback: CallbackQuery, state: FSMContext, c) -> None:
    data = await state.get_data()
    if not data["selected"]:
        raise ValidationError("حداقل یک کانال انتخاب کنید.")
    if data["mode"] == "schedule":
        await state.set_state(Publish.when)
        await show(callback, f"تاریخ و ساعت ({c.settings.timezone}) را بفرستید، مثل "
                             "1405/10/15 18:30", kb(CANCEL))
    else:
        await show(callback, f"انتشار در {len(data['selected'])} کانال تأیید می‌شود؟",
                   confirm("pub:confirm", "menu:cancel"))


@router.callback_query(Publish.selecting, F.data == "pub:confirm")
async def do_publish(callback: CallbackQuery, state: FSMContext, c, admin) -> None:
    data = await state.get_data()
    job_id = await c.broadcasts.create(admin.telegram_id, data["ad_id"], data["selected"],
                                       data["token"])
    await state.clear()
    await show(callback, f"📤 کمپین #{job_id} در صف ارسال قرار گرفت.",
               kb(("📊 گزارش", f"job:v:{job_id}"), HOME))


# ---- campaigns ------------------------------------------------------------
def report_text(report: dict) -> str:
    job, counts = report["job"], report["counts"]
    lines = [f"📊 کمپین #{job.id} — {fa(job.status)}"]
    lines += [f"{fa(status)}: {number}" for status, number in counts.items()]
    for title, status, error in report["problems"]:
        lines.append(f"• {title} ({fa(status)}): {(error or '')[:120]}")
    if counts.get("ambiguous"):
        lines.append("⚠️ در موارد «نامشخص» ابتدا کانال را بررسی کنید؛ ارسال مجدد ممکن است "
                     "پیام تکراری بسازد.")
    return "\n".join(lines)


def report_menu(report: dict):
    job = report["job"]
    active = job.status in ("pending", "running")
    failed = report["counts"].get("failed", 0) + report["counts"].get("partial", 0)
    return kb(
        ("🔄 به‌روزرسانی", f"job:v:{job.id}"),
        ("⛔️ لغو کمپین", f"job:askcancel:{job.id}") if active else None,
        ("🔁 تلاش مجدد ناموفق‌ها", f"job:retry:{job.id}") if not active and failed else None,
        ("⚠️ ارسال مجدد موارد نامشخص", f"job:askforce:{job.id}")
        if not active and report["counts"].get("ambiguous") else None,
        HOME)


async def show_report(callback: CallbackQuery, c, job_id: int) -> None:
    report = await c.broadcasts.report(job_id)
    await show(callback, report_text(report), report_menu(report))


@router.callback_query(F.data == "job:list")
async def jobs(callback: CallbackQuery, c) -> None:
    rows = [(f"#{job.id} {title[:30]} · {fa(job.status)}", f"job:v:{job.id}")
            for job, title in await c.broadcasts.recent()]
    await show(callback, "کمپین‌های اخیر:" if rows else "هنوز کمپینی ثبت نشده است.",
               kb(*rows, HOME))


@router.callback_query(F.data.startswith("job:v:"))
async def job_view(callback: CallbackQuery, c) -> None:
    await show_report(callback, c, ints(callback, 1)[0])


@router.callback_query(F.data.startswith("job:askcancel:") | F.data.startswith("job:askforce:"))
async def job_ask(callback: CallbackQuery) -> None:
    job_id = ints(callback, 1)[0]
    cancel = "askcancel" in callback.data
    await show(callback, "کمپین لغو شود؟" if cancel else
               "ممکن است پیام تکراری ارسال شود. کانال‌ها را بررسی کرده‌اید؟",
               confirm(f"job:{'cancel' if cancel else 'force'}:{job_id}", f"job:v:{job_id}"))


@router.callback_query(F.data.startswith("job:cancel:") | F.data.startswith("job:retry:")
                       | F.data.startswith("job:force:"))
async def job_action(callback: CallbackQuery, c, admin) -> None:
    job_id = ints(callback, 1)[0]
    action = callback.data.split(":")[1]
    if action == "cancel":
        await c.broadcasts.cancel(admin.telegram_id, job_id)
    else:
        await c.broadcasts.retry_failed(admin.telegram_id, job_id, action == "force")
    await show_report(callback, c, job_id)
