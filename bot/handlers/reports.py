"""Statistics and owner system settings. All figures come from the database."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery

from bot.handlers.common import fa, show
from bot.keyboards.common import HOME, kb
from database.repositories.repos import ActivityRepo
from services.scheduling_service import to_local

router = Router(name="reports")


@router.callback_query(F.data == "rep:menu")
async def menu(callback: CallbackQuery, c, admin) -> None:
    ads, ch = await c.reports.advertisements(), await c.reports.channels()
    b = await c.reports.broadcasts()
    targets = b["targets"]
    lines = [
        "📊 تبلیغات", f"کل: {ads['total']}",
        *[f"{fa(k)}: {v}" for k, v in ads.items() if k != "total"],
        "", "📡 کانال‌ها", f"کل: {ch['total']} · فعال: {ch['active']} · غیرفعال: {ch['inactive']}",
        f"بدون مجوز ارسال: {ch['no_permission']}",
        f"کل تحویل‌های موفق: {ch['successful_deliveries']}",
        "", "📤 کمپین‌ها", f"کل: {b['campaigns']}",
        f"موفق: {targets.get('success', 0)} · ناموفق: "
        f"{targets.get('failed', 0) + targets.get('partial', 0)} · در انتظار: "
        f"{targets.get('pending', 0) + targets.get('sending', 0)} · نامشخص: "
        f"{targets.get('ambiguous', 0)}",
        f"میانگین زمان تحویل: {b['avg_seconds'] if b['avg_seconds'] is not None else '—'} ثانیه"]
    await show(callback, "\n".join(lines), kb(
        [("🤖 آمار Gemini", "rep:gemini"), ("🗣 آمار یادگیری", "rep:learning")]
        if admin.is_owner else None, HOME))


@router.callback_query(F.data == "rep:gemini")
async def gemini(callback: CallbackQuery, c, admin) -> None:
    await c.admins.require(admin.telegram_id, owner=True)
    g = await c.reports.gemini()
    lines = [f"درخواست‌ها: {g['requests']}", f"موفق: {g['success']} · ناموفق: {g['failed']}",
             f"خطای سهمیه/نرخ: {g['quota_errors']}", f"درخواست پس از تعویض کلید: {g['failovers']}",
             *[f"🔑 {name}: {total} درخواست، {ok} موفق" for name, total, ok in g["keys"]]]
    await show(callback, "\n".join(lines), kb(("↩️ بازگشت", "rep:menu")))


@router.callback_query(F.data == "rep:learning")
async def learning(callback: CallbackQuery, c, admin) -> None:
    await c.admins.require(admin.telegram_id, owner=True)
    d = await c.reports.learning()
    lines = [f"جمله‌های تأییدشده: {d['samples']}", f"واژگان: {d['words']}",
             f"اصلاح‌ها: {d['corrections']}", f"گفتگوها: {d['conversations']}",
             f"جمله‌های آزمون: {d['test_cases']}", f"بازخوردها: {d['feedback']}",
             "", "نرخ تأیید انسانی به تفکیک ماه (میلادی):",
             *[f"{m}: {good or 0}/{total} ({(good or 0) / total:.0%})"
               for m, total, good in d["monthly"]]]
    await show(callback, "\n".join(lines), kb(("📐 مقایسه‌ی تاریخی", "lang:eval"), HOME))


@router.callback_query(F.data.startswith("sys:"))
async def system(callback: CallbackQuery, c, admin) -> None:
    await c.admins.require(admin.telegram_id, owner=True)
    if callback.data == "sys:backup":
        path = await c.db.backup(c.db.path.parent / "backups")
        async with c.db.session() as s:
            await ActivityRepo(s).record(admin.telegram_id, "backup.create", path.name)
        await show(callback, f"💾 پشتیبان ساخته شد:\n{path.name}", kb(("↩️ بازگشت", "sys:menu")))
    elif callback.data == "sys:log":
        async with c.db.session() as s:
            rows = await ActivityRepo(s).all(order=ActivityRepo.model.id.desc(), limit=20)
        await show(callback, "\n".join(
            f"{to_local(r.created_at, c.settings.tz)} · {r.actor_id} · {r.action} {r.details[:60]}"
            for r in rows) or "—", kb(("↩️ بازگشت", "sys:menu")))
    else:
        await show(callback, f"⚙️ منطقه‌ی زمانی: {c.settings.timezone}\n"
                             f"ارسال هم‌زمان: {c.settings.broadcast_concurrency}\n"
                             "سایر تنظیمات در فایل .env است.",
                   kb(("💾 پشتیبان‌گیری", "sys:backup"), ("🧾 گزارش فعالیت‌ها", "sys:log"), HOME))
