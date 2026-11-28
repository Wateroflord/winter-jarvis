import pytest

from jarvis.router import match, yes_no


def m(text):
    i = match(text)
    return (i.name, i.args) if i else None


@pytest.mark.parametrize("text,name,args", [
    ("сколько времени", "time", {}),
    ("который час", "time", {}),
    ("скільки зараз часу", "time", {}),
    ("котра година", "time", {}),
    ("какое сегодня число", "date", {}),
    ("який сьогодні день", "date", {}),
    ("открой стим", "open", {"name": "стим"}),
    ("запусти дискорд пожалуйста", "open", {"name": "дискорд"}),
    ("відкрий телеграм", "open", {"name": "телеграм"}),
    ("открой ютуб", "open", {"name": "ютуб"}),
    ("включи майнкрафт", "open", {"name": "майнкрафт"}),
    ("закрой хром", "close", {"name": "хром"}),
    ("громкость 50", "volume", {"action": "set", "level": 50}),
    ("сделай громкость на тридцать", "volume", {"action": "set", "level": 30}),
    ("гучність двадцять пять", "volume", {"action": "set", "level": 25}),
    ("громкость на максимум", "volume", {"action": "set", "level": 100}),
    ("громче", "volume", {"action": "up", "step": 10}),
    ("сделай погромче на 20", "volume", {"action": "up", "step": 20}),
    ("тише", "volume", {"action": "down", "step": 10}),
    ("тихіше", "volume", {"action": "down", "step": 10}),
    ("выключи звук", "volume", {"action": "mute"}),
    ("включи звук", "volume", {"action": "unmute"}),
    ("пауза", "media", {"action": "pause"}),
    ("поставь на паузу", "media", {"action": "pause"}),
    ("продолжи", "media", {"action": "play"}),
    ("включи музыку", "media", {"action": "play"}),
    ("следующий трек", "media", {"action": "next"}),
    ("дальше", "media", {"action": "next"}),
    ("наступна пісня", "media", {"action": "next"}),
    ("предыдущий трек", "media", {"action": "prev"}),
    ("что сейчас играет", "media", {"action": "now"}),
    ("поставь таймер на 5 минут", "timer", {"seconds": 300, "label": ""}),
    ("засеки десять минут", "timer", {"seconds": 600, "label": ""}),
    ("напомни через 20 минут выключить духовку", "timer", {"seconds": 1200, "label": "выключить духовку"}),
    ("нагадай через годину що треба подзвонити мамі", "timer", {"seconds": 3600, "label": "треба подзвонити мамі"}),
    ("поставь таймер", "timer_ask", {}),
    ("отмени таймер", "timer_cancel", {}),
    ("сколько осталось", "timer_left", {}),
    ("сделай скриншот", "screenshot", {}),
    ("скрин", "screenshot", {}),
    ("заблокируй компьютер", "lock", {}),
    ("выключи компьютер", "power", {"action": "shutdown"}),
    ("вимкни пк", "power", {"action": "shutdown"}),
    ("перезагрузи компьютер", "power", {"action": "restart"}),
    ("спящий режим", "power", {"action": "sleep"}),
    ("найди рецепт блинов", "search", {"query": "рецепт блинов", "site": "google"}),
    ("загугли погоду в кракове", "search", {"query": "погоду в кракове", "site": "google"}),
    ("найди на ютубе обзор бг3", "search", {"query": "обзор бг3", "site": "youtube"}),
    ("включи лофи на ютубе", "search", {"query": "лофи", "site": "youtube"}),
    ("настрой интерфейс", "hud", {"action": "edit"}),
    ("скрой интерфейс", "hud", {"action": "hide"}),
    ("покажи худ", "hud", {"action": "show"}),
    ("скрой часы", "hud", {"action": "widget", "widget": "clock", "show": False}),
    ("покажи видеокарту", "hud", {"action": "widget", "widget": "gpu", "show": True}),
    ("что пишут в чате", "chat", {}),
    ("есть новые сообщения", "chat", {}),
    ("какая температура видеокарты", "status", None),
    ("как там система", "status", None),
    ("стоп", "stop", {}),
    ("хватит", "stop", {}),
    ("спасибо", "thanks", {}),
    ("привет", "hello", {}),
    ("что ты умеешь", "who", {}),
    ("открой свои настройки", "settings", {}),
    ("перестань слушать", "listen_off", {}),
    ("не слушай", "listen_off", {}),
    ("выключи микрофон", "listen_off", {}),
    ("включи микрофон", "listen_on", {}),
])
def test_match(text, name, args):
    got = m(text)
    assert got is not None, text
    assert got[0] == name, (text, got)
    if args is not None:
        assert got[1] == args, (text, got)


@pytest.mark.parametrize("text", [
    "расскажи анекдот",
    "как сделать лук в майнкрафте",
    "почему небо голубое",
    "напиши стих про зиму",
])
def test_goes_to_llm(text):
    assert match(text) is None, m(text)


def test_yes_no():
    assert yes_no("да") is True
    assert yes_no("Да, давай.") is True
    assert yes_no("нет") is False
    assert yes_no("не надо") is False
    assert yes_no("открой стим") is None


@pytest.mark.parametrize("text,name,args", [
    ("открой чат", "chat_open", {}),
    ("запомни что меня зовут макс", "remember", {"text": "меня зовут макс"}),
    ("запам'ятай, що я люблю піцу", "remember", {"text": "я люблю піцу"}),
    ("забудь про пиццу", "forget", {"text": "пиццу"}),
    ("что ты обо мне знаешь", "memory", {}),
    ("какая погода", "weather", {"city": "", "days": 1}),
    ("какая погода в кракове", "weather", {"city": "кракове", "days": 1}),
    ("яка погода у львові на тиждень", "weather", {"city": "львові", "days": 7}),
    ("будет ли дождь завтра", "weather", None),
    ("выключи компьютер через 30 минут", "shutdown_timer", {"seconds": 1800}),
    ("отмени выключение", "shutdown_cancel", {}),
    ("не выключай компьютер", "shutdown_cancel", {}),
    ("сверни все окна", "window", {"action": "show_desktop"}),
    ("сверни окно", "window", {"action": "minimize"}),
    ("закрой окно", "window", {"action": "close"}),
    ("напечатай привет как дела", "type", {"text": "привет как дела"}),
    ("открой папку загрузки", "open", {"name": "папку загрузки"}),
])
def test_match_new(text, name, args):
    got = m(text)
    assert got is not None, text
    assert got[0] == name, (text, got)
    if args is not None:
        assert got[1] == args, (text, got)


def test_not_who():
    assert m("якщо ти можеш сказати йому взломай") is None or m("якщо ти можеш сказати йому взломай")[0] != "who"
    assert m("открой винтер чат") == ("open", {"name": "винтер чат"})
