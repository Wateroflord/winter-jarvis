"""Быстрые команды без нейросети: «открой стим», «громкость 50», «таймер на 5 минут»…

Работает мгновенно и без Ollama. Всё, что здесь не распознано, уходит в «мозг» (нейросеть).
Понимает русский, украинский и суржик.
"""
import re
from dataclasses import dataclass, field

from .text import find_number, normalize, parse_duration


@dataclass
class Intent:
    name: str
    args: dict = field(default_factory=dict)


def _rx(*parts):
    return re.compile("|".join(parts))


R_TIME = _rx(r"(сколько|скільки|скока) (сейчас |щас |зараз )?(времени|время|часу)", r"котор(ый|ий) (сейчас |щас )?час",
             r"котра (зараз )?година", r"^(время|час)$", r"(какое|яке) (сейчас |зараз )?время", r"^время сколько$")
R_DATE = _rx(r"(какое|яке|которое) (сегодня |сьогодні )?число", r"(какой|який) (сегодня |сьогодні )?день",
             r"(какая|яка) (сегодня |сьогодні )?дата", r"^(дата|число)$", r"(какой|який) (сейчас |зараз )?месяц")
# Клип из игры: «сохрани клип», «клипани», «сохрани момент», «скинь клип». Не путать с «включи клип на ютубе».
R_CLIP = _rx(r"^(сохрани|сделай|запиши|кинь|скинь|отправь|збережи|зроби)( мне| мені| последний| останній| этот| цей)? "
             r"(клип|кліп|момент|повтор)$",
             r"^(клип|кліп|клипани|заклипь|заклипай|клипнуть|клипни)$", r"^сохрани (это|последние секунды)$")
R_SCREENSHOT = _rx(r"\b(скрин|скриншот|скрін|скріншот|скриншотик|снимок экрана|знімок екрана|screenshot)\b")
R_LOCK = _rx(r"\b(заблокируй|заблокуй|блокируй|блокировка|заблочь|заблокувати|заблокировать)\b")
R_SHUTDOWN = _rx(r"\b(выключи|выруби|вырубай|вимкни|выключай|отключи|выключить|вимкнути)\b.*\b(компьютер|комп|пк|компютер|систему|ноутбук)\b",
                 r"^(выключение|завершение работы) (компьютера|пк)$")
R_RESTART = _rx(r"\b(перезагрузи|перезагрузка|перезапусти|перезавантаж|перезавантажити|ребутни|перезагрузить)\b.*\b(компьютер|комп|пк|компютер|систему)\b",
                r"^(перезагрузи|перезагрузка|ребут|перезавантаж)$")
R_SLEEP = _rx(r"\b(спящий режим|режим сна|сплячий режим|усыпи|в сон|переведи в сон|сон компьютер)\b")
R_STOP = re.compile(r"^(стоп|хватит|замолчи|замолчать|молчи|молчать|тихо|заткнись|достаточно|все хватит|помолчи|"
                    r"цыц|ша|годі|досить|замовкни|мовчи|стоп стоп|прекрати|не говори)$")
R_THANKS = re.compile(r"^(спасибо|спасибо большое|благодарю|дякую|дякую тобі|спс|сенкс|спасибки|красава|молодец|"
                      r"спасибо джарвис|отлично спасибо|супер спасибо|класс спасибо)$")
_LANG_WORD = (r"(польск\w*|польськ\w*|англ\w*|украинск\w*|українськ\w*|немецк\w*|німецьк\w*|"
              r"по польски|по английски|по украински|по немецки)")
R_TRANSLATE = [
    re.compile(r"^(как|як) (будет |буде |сказать |сказати )?(по |на )?" + _LANG_WORD + r" (.+)$"),
    re.compile(r"^(переведи|переклади|перекладі|скажи|скажи мне) (на |по )?" + _LANG_WORD + r" (.+)$"),
    re.compile(r"^(переведи|переклади) (.+?) (на|по) " + _LANG_WORD + r"$"),
]
R_LISTEN_FOREIGN = re.compile(r"^(переведи|переклади|послушай|послухай)( что| що| то что| то що)? (он|она|они|вин|він|вона|вони|"
                              r"человек|людина|продавец|продавець|кассир|касир)( мне)? (скажет|скаже|говорит|каже|сказал|сказав)"
                              r"( по | на )?" + _LANG_WORD + r"?$|^(переведи|переклади) с " + _LANG_WORD + r"$")


R_LIVE_ON = re.compile(r"^(включи|открой|запусти|увімкни|відкрий|врубай|вруби)( живой| живий| синхронный)? (перевод|переклад|переводчик|"
                       r"перекладач|переозвучк\w*)( в реальном времени| в реальному часі| экрана| екрану| звука| звуку| речи| "
                       r"мови| игры| гри| видео| вокруг)?$")
R_LIVE_OFF = re.compile(r"^(выключи|закрой|останови|вимкни|закрий|зупини|убери)( живой| живий)? (перевод|переклад|переводчик|"
                        r"перекладач|переозвучк\w*)( в реальном времени| в реальному часі)?$")
R_TR_SCREEN = re.compile(r"^(переведи|переклади|перекладі) (что|що|текст|то что|те що|всё|все)( написано)? (на|у|в) (экране|екрані)$")


def live_source(text: str) -> str:
    if re.search(r"экран|екран|текст", text):
        return "screen"
    if re.search(r"реч|мов[иау]|вокруг|микрофон|мікрофон|люд", text):
        return "mic"
    if re.search(r"звук|игр|гри|видео|відео|ютуб|переозвуч", text):
        return "pc"
    return ""


def lang_code(word: str) -> str:
    w = word or ""
    if "польс" in w or "польськ" in w:
        return "pl"
    if "англ" in w:
        return "en"
    if "украин" in w or "україн" in w:
        return "uk"
    if "немец" in w or "німецьк" in w:
        return "de"
    return ""


R_HELLO = re.compile(r"^(привет|приветик|здравствуй|здравствуйте|добрый (день|вечер)|хай|ку|здарова|"
                     r"здорово|вітаю|привіт|добрий (день|вечір)|салам|хелло|hello|hi|йо)( джарвис)?$")
R_BRIEFING = re.compile(r"^((с )?добр(ое|ым) утр(о|ом)|доброго ранку|доброе утречко|утро доброе|"
                        r"(утренний )?брифинг|(ранковий )?брифінг|(что|шо|що) нового в мире|що нового у світі|"
                        r"(какие|які) (сегодня |сьогодні )?(новости|новини)( в мире| у світі)?|расскажи новости|розкажи новини)"
                        r"( джарвис)?$")
R_WHO = _rx(r"\b(кто ты|ты кто|хто ти|ти хто)\b", r"^(а )?что ты (умеешь|можешь)( делать)?$", r"^(а )?що ти (вмієш|можеш)( робити)?$",
            r"(какие|які) (у тебя |в тебе )?(есть )?команды", r"^помощь$", r"^допомога$")
R_HOWRU = re.compile(r"^(как (ты|дела|жизнь|сам|поживаешь)|як (ти|справи)|как у тебя дела|чо как|що як)$")
R_CHAT = _rx(r"(что|шо|що|чо) (там )?(пишут|нового|новенького|пишуть) (в|у) (чате|чаті)", r"(есть|какие|є|які) (новые |нові )?(сообщения|повідомлення)",
             r"прочитай (мне )?(сообщения|чат|повідомлення)", r"(что|що) (в|у) (чате|чаті)", r"\bвинтер чат\b.*\b(сообщ|пиш)")
R_STATUS = _rx(r"\b(загрузка|загруженность|нагрузка|навантаження|загруз)\b.*\b(процессора|проца|видеокарты|видюхи|системы|пк|компа|памяти|цп|гпу)\b",
               r"\bтемпература\b.*\b(процессора|проца|видеокарты|видюхи|системы|пк|компа|відеокарти|процесора)\b",
               r"\bкак (там )?(система|комп|компьютер|пк|железо)\b", r"\bсколько (свободной )?(оперативки|оперативной памяти|памяти|озу)\b",
               r"\b(какой|який) (у меня )?пинг\b", r"\b(статус|состояние) системы\b", r"\bщо з (системою|компом)\b",
               r"^(загрузка|нагрузка|температура|пинг)$")
R_NOWPLAY = _rx(r"(что|шо|що|чо) (сейчас |щас |зараз )?(играет|грає|за (песня|трек|музыка|пісня))", r"(какая|яка) (это )?(песня|пісня)",
                r"(какой|який) (это )?трек")
R_MEDIA_NEXT = _rx(r"^(следующ\w*|наступн\w*|некст|next|дальше|далі|переключи|скипни|скип|пропусти)( (трек|песн\w*|пісн\w*|композиц\w*|музык\w*))?$",
                   r"\b(включи|поставь|постав|давай|увімкни)\b (следующ\w*|наступн\w*) (трек|песн\w*|пісн\w*)",
                   r"\b(переключи|скипни|пропусти) (трек|песню|пісню|музыку)\b")
R_MEDIA_PREV = _rx(r"^(предыдущ\w*|попередн\w*|прошл\w*)( (трек|песн\w*|пісн\w*|композиц\w*))?$",
                   r"\b(включи|поставь|постав|верни|давай|увімкни|поверни)\b (предыдущ\w*|попередн\w*|прошл\w*) (трек|песн\w*|пісн\w*)")
R_MEDIA_PAUSE = _rx(r"^(пауза|на паузу|поставь на паузу|постав на паузу|паузу|стоп музыка|останови музыку|зупини музику|выключи музыку|вимкни музику|пауза музыка|музыку на паузу|поставь музыку на паузу)$",
                    r"\b(поставь|постав|став|сделай)\b.*\bпаузу\b", r"\b(останови|зупини|выключи|вимкни|выруби) (музыку|музику|трек|песню|пісню|видео|відео)\b")
R_MEDIA_PLAY = _rx(r"^(продолжи|продолжай|продовж|продовжуй|играй|грай|плей|play|сними с паузы|сними паузу|сними с паузи)( музыку| музику| трек| видео)?$",
                   r"\b(включи|увімкни|вруби|врубай|включай|запусти) (музыку|музику|музон|музончик|трек|песню|пісню)\b", r"\bсними (с )?паузу?\b")
R_MUTE = _rx(r"\b(выключи|вимкни|выруби|отключи|убери) (весь )?(звук|звуки)\b", r"^(без звука|мьют|замьють|mute|беззвучно|без звуку)$")
R_UNMUTE = _rx(r"\b(включи|увімкни|верни|поверни|вруби|включай) (обратно )?(звук|звуки)\b", r"^(со звуком|зі звуком|анмьют|unmute)$")
R_VOL_UP = _rx(r"\b(громче|погромче|голосніше|гучніше|гучнее|прибавь|додай|сделай громче|звук громче|громкость выше|подними громкость|увеличь громкость|збільш гучність)\b")
R_VOL_DOWN = _rx(r"\b(тише|потише|тихіше|потихіше|убавь|зменш|сделай тише|звук тише|громкость ниже|опусти громкость|уменьши громкость|зменш гучність|сбавь)\b")
R_VOL_SET = _rx(r"\b(громкость|громкости|гучність|гучності|звук)\b.*?(\d+|[а-яіїє]+)")
R_TIMER_CANCEL = _rx(r"\b(отмени|отменить|убери|удали|сбрось|скасуй|видали|прибери|выключи|вимкни|останови|стоп)\b.*\b(таймер\w*|напоминани\w*|нагадуван\w*|будильник\w*)\b")
R_TIMER_LEFT = _rx(r"\b(сколько|скільки) (времени )?(осталось|залишилось|лишилось)\b", r"\b(какие|які) (у меня )?(таймеры|таймери)\b")
R_TIMER = _rx(r"\b(таймер|таймера|засеки|засечь|засічи|секундомер)\b", r"\b(напомни|нагадай|напомнить)\b")
R_HUD_EDIT = _rx(r"\b(настрой|настроить|настройка|настройки|налаштуй|налаштування|редактор|редактировать|режим настройки|переставь|передвинь)\b.*\b(худ|hud|интерфейс\w*|інтерфейс\w*|виджет\w*|віджет\w*|экран\w*)\b")
R_HUD_SHOW = _rx(r"\b(покажи|включи|верни|поверни|увімкни|выведи)\b.*\b(худ|hud|интерфейс|інтерфейс|виджеты|віджети|все виджеты)\b")
R_HUD_HIDE = _rx(r"\b(скрой|спрячь|убери|выключи|сховай|прибери|вимкни|закрой)\b.*\b(худ|hud|интерфейс|інтерфейс|виджеты|віджети|все виджеты)\b")
R_HUD_WIDGET = _rx(r"\b(покажи|скрой|спрячь|убери|включи|выключи|сховай|прибери|верни)\b (виджет |віджет )?(часы|часи|время|процессор|проц|видеокарт\w*|відеокарт\w*|видюх\w*|памят\w*|оперативк\w*|сеть|интернет|інтернет|мережу|музык\w*|музик\w*|плеер|чат|таймер\w*|диск|субтитры|диалог|статус|ядро)\b")
R_LISTEN_OFF = _rx(r"\b(перестань|прекрати|хватит|не|перестаньте|перестань меня|досить|не треба|припини)\b (меня )?(слушать|подслушивать|слухати|слушай)\b",
                  r"\b(выключи|отключи|вимкни|выруби)\b (микрофон|мікрофон|прослушку|прослушивание|уши)\b", r"^(не слушай|не слухай)$")
R_LISTEN_ON = _rx(r"\b(включи|увімкни|вруби)\b (микрофон|мікрофон|прослушку|прослушивание|уши)\b", r"^(слушай|слухай|начни слушать|снова слушай)$")
R_CHAT_OPEN = re.compile(r"^(открой|покажи|відкрий|запусти|включи) (свой |свій |твой |твій |текстовый |текстовий |наш )?(чат|переписку|переписка)"
                         r"( с тобой| с джарвисом| з тобою| з джарвісом)?$")
R_REMEMBER = re.compile(r"^(запомни|запомните|запамятай|запамятайте|запиши себе|запиши в память|занеси в память)\b\s*(что |що |то что |про то что )?(.+)$")
R_FORGET = re.compile(r"^(забудь|забуть|удали из памяти|видали з памяті|сотри из памяти)\b\s*(про |о |об |что |що |то что )?(.*)$")
R_MEMORY = _rx(r"\b(что|що) (ты|ти) (обо мне|про мене|про меня|о мне) (знаешь|помнишь|знаєш|памятаєш|запомнил)\b",
               r"\b(что|що) (ты|ти) (запомнил|запамятав|помнишь)\b", r"^(твоя|покажи) память$")
R_WEATHER = _rx(r"\b(погода|погоду|погоди|погоде|прогноз погоды|прогноз погоди)\b", r"\b(холодно|тепло|жарко|дождь|снег|дощ|сніг) (ли |чи )?(на улице|на вулиці|сегодня|завтра|сьогодні)\b",
                r"\bчто (на улице|за окном)\b", r"\bсколько градусов\b", r"\bскільки градусів\b")
R_SHUTDOWN_CANCEL = _rx(r"\b(отмени|отменить|скасуй|скасувати|не выключай|не вимикай|не надо выключать)\b.*\b(выключение|выключать|вимкнення|вимикати|компьютер|комп|пк)\b",
                        r"^(отмени|отменить|скасуй) (выключение|вимкнення)$")
R_WIN_DESKTOP = _rx(r"^(сверни|згорни|свернуть)\s+(все|всё|усі|всі)( окна| вікна| программы)?$", r"\bпокажи (рабочий стол|робочий стіл)\b")
R_WIN_MIN = re.compile(r"^(сверни|згорни)( это| це| текущее| поточне)? (окно|вікно)$")
R_WIN_MAX = re.compile(r"^(разверни|розгорни)( это| це| текущее| поточне)? (окно|вікно)( на весь экран| на весь екран)?$")
R_WIN_CLOSE = re.compile(r"^(закрой|закрий)( это| це| текущее| поточне| активное)? (окно|вікно)$")
R_TYPE = re.compile(r"^(напечатай|набери|надрукуй|напиши текстом|введи текст|впиши)\s+(.+)$")
R_SETTINGS = _rx(r"\b(открой|відкрий|покажи) (свои |свої |твои |твої )?(настройки|налаштування)( джарвиса)?\b(?! windows| виндовс| винды)")
_FIND = r"(найди|знайди|поищи|пошукай|включи|увімкни|открой|відкрий|покажи|запусти|поставь|постав)"
_YT = r"(ютубе|ютюбе|ютуб|youtube|ютубі|ютюб)"
R_SEARCH_YT1 = re.compile(rf"^{_FIND}\s+(.+?)\s+(на|в|у)\s+{_YT}$")
R_SEARCH_YT2 = re.compile(rf"^{_FIND}\s+(на|в|у)\s+{_YT}\s*(.*)$")
R_SEARCH = _rx(r"^(найди|знайди|поищи|пошукай|загугли|погугли|гугл|гугли|поиск|пошук|ищи|шукай)\b(?: (?:в|у) (?:интернете|інтернеті|гугле|гуглі|google))?(.+)$")
R_OPEN = re.compile(r"^(открой|открыть|откройка|запусти|запустить|запускай|включи|включай|вруби|врубай|відкрий|відкрити|увімкни|"
                    r"отключи|зайди в|зайди на|перейди на|перейди в|давай|покажи|open|run)\s+(.+)$")
R_CLOSE = re.compile(r"^(закрой|закрыть|закрий|закрити|выключи|выруби|вимкни|вирубай|заверши|убей|кильни|вырубай|close|kill)\s+(.+)$")
R_YES = re.compile(r"^(да|давай|подтверждаю|ага|угу|конечно|так|верно|yes|выполняй|делай|точно|да давай|так точно|ну да|"
                   r"підтверджую|авжеж|звісно|ок|окей|хорошо|добре|да выключай|выключай|перезагружай|да конечно)$")
R_NO = re.compile(r"^(нет|не|не надо|не нужно|отмена|отмени|ні|не треба|скасуй|стоп|неа|нє|не надо отмена|отбой)$")

WIDGET_WORDS = {
    "час": "clock", "часы": "clock", "часи": "clock", "время": "clock",
    "процессор": "cpu", "проц": "cpu",
    "видеокарт": "gpu", "відеокарт": "gpu", "видюх": "gpu",
    "памят": "ram", "оперативк": "ram",
    "сеть": "net", "интернет": "net", "інтернет": "net", "мережу": "net",
    "музык": "music", "музик": "music", "плеер": "music",
    "чат": "chat", "таймер": "timers", "диск": "disk",
    "субтитры": "dialog", "диалог": "dialog", "статус": "core", "ядро": "core",
}


def _widget_id(word: str):
    for k, v in WIDGET_WORDS.items():
        if word.startswith(k):
            return v
    return None


def _strip_politeness(n: str) -> str:
    n = re.sub(r"^(пожалуйста|будь добр|будь ласка|можешь|можеш|можете|а можешь|слушай|ну|давай|сделай мне|зроби мені)\s+", "", n)
    n = re.sub(r"\s+(пожалуйста|будь ласка|плиз|please|пж|пжлст)$", "", n)
    n = re.sub(r"^(пожалуйста|будь ласка)\s+", "", n)
    return n.strip()


def yes_no(text: str):
    n = _strip_politeness(normalize(text))
    if R_YES.match(n):
        return True
    if R_NO.match(n):
        return False
    return None


def match(text: str):
    """Текст команды (уже без «Джарвис») → Intent или None (тогда спрашиваем нейросеть)."""
    n = _strip_politeness(normalize(text))
    if not n:
        return None
    if R_STOP.match(n):
        return Intent("stop")
    if R_THANKS.match(n):
        return Intent("thanks")
    if R_BRIEFING.match(n):
        return Intent("briefing")
    if R_LIVE_ON.match(n):
        return Intent("live", {"on": True, "source": live_source(n), "dub": "озвуч" in n})
    if R_LIVE_OFF.match(n):
        return Intent("live", {"on": False})
    if R_TR_SCREEN.match(n):
        return Intent("translate_screen")
    m = R_LISTEN_FOREIGN.match(n)
    if m:
        word = next((g for g in m.groups()[::-1] if g and lang_code(g)), "")
        return Intent("listen_foreign", {"lang": lang_code(word) or "auto"})
    for i, rx in enumerate(R_TRANSLATE):
        m = rx.match(n)
        if m:
            if i == 2:
                text, word = m.group(2), m.group(4)
            else:
                word, text = m.group(m.lastindex - 1), m.group(m.lastindex)
            code = lang_code(word)
            if code and text.strip():
                return Intent("translate", {"lang": code, "text": text.strip()})
    if R_HELLO.match(n):
        return Intent("hello")
    if R_HOWRU.match(n):
        return Intent("howru")
    if R_WHO.search(n):
        return Intent("who")
    if R_TIME.search(n) and not R_TIMER.search(n):
        return Intent("time")
    if R_DATE.search(n):
        return Intent("date")
    if R_CLIP.match(n):
        return Intent("clip")
    if R_SCREENSHOT.search(n):
        return Intent("screenshot")
    if R_SHUTDOWN_CANCEL.search(n):
        return Intent("shutdown_cancel")
    if R_SLEEP.search(n):
        return Intent("power", {"action": "sleep"})
    if R_RESTART.search(n):
        return Intent("power", {"action": "restart"})
    if R_SHUTDOWN.search(n):
        sec = parse_duration(n) if re.search(r"\b(через|за|на)\b", n) else None
        if sec:
            return Intent("shutdown_timer", {"seconds": sec})
        return Intent("power", {"action": "shutdown"})
    if R_LOCK.search(n):
        return Intent("lock")
    if R_LISTEN_OFF.search(n):
        return Intent("listen_off")
    if R_LISTEN_ON.search(n):
        return Intent("listen_on")
    if R_CHAT_OPEN.match(n):
        return Intent("chat_open")
    m = R_REMEMBER.match(n)
    if m and m.group(3).strip():
        return Intent("remember", {"text": m.group(3).strip()})
    m = R_FORGET.match(n)
    if m:
        return Intent("forget", {"text": (m.group(3) or "").strip()})
    if R_MEMORY.search(n):
        return Intent("memory")
    if R_WIN_DESKTOP.search(n):
        return Intent("window", {"action": "show_desktop"})
    if R_WIN_MIN.match(n):
        return Intent("window", {"action": "minimize"})
    if R_WIN_MAX.match(n):
        return Intent("window", {"action": "maximize"})
    if R_WIN_CLOSE.match(n):
        return Intent("window", {"action": "close"})
    m = R_TYPE.match(n)
    if m:
        return Intent("type", {"text": m.group(2).strip()})
    if R_HUD_EDIT.search(n):
        return Intent("hud", {"action": "edit"})
    m = R_HUD_WIDGET.search(n)
    if m and not R_HUD_SHOW.search(n) and not R_HUD_HIDE.search(n):
        wid = _widget_id(m.group(3))
        verb = m.group(1)
        if wid and not (wid == "music" and verb in ("включи", "увімкни", "верни")) and not (wid == "clock" and "сколько" in n):
            show = verb in ("покажи", "включи", "верни")
            return Intent("hud", {"action": "widget", "widget": wid, "show": show})
    if R_HUD_SHOW.search(n):
        return Intent("hud", {"action": "show"})
    if R_HUD_HIDE.search(n):
        return Intent("hud", {"action": "hide"})
    if R_SETTINGS.search(n):
        return Intent("settings")
    if R_CHAT.search(n):
        return Intent("chat")
    if R_STATUS.search(n):
        return Intent("status", {"query": n})
    if R_NOWPLAY.search(n):
        return Intent("media", {"action": "now"})
    if R_TIMER_CANCEL.search(n):
        return Intent("timer_cancel")
    if R_TIMER_LEFT.search(n):
        return Intent("timer_left")
    if R_TIMER.search(n):
        sec = parse_duration(n)
        if sec:
            label = ""
            m = re.search(r"\b(напомни|нагадай|напомнить)\b(?: мне| мені)?(.*)$", n)
            if m:
                label = m.group(2)
                label = re.sub(r"\b(через|за|на)\b", " ", label)
                label = re.sub(r"\b(\d+|[а-яіїє]+)\s+(час\w*|годин\w*|минут\w*|хвилин\w*|секунд\w*|сек|мин)\b", " ", label)
                label = re.sub(r"\b(полчаса|півгодини|полминуты|півхвилини|час|минуту|хвилину|годину|секунду)\b", " ", label)
                label = re.sub(r"^\s*(что|що|о том что|про те що|про|о)\s+", "", label.strip())
                label = re.sub(r"\s+", " ", label).strip()
            return Intent("timer", {"seconds": sec, "label": label})
        return Intent("timer_ask")
    if R_MUTE.search(n):
        return Intent("volume", {"action": "mute"})
    if R_UNMUTE.search(n):
        return Intent("volume", {"action": "unmute"})
    if R_MEDIA_PAUSE.search(n):
        return Intent("media", {"action": "pause"})
    if R_MEDIA_PLAY.search(n):
        return Intent("media", {"action": "play"})
    if R_MEDIA_PREV.search(n):
        return Intent("media", {"action": "prev"})
    if R_MEDIA_NEXT.search(n):
        return Intent("media", {"action": "next"})
    if R_VOL_UP.search(n) and not re.search(r"\b(говори|разговаривай|кажи)\b", n):
        step = find_number(n)
        return Intent("volume", {"action": "up", "step": int(step) if step and 1 <= step <= 100 else 10})
    if R_VOL_DOWN.search(n) and not re.search(r"\b(говори|разговаривай|кажи)\b", n):
        step = find_number(n)
        return Intent("volume", {"action": "down", "step": int(step) if step and 1 <= step <= 100 else 10})
    if R_VOL_SET.search(n):
        v = find_number(n)
        if v is not None and 0 <= v <= 100:
            return Intent("volume", {"action": "set", "level": int(v)})
        if re.search(r"\b(максимум|на максимум|максимальн\w*|на всю|на полную|повну)\b", n):
            return Intent("volume", {"action": "set", "level": 100})
        if re.search(r"\b(минимум|на минимум|мінімум)\b", n):
            return Intent("volume", {"action": "set", "level": 5})
    m = R_SEARCH_YT1.match(n)
    q = m.group(2) if m else None
    if q is None:
        m = R_SEARCH_YT2.match(n)
        q = m.group(4) if m else None
    if q is not None:
        q = re.sub(r"^(мне|мені|видео|відео|ролик)\s+", "", q.strip()).strip()
        if q:
            return Intent("search", {"query": q, "site": "youtube"})
        return Intent("open", {"name": "ютуб"})
    m = R_SEARCH.match(n)
    if m and m.group(2).strip():
        q = re.sub(r"^(мне |мені |про |информацию про |інформацію про )", "", m.group(2).strip())
        if q:
            return Intent("search", {"query": q, "site": "google"})
    if R_WEATHER.search(n):
        return Intent("weather", _weather_args(n))
    m = R_CLOSE.match(n)
    if m:
        name = _clean_app_name(m.group(2))
        if name:
            return Intent("close", {"name": name})
    m = R_OPEN.match(n)
    if m:
        name = _clean_app_name(m.group(2))
        if name:
            return Intent("open", {"name": name})
    return None


def _weather_args(n: str) -> dict:
    days = 1
    if re.search(r"\b(неделю|неделе|тиждень|тижні|7 дней|семь дней)\b", n):
        days = 7
    elif re.search(r"\b(выходные|вихідні|три дня|3 дня)\b", n):
        days = 3
    elif re.search(r"\b(послезавтра|післязавтра)\b", n):
        days = 2
    city = ""
    n = re.sub(r"\b(на )?(неделю|тиждень|выходные|вихідні|завтра|послезавтра|післязавтра|сегодня|сьогодні|сейчас|зараз|"
               r"три дня|3 дня|7 дней|семь дней)\b", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    m = re.search(r"\b(?:в|у|во)\s+([а-яіїєґa-z][а-яіїєґa-z-]+(?:\s+[а-яіїєґa-z][а-яіїєґa-z-]+)?)\s*$", n)
    if m and not re.match(r"^(доме|хате|комнате|кімнаті|квартире|выходные|вихідні|неделю|тиждень)", m.group(1)):
        city = re.sub(r"\s+(сегодня|завтра|сейчас|сьогодні|зараз)$", "", m.group(1))
    return {"city": city, "days": days}


def _clean_app_name(s: str) -> str:
    s = s.strip()
    s = re.sub(r"^(мне|мені|пожалуйста|будь ласка|программу|програму|приложение|додаток|игру|гру|игрушку|сайт)\s+", "", s)
    s = re.sub(r"\s+(пожалуйста|будь ласка|плиз|быстрее|скорее|давай|а|ну)$", "", s)
    s = re.sub(r"^(мне|мені|программу|програму|приложение|игру|гру|сайт)\s+", "", s)
    s = re.sub(r"\s+(пожалуйста|будь ласка|плиз)$", "", s)
    return s.strip()
