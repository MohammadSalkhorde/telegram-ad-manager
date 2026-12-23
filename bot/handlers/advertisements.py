"""Advertisement creation, editing, AI formatting and approval."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.handlers.common import args, ask, chunks, fa, ints, show, text_of
from bot.keyboards.common import CANCEL, HOME, confirm, kb, pager
from bot.states.states import AdFlow, Input
from core.constants import Rating
from core.exceptions import ValidationError
from integrations.telegram.sender import build_payload, send_unit, split_units
from language.engine import sources_from_ad
from language.profiles import BASTAKI
from services.media_service import extract_content, parse_buttons

router = Router(name="advertisements")
RATINGS = [("✅ درست", Rating.CORRECT), ("🙂 تقریباً درست", Rating.MOSTLY),
           ("❌ نادرست", Rating.INCORRECT), ("✏️ نیاز به ویرایش", Rating.NEEDS_EDIT)]
TYPE_FA = {"text": "متن", "photo": "عکس", "video": "ویدیو", "audio": "موسیقی/صدا",
           "voice": "پیام صوتی", "video_note": "ویدیوی گرد", "document": "فایل",
           "animation": "گیف"}


def ad_menu(ad):
    a = ad.id
    if ad.deleted_at or ad.status == "archived":
        return kb(("♻️ بازیابی", f"ad:restore:{a}"), ("👁 پیش‌نمایش", f"ad:preview:{a}"), HOME)
    return kb(
        [("👁 پیش‌نمایش", f"ad:preview:{a}"), ("🧩 مدیریت پیام‌ها", f"ad:msgs:{a}")],
        [("➕ افزودن پیام", f"ad:more:{a}"), ("✏️ تغییر عنوان", f"ad:rename:{a}")],
        [("🤖 قالب‌بندی هوشمند", f"ad:ai:{a}"), ("✅ تأیید و ذخیره", f"ad:ready:{a}")],
        [("📤 انتشار", f"pub:start:{a}"), ("📅 زمان‌بندی", f"pub:sched:{a}")],
        [("📋 کپی", f"ad:dup:{a}"), ("🧾 ذخیره قالب", f"ad:tpl:{a}")],
        ("🗣 ذخیره به‌عنوان نمونه اچمی", f"ad:learn:{a}"),
        [("🗄 بایگانی", f"ad:askarch:{a}"), ("🗑 حذف", f"ad:askdel:{a}")],
        HOME)


async def show_ad(event, c, ad_id: int) -> None:
    ad = await c.ads.get(ad_id)
    lines = [f"📝 {ad.title}", f"وضعیت: {fa(ad.status)}" + (" (حذف‌شده)" if ad.deleted_at else ""),
             f"تعداد پیام‌ها: {len(ad.messages)}"]
    for number, m in enumerate(sorted(ad.messages, key=lambda x: x.position), 1):
        preview = (m.effective_text or "").replace("\n", " ")[:60]
        lines.append(f"{number}. {TYPE_FA[m.content_type]} {preview}")
    await show(event, "\n".join(lines), ad_menu(ad))


@router.callback_query(F.data == "ad:new")
async def new_ad(callback: CallbackQuery, state: FSMContext, c) -> None:
    await state.clear()
    templates = await c.ads.templates()
    await state.set_state(AdFlow.title)
    await show(callback, "عنوان تبلیغ را بفرستید (یا یک قالب آماده انتخاب کنید):",
               kb(*[(f"🧾 {t.name}", f"ad:fromtpl:{t.id}") for t in templates[:8]], CANCEL))


@router.callback_query(F.data.startswith("ad:fromtpl:"))
async def from_template(callback: CallbackQuery, state: FSMContext, c, admin) -> None:
    ad = await c.ads.from_template(admin.telegram_id, ints(callback, 1)[0])
    await state.clear()
    await show_ad(callback, c, ad.id)


@router.message(AdFlow.title)
async def got_title(message: Message, state: FSMContext, c, admin) -> None:
    ad = await c.ads.create(admin.telegram_id, text_of(message))
    await ask(message, state, AdFlow.collect,
              "پیام اول تبلیغ را بفرستید (متن، عکس، ویدیو، صدا، فایل و ...):", ad_id=ad.id)


def collect_menu(ad_id: int):
    return kb(("✅ پایان دریافت پیام‌ها", f"ad:done:{ad_id}"),
              ("🧩 حذف/ترتیب پیام‌ها", f"ad:msgs:{ad_id}"),
              ("✖️ توقف (پیش‌نویس می‌ماند)", "menu:cancel"))


@router.message(AdFlow.collect)
async def got_content(message: Message, state: FSMContext, c) -> None:
    data = await state.get_data()
    ad_id = data["ad_id"]
    content = extract_content(message)
    await c.ads.add_message(ad_id, content)
    group = content.media_group_id
    if group and data.get("group") == group:
        return  # one confirmation per album
    await state.update_data(group=group)
    await message.answer("ثبت شد. پیام بعدی را بفرستید یا «پایان» را بزنید.",
                         reply_markup=collect_menu(ad_id))


@router.callback_query(F.data.startswith("ad:done:") | F.data.startswith("ad:v:"))
async def view(callback: CallbackQuery, state: FSMContext, c) -> None:
    await state.set_state(None)
    await show_ad(callback, c, ints(callback, 1)[0])


@router.callback_query(F.data.startswith("ad:more:"))
async def more(callback: CallbackQuery, state: FSMContext) -> None:
    ad_id = ints(callback, 1)[0]
    await state.set_state(AdFlow.collect)
    await state.update_data(ad_id=ad_id, group=None)
    await show(callback, "پیام‌های جدید را بفرستید.", collect_menu(ad_id))


@router.callback_query(F.data.startswith("ad:preview:"))
async def preview(callback: CallbackQuery, c, bot) -> None:
    ad = await c.ads.get(ints(callback, 1)[0])
    await callback.answer()
    for unit in split_units(build_payload(ad.messages)):
        await send_unit(bot, callback.message.chat.id, unit)
    await callback.message.answer("پایان پیش‌نمایش.", reply_markup=ad_menu(ad))


# ---- message management ---------------------------------------------------
async def show_messages(callback: CallbackQuery, c, ad_id: int) -> None:
    ad = await c.ads.get(ad_id)
    rows, lines = [], [f"پیام‌های «{ad.title}»:"]
    for number, m in enumerate(sorted(ad.messages, key=lambda x: x.position), 1):
        lines.append(f"{number}. {TYPE_FA[m.content_type]}: {(m.effective_text or '—')[:80]}")
        rows.append([(f"⬆️{number}", f"ad:up:{ad_id}:{m.id}"),
                     (f"⬇️{number}", f"ad:down:{ad_id}:{m.id}"),
                     (f"✏️{number}", f"ad:edit:{ad_id}:{m.id}"),
                     (f"🔘{number}", f"ad:btn:{ad_id}:{m.id}"),
                     (f"🗑{number}", f"ad:askrm:{ad_id}:{m.id}")])
    await show(callback, "\n".join(lines), kb(*rows[:40], ("↩️ بازگشت", f"ad:v:{ad_id}")))


@router.callback_query(F.data.startswith("ad:msgs:"))
async def messages(callback: CallbackQuery, c) -> None:
    await show_messages(callback, c, ints(callback, 1)[0])


@router.callback_query(F.data.startswith("ad:up:") | F.data.startswith("ad:down:"))
async def move(callback: CallbackQuery, c) -> None:
    ad_id, message_id = ints(callback, 2)
    await c.ads.move_message(ad_id, message_id, -1 if callback.data.startswith("ad:up") else 1)
    await show_messages(callback, c, ad_id)


@router.callback_query(F.data.startswith("ad:askrm:"))
async def ask_remove(callback: CallbackQuery) -> None:
    ad_id, message_id = ints(callback, 2)
    await show(callback, "این پیام حذف شود؟",
               confirm(f"ad:rm:{ad_id}:{message_id}", f"ad:msgs:{ad_id}"))


@router.callback_query(F.data.startswith("ad:rm:"))
async def remove(callback: CallbackQuery, c) -> None:
    ad_id, message_id = ints(callback, 2)
    await c.ads.remove_message(ad_id, message_id)
    await show_messages(callback, c, ad_id)


@router.callback_query(F.data.startswith("ad:edit:"))
async def edit(callback: CallbackQuery, state: FSMContext, c) -> None:
    ad_id, message_id = ints(callback, 2)
    ad = await c.ads.get(ad_id)
    message = next((m for m in ad.messages if m.id == message_id), None)
    if message is None:
        raise ValidationError("پیام پیدا نشد.")
    if message.effective_text:
        await callback.message.answer(message.effective_text, parse_mode=None)
    await state.set_state(AdFlow.manual)
    await state.update_data(ad_id=ad_id, message_id=message_id)
    await callback.message.answer("متن نهایی جدید را بفرستید (متن اصلی حفظ می‌شود):",
                                  reply_markup=kb(CANCEL))
    await callback.answer()


@router.message(AdFlow.manual)
async def got_manual(message: Message, state: FSMContext, c) -> None:
    data = await state.get_data()
    entities = [e.model_dump(mode="json", exclude_none=True)
                for e in message.entities or []] or None
    await c.ads.set_manual(data["ad_id"], data["message_id"], text_of(message), entities)
    await state.set_state(None)
    await show_ad(message, c, data["ad_id"])


@router.callback_query(F.data.startswith("ad:btn:"))
async def buttons(callback: CallbackQuery, state: FSMContext) -> None:
    ad_id, message_id = ints(callback, 2)
    await ask(callback, state, AdFlow.buttons,
              "هر ردیف در یک خط: «متن | https://نشانی». برای چند دکمه در یک ردیف از && استفاده "
              "کنید. برای حذف دکمه‌ها «-» بفرستید.", ad_id=ad_id, message_id=message_id)


@router.message(AdFlow.buttons)
async def got_buttons(message: Message, state: FSMContext, c) -> None:
    data = await state.get_data()
    raw = text_of(message)
    await c.ads.set_buttons(data["ad_id"], data["message_id"],
                            None if raw.strip() == "-" else parse_buttons(raw))
    await state.set_state(None)
    await show_ad(message, c, data["ad_id"])


@router.callback_query(F.data.startswith("ad:rename:"))
async def rename(callback: CallbackQuery, state: FSMContext) -> None:
    await ask(callback, state, AdFlow.rename, "عنوان جدید:", ad_id=ints(callback, 1)[0])


@router.message(AdFlow.rename)
async def got_rename(message: Message, state: FSMContext, c) -> None:
    ad_id = (await state.get_data())["ad_id"]
    await c.ads.set_title(ad_id, text_of(message))
    await state.set_state(None)
    await show_ad(message, c, ad_id)


# ---- lifecycle ------------------------------------------------------------
@router.callback_query(F.data.startswith("ad:ready:"))
async def ready(callback: CallbackQuery, c, admin) -> None:
    ad_id = ints(callback, 1)[0]
    await c.ads.mark_ready(admin.telegram_id, ad_id)
    await show_ad(callback, c, ad_id)


@router.callback_query(F.data.startswith("ad:dup:"))
async def duplicate(callback: CallbackQuery, c, admin) -> None:
    ad = await c.ads.duplicate(admin.telegram_id, ints(callback, 1)[0])
    await show_ad(callback, c, ad.id)


@router.callback_query(F.data.startswith("ad:tpl:"))
async def template(callback: CallbackQuery, c, admin) -> None:
    await c.ads.save_template(admin.telegram_id, ints(callback, 1)[0])
    await callback.answer("قالب ذخیره شد.", show_alert=True)


@router.callback_query(F.data.startswith("ad:askarch:") | F.data.startswith("ad:askdel:"))
async def ask_destroy(callback: CallbackQuery) -> None:
    ad_id = ints(callback, 1)[0]
    action = "arch" if callback.data.startswith("ad:askarch") else "del"
    await show(callback, "مطمئنید؟ زمان‌بندی‌های این تبلیغ لغو می‌شوند.",
               confirm(f"ad:{action}:{ad_id}", f"ad:v:{ad_id}"))


@router.callback_query(F.data.startswith("ad:arch:") | F.data.startswith("ad:del:")
                       | F.data.startswith("ad:restore:"))
async def lifecycle(callback: CallbackQuery, c, admin) -> None:
    ad_id = ints(callback, 1)[0]
    action = callback.data.split(":")[1]
    method = {"arch": c.ads.archive, "del": c.ads.soft_delete, "restore": c.ads.restore}[action]
    await method(admin.telegram_id, ad_id)
    await show_ad(callback, c, ad_id)


# ---- lists ----------------------------------------------------------------
FILTERS = {"all": None, "ready": ["ready"], "draft": ["draft", "pending_approval"],
           "done": ["completed", "partially_completed"], "failed": ["failed"],
           "archived": ["archived"], "deleted": None}


async def show_list(event, c, kind: str, page: int, query: str = "") -> None:
    if kind not in FILTERS:
        raise ValidationError("فیلتر نامعتبر است.")
    ads, total = await c.ads.search(page, FILTERS[kind], query, deleted=kind == "deleted")
    rows = [(f"{ad.title[:40]} · {fa(ad.status)}", f"ad:v:{ad.id}") for ad in ads]
    await show(event, f"تبلیغات ({total}):", kb(
        *rows, pager(f"ad:list:{kind}", page, total) if not query else None,
        [("همه", "ad:list:all:0"), ("آماده", "ad:list:ready:0"), ("پیش‌نویس", "ad:list:draft:0")],
        [("ارسال‌شده", "ad:list:done:0"), ("ناموفق", "ad:list:failed:0")],
        [("بایگانی", "ad:list:archived:0"), ("حذف‌شده", "ad:list:deleted:0")],
        ("🔎 جستجو", "ad:search"), HOME))


@router.callback_query(F.data.startswith("ad:list:"))
async def listing(callback: CallbackQuery, c) -> None:
    kind, page = args(callback, 2)
    await show_list(callback, c, kind, int(page))


@router.callback_query(F.data == "ad:search")
async def search(callback: CallbackQuery, state: FSMContext) -> None:
    await ask(callback, state, Input.search_ads, "بخشی از عنوان را بفرستید:")


@router.message(Input.search_ads)
async def got_search(message: Message, state: FSMContext, c) -> None:
    query = text_of(message)
    await state.set_state(None)
    await show_list(message, c, "all", 0, query)


# ---- AI formatting and feedback --------------------------------------------
@router.callback_query(F.data.startswith("ad:ai:"))
async def choose_profile(callback: CallbackQuery, c) -> None:
    ad_id = ints(callback, 1)[0]
    profiles = await c.profiles.list(enabled_only=True)
    await show(callback, "پروفایل زبانی را انتخاب کنید:", kb(
        *[(p.name, f"ad:gen:{ad_id}:{p.id}") for p in profiles],
        ("✏️ ویرایش دستی", f"ad:msgs:{ad_id}"), ("↩️ بازگشت", f"ad:v:{ad_id}")))


@router.callback_query(F.data.startswith("ad:gen:"))
async def generate(callback: CallbackQuery, state: FSMContext, c) -> None:
    ad_id, profile_id = ints(callback, 2)
    profile = await c.profiles.get(profile_id)
    if not profile.uses_ai:
        await c.ads.choose(ad_id, "original")
        await show_ad(callback, c, ad_id)
        return
    await show(callback, "⏳ در حال پردازش...")
    ad = await c.ads.get(ad_id)
    sources = sources_from_ad(ad)
    texts = await c.engine.generate_for_ad(ad, profile_id)  # no transaction held
    await c.ads.set_generated(ad_id, texts, profile_id)
    original = "\n\n".join(s.text for s in sources)
    generated = "\n\n".join(texts[s.index] for s in sources)
    for title, body in (("📄 متن اصلی:", original), ("🤖 متن تولیدشده:", generated)):
        for part in chunks(f"{title}\n{body}"):
            await callback.message.answer(part, parse_mode=None)
    await state.update_data(gen={"source": original, "output": generated, "ad_id": ad_id,
                                 "dialect": profile.dialect})
    await callback.message.answer(
        "کدام نسخه استفاده شود؟ (هوش مصنوعی ممکن است اشتباه کند؛ حتماً بررسی کنید.)",
        reply_markup=kb([("🤖 نسخه‌ی تولیدشده", f"ad:use:{ad_id}:ai"),
                         ("📄 متن اصلی", f"ad:use:{ad_id}:original")],
                        ("✏️ ویرایش دستی", f"ad:msgs:{ad_id}"),
                        [(t, f"fb:rate:{r.value}") for t, r in RATINGS[:2]],
                        [(t, f"fb:rate:{r.value}") for t, r in RATINGS[2:]]))


@router.callback_query(F.data.startswith("ad:use:"))
async def use_version(callback: CallbackQuery, c, admin) -> None:
    raw_id, source = args(callback, 2)
    await c.ads.choose(int(raw_id), source)
    await c.ads.mark_ready(admin.telegram_id, int(raw_id))
    await show_ad(callback, c, int(raw_id))


@router.callback_query(F.data.startswith("fb:rate:"))
async def rate(callback: CallbackQuery, state: FSMContext, c, admin) -> None:
    rating = Rating(args(callback, 1)[0])
    gen = (await state.get_data()).get("gen")
    if not gen:
        raise ValidationError("متن تولیدشده‌ای برای بازخورد وجود ندارد.")
    feedback_id = await c.feedback.submit(admin.telegram_id, rating, gen["source"],
                                          gen["output"], gen["dialect"], gen.get("ad_id"))
    if rating in (Rating.CORRECT, Rating.MOSTLY):
        await callback.answer("بازخورد ثبت شد.", show_alert=True)
        return
    await state.update_data(feedback_id=feedback_id)
    await callback.message.answer(
        "بازخورد ثبت شد.", reply_markup=kb(
            ("✏️ ارسال متن اصلاح‌شده", "fb:edit:0"),
            ("🔧 ثبت اصلاح یک عبارت", "lang:correct:gen") if gen["dialect"] and admin.is_owner else None))
    await callback.answer()


@router.callback_query(F.data == "fb:edit:0")
async def edit_output(callback: CallbackQuery, state: FSMContext) -> None:
    await ask(callback, state, Input.corrected_text, "متن کامل اصلاح‌شده را بفرستید:")


@router.message(Input.corrected_text)
async def got_corrected(message: Message, state: FSMContext, c, admin) -> None:
    data = await state.get_data()
    item = await c.feedback.save_corrected(admin.telegram_id, data["feedback_id"],
                                           text_of(message), approve=admin.is_owner)
    await state.set_state(None)
    note = "" if item is None else (
        "\nبه‌عنوان نمونه‌ی تأییدشده ذخیره شد." if admin.is_owner
        else "\nبرای تأیید مالک ذخیره شد.")
    gen = data.get("gen") or {}
    await message.answer("متن اصلاح‌شده ثبت شد." + note, reply_markup=kb(
        ("📝 بازگشت به تبلیغ", f"ad:v:{gen['ad_id']}") if gen.get("ad_id") else None, HOME))


@router.callback_query(F.data.startswith("ad:learn:"))
async def learn(callback: CallbackQuery, c) -> None:
    ad = await c.ads.get(ints(callback, 1)[0])
    body = "\n\n".join(m.effective_text for m in ad.messages if m.effective_text)
    if not body:
        raise ValidationError("این تبلیغ متنی ندارد.")
    await show(callback, f"این متن به‌عنوان نمونه‌ی زبان اچمی (بستکی) ذخیره شود؟\n\n{body[:3000]}",
               confirm(f"ad:learnok:{ad.id}", f"ad:v:{ad.id}"))


@router.callback_query(F.data.startswith("ad:learnok:"))
async def learn_confirmed(callback: CallbackQuery, c, admin) -> None:
    ad = await c.ads.get(ints(callback, 1)[0])
    for message in ad.messages:
        if message.effective_text:
            await c.knowledge.add("sample", admin.telegram_id, {
                "achomi": message.effective_text, "dialect": BASTAKI, "source": "advertisement",
                "category": "advertisement",
                "persian": message.text if message.final_source == "ai" else ""},
                approve=admin.is_owner)
    await callback.answer("ذخیره شد." if admin.is_owner else "برای تأیید مالک ذخیره شد.",
                          show_alert=True)
    await show_ad(callback, c, ad.id)
