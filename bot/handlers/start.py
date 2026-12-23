"""Start, cancel and main menu."""
from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext

from bot.handlers.common import show
from bot.keyboards.common import main_menu

router = Router(name="start")
WELCOME = "به سامانه‌ی مدیریت تبلیغات خوش آمدید. یک گزینه را انتخاب کنید:"


@router.message(CommandStart())
@router.message(Command("menu", "cancel"))
@router.callback_query(F.data.in_({"menu:home", "menu:cancel"}))
async def home(event, state: FSMContext, admin) -> None:
    await state.clear()
    await show(event, WELCOME, main_menu(admin.is_owner))
