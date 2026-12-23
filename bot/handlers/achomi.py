"""Owner panel for teaching and managing Achomi / Bastaki knowledge."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot.filters.roles import OwnerOnly
from bot.handlers import forms
from bot.handlers.common import args, ask, chunks, fa, ints, show, text_of
from bot.keyboards.common import CANCEL, HOME, confirm, kb, pager
from bot.states.states import Input
from core.constants import Rating
from core.exceptions import NotFound, ValidationError
from language.profiles import BASTAKI, EDITABLE
from language.vocabulary import KINDS, kind_of
from services.scheduling_service import to_local

router = Router(name="achomi")
router.callback_query.filter(F.data.startswith("lang:"), OwnerOnly())
router.message.filter(StateFilter(Input.search_knowledge, Input.import_file), OwnerOnly())

FIELD_FA = {
    "achomi": "جمله‌ی اچمی", "persian": "معنی فارسی", "note": "توضیح", "tone": "لحن",
    "dialect": "گویش", "category": "دسته", "context": "موقعیت استفاده", "source": "منبع",
    "word": "واژه‌ی اچمی", "english": "معنی انگلیسی", "pronunciation": "تلفظ",
    "examples": "جمله‌های نمونه", "formality": "رسمی/غیررسمی",
    "alt_spellings": "املاهای دیگر (با ، جدا کنید)", "related": "عبارت‌های مرتبط",
    "is_preferred": "املای ترجیحی", "wrong": "عبارت نادرست", "correct": "عبارت درست",
    "explanation": "توضیح", "line_a": "جمله‌ی نفر اول", "line_b": "پاسخ نفر دوم"}
PROFILE_FA = {"name": "نام", "language": "زبان", "dialect": "گویش", "region": "منطقه",
              "writing_style": "سبک نوشتار", "tone": "لحن", "formality": "رسمیت",
              "ad_style": "سبک تبلیغاتی", "description": "توضیحات",
              "instructions": "دستورالعمل‌ها", "enabled": "فعال", "uses_ai": "استفاده از AI"}
F_ = forms.Field
SPLIT = lambda raw: [p.strip() for p in raw.replace(",", "،").split("،") if p.strip()]  # noqa: E731


def panel():
    return kb(
        [("➕ نمونه جمله", "lang:add:sample"), ("➕ واژه", "lang:add:word")],
        [("➕ اصطلاح", "lang:add:expression"), ("➕ گفتگو", "lang:add:conversation")],
        ("🔧 اصلاح خروجی هوش مصنوعی", "lang:correct:new"),
        [("⏳ در انتظار بررسی", "lang:status:pending"), ("✅ تأییدشده", "lang:status:approved")],
        [("❌ ردشده", "lang:status:rejected"), ("⚔️ متعارض", "lang:status:conflict")],
        [("🔎 جستجو / ویرایش / حذف", "lang:search"), ("📊 آمار یادگیری", "rep:learning")],
        [("📥 ورود داده", "lang:import"), ("📤 خروجی", "lang:export")],
        [("🌍 پروفایل‌ها و گویش‌ها", "lang:profiles"), ("🧪 آزمایش تولید", "lang:testgen")],
        ("📐 مقایسه با نمونه‌های تأییدشده", "lang:eval"), HOME)


@router.callback_query(F.data == "lang:menu")
async def menu(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(None)
    await show(callback, "🗣 آموزش و حافظه زبان اچمی (گویش پیش‌فرض: بستکی)", panel())


# ---- adding knowledge ---------------------------------------------------------
@router.callback_query(F.data.startswith("lang:add:"))
async def add(callback: CallbackQuery, state: FSMContext) -> None:
    name = args(callback, 1)[0]
    if name not in {"sample", "word", "expression", "conversation"}:
        raise ValidationError("نوع نامعتبر است.")
    await forms.start(callback, state, f"know_{name}")


async def _save(message: Message, c, admin, kind: str, data: dict) -> None:
    data.setdefault("dialect", BASTAKI)
    item = await c.knowledge.add(kind, admin.telegram_id, data, approve=True)
    note = ("⚔️ با دانش تأییدشده‌ی قبلی تعارض دارد؛ تصمیم بگیرید."
            if item.status == "conflict" else "✅ ذخیره و تأیید شد.")
    await message.answer(note, reply_markup=kb(
        ("مشاهده", f"lang:item:{kind}:{item.id}"), ("🗣 پنل آموزش", "lang:menu")))


@forms.register("know_sample", F_("achomi", "جمله‌ی اچمی را دقیقاً همان‌طور که گفته می‌شود بنویسید:"),
                F_("persian", "معنی فارسی:", True), F_("note", "توضیح اضافه:", True),
                F_("category", "دسته:", True), F_("context", "موقعیت استفاده:", True),
                F_("tone", "لحن:", True))
async def submit_sample(message, c, admin, values, **_) -> None:
    await _save(message, c, admin, "sample", values)


@forms.register("know_expression", F_("achomi", "اصطلاح/عبارت اچمی:"),
                F_("persian", "معنی فارسی:"), F_("context", "کجا استفاده می‌شود:", True))
async def submit_expression(message, c, admin, values, **_) -> None:
    await _save(message, c, admin, "sample", {**values, "category": "expression"})


@forms.register("know_word", F_("word", "واژه‌ی اچمی:"), F_("persian", "معنی فارسی:"),
                F_("english", "معنی انگلیسی:", True), F_("pronunciation", "تلفظ:", True),
                F_("examples", "جمله‌ی نمونه:", True), F_("category", "دسته:", True),
                F_("context", "موقعیت استفاده:", True), F_("formality", "رسمی یا غیررسمی:", True),
                F_("alt_spellings", "املاهای دیگر (با «،»):", True),
                F_("related", "عبارت‌های مرتبط:", True))
async def submit_word(message, c, admin, values, **_) -> None:
    await _save(message, c, admin, "word",
                {**values, "alt_spellings": SPLIT(values["alt_spellings"])})


@forms.register("know_conversation", F_("line_a", "نفر اول (اچمی):"),
                F_("line_b", "پاسخ نفر دوم (اچمی):"), F_("persian", "معنی فارسی:", True),
                F_("context", "موقعیت گفتگو:", True))
async def submit_conversation(message, c, admin, values, **_) -> None:
    await _save(message, c, admin, "conversation", values)


# ---- corrections --------------------------------------------------------------
@router.callback_query(F.data.startswith("lang:correct:"))
async def correct(callback: CallbackQuery, state: FSMContext) -> None:
    source = args(callback, 1)[0]
    gen = (await state.get_data()).get("gen") if source == "gen" else None
    if source == "gen" and not gen:
        raise ValidationError("متن تولیدشده‌ای در دسترس نیست.")
    fields_name = "correct_gen" if gen else "correct_new"
    if gen:
        for part in chunks(gen["output"]):
            await callback.message.answer(part, parse_mode=None)
    await forms.start(callback, state, fields_name, gen=gen)


_PAIR = (F_("wrong", "عبارت نادرست را دقیقاً از متن کپی کنید:"), F_("right", "عبارت درست:"),
         F_("explanation", "توضیح:", True))


@forms.register("correct_new", F_("generated", "متن تولیدشده‌ی دارای خطا را بفرستید:"), *_PAIR)
async def submit_correct_new(message, state, values, **_) -> None:
    await _confirm_correction(message, state, values, values["generated"], BASTAKI, None)


@forms.register("correct_gen", *_PAIR)
async def submit_correct_gen(message, state, values, gen, **_) -> None:
    await _confirm_correction(message, state, values, gen["output"], gen["dialect"],
                              gen.get("ad_id"))


async def _confirm_correction(message, state, values, generated, dialect, ad_id) -> None:
    await state.update_data(correction={
        "wrong": values["wrong"], "correct": values["right"],
        "explanation": values["explanation"], "generated_text": generated,
        "dialect": dialect, "advertisement_id": ad_id})
    await message.answer(f"ذخیره شود؟\n❌ {values['wrong']}\n✅ {values['right']}",
                         reply_markup=confirm("lang:savecorr", "lang:menu"))


@router.callback_query(F.data == "lang:savecorr")
async def save_correction(callback: CallbackQuery, state: FSMContext, c, admin) -> None:
    pending = (await state.get_data()).get("correction")
    if not pending:
        raise ValidationError("اصلاحی در انتظار ذخیره نیست.")
    item = await c.corrections.record(admin.telegram_id, approve=True, **pending)
    await state.update_data(correction=None)
    note = ("⚔️ با اصلاح تأییدشده‌ی قبلی تعارض دارد؛ کدام درست است؟"
            if item.status == "conflict" else "✅ اصلاح ذخیره شد و در تولیدهای بعدی استفاده می‌شود.")
    await show(callback, note, kb(("مشاهده", f"lang:item:correction:{item.id}"),
                                  ("🗣 پنل آموزش", "lang:menu")))


# ---- browsing, review, edit ---------------------------------------------------
@router.callback_query(F.data.startswith("lang:status:"))
async def by_status(callback: CallbackQuery) -> None:
    status = args(callback, 1)[0]
    await show(callback, f"نوع دانش ({fa(status)}):", kb(
        *[(spec.label, f"lang:list:{name}:{status}:0") for name, spec in KINDS.items()],
        ("↩️ بازگشت", "lang:menu")))


def title_of(kind: str, item) -> str:
    values = [str(getattr(item, f)) for f in kind_of(kind).required]
    return " ← ".join(values).replace("\n", " ")[:55]


@router.callback_query(F.data.startswith("lang:list:"))
async def listing(callback: CallbackQuery, c) -> None:
    kind, status, page = args(callback, 3)
    items, total = await c.knowledge.list(kind, status, int(page))
    await show(callback, f"{kind_of(kind).label} — {fa(status)} ({total}):", kb(
        *[(title_of(kind, i), f"lang:item:{kind}:{i.id}") for i in items],
        pager(f"lang:list:{kind}:{status}", int(page), total),
        ("➕ افزودن", f"lang:add:{kind}") if kind != "correction" else None,
        ("↩️ بازگشت", "lang:menu")))


async def show_item(callback: CallbackQuery, c, kind: str, item_id: int) -> None:
    item = await c.knowledge.get(kind, item_id)
    lines = [f"{kind_of(kind).label} #{item.id} — {fa(item.status)}"]
    for field in kind_of(kind).fields:
        value = getattr(item, field, None)
        if field != "advertisement_id" and value not in (None, "", [], False):
            shown = "، ".join(value) if isinstance(value, list) else value
            lines.append(f"{FIELD_FA.get(field, field)}: {'بله' if value is True else shown}")
    conflict = getattr(item, "conflicts_with_id", None)
    if item.status == "conflict" and conflict:
        other = await c.knowledge.get("correction", conflict)
        lines.append(f"⚔️ مقدار تأییدشده‌ی فعلی: {other.correct}")
    key = f"{kind}:{item.id}"
    await show(callback, "\n".join(lines), kb(
        [("✅ نسخه‌ی جدید درست است", f"lang:resolve:{key}:1"),
         ("↩️ قبلی بماند", f"lang:resolve:{key}:0")] if item.status == "conflict" else
        [("✅ تأیید", f"lang:review:{key}:1") if item.status != "approved" else None,
         ("❌ رد", f"lang:review:{key}:0") if item.status != "rejected" else None],
        ("⭐️ تغییر وضعیت ترجیحی", f"lang:prefer:{key}") if kind == "word" else None,
        [("✏️ ویرایش", f"lang:fields:{key}"), ("🕘 تاریخچه", f"lang:history:{key}"),
         ("🗑 حذف", f"lang:askdel:{key}")],
        ("↩️ بازگشت", f"lang:list:{kind}:{item.status}:0")))


def _target(callback: CallbackQuery) -> tuple[str, int]:
    parts = callback.data.split(":")
    if len(parts) < 4 or not parts[3].isdigit():
        raise ValidationError("داده‌ی دکمه نامعتبر است.")
    return parts[2], int(parts[3])


@router.callback_query(F.data.startswith("lang:item:"))
async def item_view(callback: CallbackQuery, c) -> None:
    await show_item(callback, c, *_target(callback))


@router.callback_query(F.data.startswith("lang:review:") | F.data.startswith("lang:resolve:"))
async def review(callback: CallbackQuery, c, admin) -> None:
    kind, item_id = _target(callback)
    yes = callback.data.endswith(":1")
    method = (c.knowledge.resolve_conflict if callback.data.startswith("lang:resolve")
              else c.knowledge.review)
    await method(kind, admin.telegram_id, item_id, yes)
    await show_item(callback, c, kind, item_id)


@router.callback_query(F.data.startswith("lang:prefer:"))
async def prefer(callback: CallbackQuery, c, admin) -> None:
    kind, item_id = _target(callback)
    item = await c.knowledge.get("word", item_id)
    await c.knowledge.edit("word", admin.telegram_id, item_id, "is_preferred",
                           not item.is_preferred)
    await show_item(callback, c, kind, item_id)


@router.callback_query(F.data.startswith("lang:fields:"))
async def fields(callback: CallbackQuery) -> None:
    kind, item_id = _target(callback)
    names = [f for f in kind_of(kind).fields
             if f not in ("source", "is_preferred", "advertisement_id")]
    rows = [[(FIELD_FA[n], f"lang:edit:{kind}:{item_id}:{n}") for n in names[i:i + 2]]
            for i in range(0, len(names), 2)]
    await show(callback, "کدام فیلد؟", kb(*rows, ("↩️ بازگشت", f"lang:item:{kind}:{item_id}")))


@router.callback_query(F.data.startswith("lang:edit:"))
async def edit(callback: CallbackQuery, state: FSMContext) -> None:
    kind, item_id = _target(callback)
    await forms.start(callback, state, "know_edit", kind=kind, item_id=item_id,
                      field=callback.data.split(":")[4])


@forms.register("know_edit", F_("value", "مقدار جدید:"))
async def submit_edit(message, c, admin, values, kind, item_id, field, **_) -> None:
    value = SPLIT(values["value"]) if field == "alt_spellings" else values["value"]
    item = await c.knowledge.edit(kind, admin.telegram_id, item_id, field, value)
    await message.answer(f"ذخیره شد ({fa(item.status)}).", reply_markup=kb(
        ("مشاهده", f"lang:item:{kind}:{item_id}")))


@router.callback_query(F.data.startswith("lang:history:"))
async def history(callback: CallbackQuery, c) -> None:
    kind, item_id = _target(callback)
    lines = []
    for row in (await c.knowledge.history(kind, item_id))[-10:]:
        content = " | ".join(str(row.snapshot.get(f, "")) for f in kind_of(kind).required)
        lines.append(f"{to_local(row.created_at, c.settings.tz)} · {row.action} · {content[:100]}")
    await show(callback, "\n".join(lines) or "—",
               kb(("↩️ بازگشت", f"lang:item:{kind}:{item_id}")))


@router.callback_query(F.data.startswith("lang:askdel:"))
async def ask_delete(callback: CallbackQuery) -> None:
    kind, item_id = _target(callback)
    await show(callback, "این دانش حذف شود؟",
               confirm(f"lang:del:{kind}:{item_id}", f"lang:item:{kind}:{item_id}"))


@router.callback_query(F.data.startswith("lang:del:"))
async def delete(callback: CallbackQuery, c, admin) -> None:
    kind, item_id = _target(callback)
    await c.knowledge.delete(kind, admin.telegram_id, item_id)
    await show(callback, "حذف شد.", panel())


@router.callback_query(F.data == "lang:search")
async def search(callback: CallbackQuery, state: FSMContext) -> None:
    await ask(callback, state, Input.search_knowledge, "عبارت مورد جستجو:")


@router.message(Input.search_knowledge)
async def got_search(message: Message, state: FSMContext, c) -> None:
    results = await c.knowledge.search(text_of(message))
    await state.set_state(None)
    await message.answer(f"نتایج ({len(results)}):", reply_markup=kb(
        *[(f"{kind_of(k).label}: {title_of(k, i)}", f"lang:item:{k}:{i.id}") for k, i in results],
        ("↩️ بازگشت", "lang:menu")))


# ---- import / export ------------------------------------------------------------
@router.callback_query(F.data == "lang:export")
async def export(callback: CallbackQuery, c) -> None:
    data = await c.knowledge.export_json()
    await callback.message.answer_document(
        BufferedInputFile(data.encode("utf-8"), "achomi-knowledge.json"))
    await callback.answer()


@router.callback_query(F.data == "lang:import")
async def import_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    await ask(callback, state, Input.import_file,
              "فایل JSON (هم‌قالب خروجی) را بفرستید، یا متنی که هر خط آن "
              "«جمله‌ی اچمی = معنی فارسی» است. موارد وارد‌شده «در انتظار بررسی» می‌مانند.")


@router.message(Input.import_file)
async def got_import(message: Message, state: FSMContext, c, admin, bot) -> None:
    if message.document:
        if (message.document.file_size or 0) > 2_000_000:
            raise ValidationError("فایل بزرگ‌تر از ۲ مگابایت است.")
        buffer = await bot.download(message.document)
        try:
            raw = buffer.read().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValidationError("فایل باید UTF-8 باشد.") from exc
    else:
        raw = text_of(message)
    if not raw.lstrip().startswith("{"):
        rows = []
        for line in filter(None, map(str.strip, raw.splitlines())):
            achomi, _, persian = line.partition("=")
            rows.append({"achomi": achomi.strip(), "persian": persian.strip()})
        import json

        raw = json.dumps({"sample": rows}, ensure_ascii=False)
    added, skipped = await c.knowledge.import_json(admin.telegram_id, raw, BASTAKI)
    await state.set_state(None)
    await message.answer(f"{added} مورد افزوده و {skipped} مورد رد/تکراری شد.",
                         reply_markup=kb(("⏳ بررسی", "lang:status:pending"), HOME))


# ---- profiles ---------------------------------------------------------------
@router.callback_query(F.data == "lang:profiles")
async def profiles(callback: CallbackQuery, c) -> None:
    await show(callback, "پروفایل‌های زبانی:", kb(
        *[(("🟢 " if p.enabled else "⚪️ ") + p.name, f"lang:profile:{p.id}")
          for p in await c.profiles.list()],
        ("➕ پروفایل جدید", "lang:newprofile"), ("↩️ بازگشت", "lang:menu")))


async def show_profile(callback: CallbackQuery, c, profile_id: int) -> None:
    p = await c.profiles.get(profile_id)
    text = "\n".join([f"{p.name} (کد {p.code}، نسخه {p.version})"]
                     + [f"{PROFILE_FA[f]}: {getattr(p, f)}" for f in EDITABLE])
    names = [f for f in EDITABLE if f not in ("enabled", "uses_ai")]
    rows = [[(PROFILE_FA[n], f"lang:pedit:{p.id}:{n}") for n in names[i:i + 3]]
            for i in range(0, len(names), 3)]
    await show(callback, text, kb(
        *rows, ("غیرفعال کردن" if p.enabled else "فعال کردن", f"lang:ptoggle:{p.id}"),
        ("↩️ بازگشت", "lang:profiles")))


@router.callback_query(F.data.startswith("lang:profile:"))
async def profile_view(callback: CallbackQuery, c) -> None:
    await show_profile(callback, c, ints(callback, 1)[0])


@router.callback_query(F.data.startswith("lang:ptoggle:"))
async def profile_toggle(callback: CallbackQuery, c, admin) -> None:
    profile = await c.profiles.get(ints(callback, 1)[0])
    await c.profiles.update(admin.telegram_id, profile.id, "enabled", not profile.enabled)
    await show_profile(callback, c, profile.id)


@router.callback_query(F.data.startswith("lang:pedit:"))
async def profile_edit(callback: CallbackQuery, state: FSMContext) -> None:
    profile_id, field = args(callback, 2)
    await forms.start(callback, state, "profile_edit", profile_id=int(profile_id), field=field)


@forms.register("profile_edit", F_("value", "مقدار جدید:", True))
async def submit_profile_edit(message, c, admin, values, profile_id, field, **_) -> None:
    await c.profiles.update(admin.telegram_id, profile_id, field, values["value"])
    await message.answer("ذخیره شد.", reply_markup=kb(("مشاهده", f"lang:profile:{profile_id}")))


@router.callback_query(F.data == "lang:newprofile")
async def new_profile(callback: CallbackQuery, state: FSMContext) -> None:
    await forms.start(callback, state, "profile_new")


@forms.register("profile_new", F_("code", "کد لاتین (مثل achomi_evaz):"), F_("name", "نام:"),
                F_("language", "زبان:"), F_("dialect", "کد گویش (مثل evazi):", True))
async def submit_profile_new(message, c, admin, values, **_) -> None:
    profile_id = await c.profiles.create(admin.telegram_id, values["code"], values["name"],
                                         values["language"], values["dialect"])
    await message.answer("ساخته شد.", reply_markup=kb(("مشاهده", f"lang:profile:{profile_id}")))


# ---- generation test and evaluation --------------------------------------------
async def _profile_picker(callback: CallbackQuery, c, prefix: str) -> None:
    rows = [(p.name, f"{prefix}:{p.id}") for p in await c.profiles.list(True) if p.uses_ai]
    await show(callback, "پروفایل:", kb(*rows, ("↩️ بازگشت", "lang:menu")))


@router.callback_query(F.data == "lang:testgen")
async def testgen(callback: CallbackQuery, c) -> None:
    await _profile_picker(callback, c, "lang:testwith")


@router.callback_query(F.data.startswith("lang:testwith:"))
async def testwith(callback: CallbackQuery, state: FSMContext) -> None:
    await forms.start(callback, state, "testgen", profile_id=ints(callback, 1)[0])


@forms.register("testgen", F_("text", "متن فارسی برای آزمایش:"))
async def submit_testgen(message, state, c, values, profile_id, **_) -> None:
    output = await c.engine.generate_text(values["text"], profile_id)
    profile = await c.profiles.get(profile_id)
    await state.update_data(gen={"source": values["text"], "output": output,
                                 "dialect": profile.dialect, "ad_id": None})
    for part in chunks(output):
        await message.answer(part, parse_mode=None)
    await message.answer("ارزیابی شما:", reply_markup=kb(
        [("✅ درست", f"fb:rate:{Rating.CORRECT}"), ("🙂 تقریباً", f"fb:rate:{Rating.MOSTLY}")],
        [("❌ نادرست", f"fb:rate:{Rating.INCORRECT}"),
         ("✏️ نیاز به ویرایش", f"fb:rate:{Rating.NEEDS_EDIT}")],
        ("↩️ پنل آموزش", "lang:menu")))


@router.callback_query(F.data == "lang:eval")
async def evaluation(callback: CallbackQuery, c) -> None:
    cases = await c.evaluation.cases()
    lines = [f"جمله‌های آزمون: {len(cases)}", "", "تاریخچه (شباهت نویسه‌ای به پاسخ مرجع است، "
             "نه نمره‌ی مهارت زبانی):"]
    for run in await c.evaluation.history():
        similarity = f"{run['similarity']:.0%}" if run["similarity"] is not None else "—"
        lines.append(
            f"{to_local(run['at'], c.settings.tz)}: شباهت {similarity}، تأیید انسانی "
            f"{run['approved']}/{run['rated']}، بهتر {run['improved']}، بدتر {run['regressed']}، "
            f"خطا {run['errors']}، دانش {run['knowledge']}")
    await show(callback, "\n".join(lines), kb(
        ("➕ جمله‌ی آزمون", "lang:newcase"), ("📋 جمله‌ها", "lang:cases"),
        ("▶️ اجرای آزمون", "lang:askrun"), ("↩️ بازگشت", "lang:menu")))


@router.callback_query(F.data == "lang:newcase")
async def new_case(callback: CallbackQuery, c) -> None:
    await _profile_picker(callback, c, "lang:casewith")


@router.callback_query(F.data.startswith("lang:casewith:"))
async def case_with(callback: CallbackQuery, state: FSMContext) -> None:
    await forms.start(callback, state, "case", profile_id=ints(callback, 1)[0])


@forms.register("case", F_("source", "جمله‌ی ورودی (فارسی):"),
                F_("reference", "پاسخ درست اچمی (تأییدشده توسط شما):"))
async def submit_case(message, c, values, profile_id, **_) -> None:
    await c.evaluation.add_case(values["source"], values["reference"], profile_id)
    await message.answer("ثبت شد.", reply_markup=kb(("📐 ارزیابی", "lang:eval")))


@router.callback_query(F.data == "lang:cases")
async def cases(callback: CallbackQuery, c) -> None:
    await show(callback, "برای حذف، جمله را انتخاب کنید:", kb(
        *[(case.source_text[:50], f"lang:askcase:{case.id}")
          for case in (await c.evaluation.cases())[:30]], ("↩️ بازگشت", "lang:eval")))


@router.callback_query(F.data.startswith("lang:askcase:"))
async def ask_case(callback: CallbackQuery) -> None:
    await show(callback, "این جمله‌ی آزمون حذف شود؟",
               confirm(f"lang:delcase:{ints(callback, 1)[0]}", "lang:cases"))


@router.callback_query(F.data.startswith("lang:delcase:"))
async def delete_case(callback: CallbackQuery, c) -> None:
    await c.evaluation.remove_case(ints(callback, 1)[0])
    await evaluation(callback, c)


@router.callback_query(F.data == "lang:askrun")
async def ask_run(callback: CallbackQuery, c) -> None:
    await show(callback, f"{len(await c.evaluation.cases())} درخواست به Gemini ارسال می‌شود.",
               confirm("lang:run", "lang:eval"))


@router.callback_query(F.data == "lang:run")
async def run(callback: CallbackQuery, c) -> None:
    await show(callback, "⏳ در حال اجرا...")
    run_id = await c.evaluation.run()
    for result, case in await c.evaluation.results(run_id):
        body = result.output or f"خطا: {result.error}"
        score = f"{result.similarity:.0%}" if result.similarity is not None else "—"
        await callback.message.answer(
            f"ورودی: {case.source_text}\nمرجع: {case.reference_text}\nخروجی: {body}\n"
            f"شباهت: {score}"[:4000], parse_mode=None,
            reply_markup=kb([("✅", f"lang:erate:{result.id}:{Rating.CORRECT}"),
                             ("🙂", f"lang:erate:{result.id}:{Rating.MOSTLY}"),
                             ("❌", f"lang:erate:{result.id}:{Rating.INCORRECT}")])
            if result.output else None)
    await callback.message.answer("پایان آزمون.", reply_markup=kb(("📐 تاریخچه", "lang:eval")))


@router.callback_query(F.data.startswith("lang:erate:"))
async def erate(callback: CallbackQuery, c) -> None:
    result_id, rating = args(callback, 2)
    await c.evaluation.rate(int(result_id), Rating(rating))
    await callback.answer("ثبت شد.")
