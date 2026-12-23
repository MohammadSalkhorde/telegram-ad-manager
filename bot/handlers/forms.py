"""A tiny multi-step text form used by the management screens."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.handlers.common import ask, show, text_of
from bot.keyboards.common import CANCEL, kb
from bot.states.states import Input

router = Router(name="forms")


@dataclass(frozen=True)
class Field:
    name: str
    prompt: str
    optional: bool = False
    secret: bool = False


@dataclass(frozen=True)
class Form:
    fields: tuple[Field, ...]
    submit: Callable[..., Awaitable[None]]
    owner_only: bool = True


FORMS: dict[str, Form] = {}


def register(name: str, *fields: Field, owner_only: bool = True):
    def decorator(func):
        FORMS[name] = Form(fields, func, owner_only)
        return func

    return decorator


def _prompt(field: Field) -> str:
    return field.prompt + ("\n(برای رد شدن «-» بفرستید)" if field.optional else "")


async def start(event, state: FSMContext, name: str, **extra) -> None:
    await state.clear()
    await ask(event, state, Input.form, _prompt(FORMS[name].fields[0]),
              form=name, step=0, values={}, extra=extra)


@router.message(Input.form)
async def on_value(message: Message, state: FSMContext, c, admin) -> None:
    data = await state.get_data()
    form = FORMS[data["form"]]
    if form.owner_only:
        await c.admins.require(admin.telegram_id, owner=True)
    field = form.fields[data["step"]]
    value = text_of(message)
    if field.secret:
        await message.delete()
    values = data["values"]
    values[field.name] = "" if field.optional and value.strip() == "-" else value
    step = data["step"] + 1
    if step < len(form.fields):
        await state.update_data(step=step, values=values)
        await show(message, _prompt(form.fields[step]), kb(CANCEL))
        return
    await state.set_state(None)
    await form.submit(message=message, state=state, c=c, admin=admin, values=values,
                      **data["extra"])
