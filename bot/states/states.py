from aiogram.fsm.state import State, StatesGroup


class AdFlow(StatesGroup):
    title = State()
    collect = State()
    rename = State()
    manual = State()
    buttons = State()


class Publish(StatesGroup):
    selecting = State()
    when = State()
    reschedule = State()


class Input(StatesGroup):
    form = State()
    search_ads = State()
    search_channels = State()
    register_channel = State()
    search_knowledge = State()
    import_file = State()
    corrected_text = State()
