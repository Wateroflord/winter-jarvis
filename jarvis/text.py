"""Разбор текста: нормализация, слово «Джарвис», числа и длительности (русский, украинский, суржик)."""
import re

_APOS = re.compile(r"['’ʼ`]")
_NONWORD = re.compile(r"[^\w\s%]", re.U)
_SPACES = re.compile(r"\s+")


def normalize(s: str) -> str:
    s = (s or "").lower().replace("ё", "е")
    s = _APOS.sub("", s)
    s = _NONWORD.sub(" ", s)
    s = s.replace("_", " ")
    return _SPACES.sub(" ", s).strip()


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


# --- Слово-активатор -----------------------------------------------------------------------------

WAKE_FORMS = {
    "джарвис", "джарвиз", "джарвіс", "жарвис", "жарвіс", "джервис", "джарвес", "джарвас", "джарвисе",
    "джарвиса", "джарвису", "джарвисом", "чарвис", "jarvis", "jarvas", "джарви", "джаврис", "джорвис",
}
# Слова, которые можно сказать перед «Джарвис»: «эй, Джарвис», «слушай, Джарвис».
WAKE_FILLERS = {"эй", "хей", "ей", "гей", "окей", "ок", "ok", "hey", "о", "слушай", "слухай", "алло", "ну", "а", "так",
                "ладно", "короче", "вот", "давай", "привет", "привіт"}


def is_wake_token(tok: str, extra=()) -> bool:
    tok = tok.lower()
    if tok in WAKE_FORMS or tok in extra:
        return True
    if 5 <= len(tok) <= 9 and tok[0] in "джчj":
        if levenshtein(tok, "джарвис") <= 2 or levenshtein(tok, "жарвис") <= 1:
            return True
    for w in extra:
        if len(w) >= 4 and len(tok) >= 4 and levenshtein(tok, w) <= max(1, len(w) // 4):
            return True
    return False


def split_wake(text: str, extra_words=()):
    """«Эй, Джарвис, открой стим» → (True, "открой стим"). Слово можно сказать и в конце фразы.

    Возвращает (нашли ли слово, остаток фразы в исходном написании).
    """
    extra = tuple(normalize(w) for w in extra_words if normalize(w))
    raw = (text or "").split()
    norm = [normalize(t) for t in raw]
    idx = None
    for i, t in enumerate(norm):
        for part in t.split():
            if is_wake_token(part, extra):
                idx = i
                break
        if idx is not None:
            break
    if idx is None:
        return False, (text or "").strip()
    before = [t for t in norm[:idx] if t]
    is_last = all(not t for t in norm[idx + 1:])
    fillers_only = all(w in WAKE_FILLERS for w in before)
    ok = not before or fillers_only or len(before) <= 2 or (is_last and len(before) <= 6)
    if not ok:
        return False, (text or "").strip()
    if fillers_only:
        rest = raw[idx + 1:]
    else:
        rest = raw[:idx] + raw[idx + 1:]
    return True, " ".join(rest).strip(" ,.!?;:—-–")


# --- Числа ---------------------------------------------------------------------------------------

_UNITS = {
    "ноль": 0, "нуль": 0,
    "один": 1, "одна": 1, "одну": 1, "одно": 1, "одного": 1, "одной": 1, "раз": 1,
    "два": 2, "две": 2, "дві": 2, "двух": 2, "двох": 2,
    "три": 3, "трех": 3, "трьох": 3,
    "четыре": 4, "чотири": 4, "четырех": 4, "чотирьох": 4,
    "пять": 5, "пяти": 5, "пятьох": 5,
    "шесть": 6, "шість": 6, "шести": 6,
    "семь": 7, "сім": 7, "семи": 7,
    "восемь": 8, "вісім": 8, "восьми": 8,
    "девять": 9, "девяти": 9,
}
_TEENS = {
    "десять": 10, "десяти": 10, "одиннадцать": 11, "одинадцять": 11, "двенадцать": 12, "дванадцять": 12,
    "тринадцать": 13, "тринадцять": 13, "четырнадцать": 14, "чотирнадцять": 14, "пятнадцать": 15,
    "пятнадцять": 15, "шестнадцать": 16, "шістнадцять": 16, "семнадцать": 17, "сімнадцять": 17,
    "восемнадцать": 18, "вісімнадцять": 18, "девятнадцать": 19, "девятнадцять": 19,
}
_TENS = {
    "двадцать": 20, "двадцять": 20, "двадцати": 20, "тридцать": 30, "тридцять": 30, "тридцати": 30,
    "сорок": 40, "сорока": 40, "пятьдесят": 50, "пятдесят": 50, "пятидесяти": 50, "шестьдесят": 60,
    "шістдесят": 60, "семьдесят": 70, "сімдесят": 70, "восемьдесят": 80, "вісімдесят": 80,
    "девяносто": 90,
}
_HUNDREDS = {"сто": 100, "ста": 100, "двести": 200, "двісті": 200, "триста": 300, "четыреста": 400, "пятьсот": 500}
_FRACT = {"полтора": 1.5, "полторы": 1.5, "півтора": 1.5, "півтори": 1.5, "пол": 0.5, "пів": 0.5, "половину": 0.5}


def parse_number_at(tokens, i):
    """Число, начинающееся с tokens[i]. Возвращает (значение, сколько слов заняло) или (None, 0)."""
    if i >= len(tokens):
        return None, 0
    t = tokens[i].rstrip("%")
    m = re.fullmatch(r"(\d+)(?:[.,](\d+))?", t)
    if m:
        v = float(t.replace(",", ".")) if m.group(2) else int(m.group(1))
        return v, 1
    if t in _FRACT:
        return _FRACT[t], 1
    total, used = 0, 0
    j = i
    if j < len(tokens) and tokens[j] in _HUNDREDS:
        total += _HUNDREDS[tokens[j]]
        j += 1
    if j < len(tokens) and tokens[j] in _TEENS:
        total += _TEENS[tokens[j]]
        j += 1
    else:
        if j < len(tokens) and tokens[j] in _TENS:
            total += _TENS[tokens[j]]
            j += 1
        if j < len(tokens) and tokens[j] in _UNITS:
            total += _UNITS[tokens[j]]
            j += 1
    used = j - i
    if used == 0:
        return None, 0
    return total, used


def find_number(text: str):
    toks = normalize(text).split()
    for i in range(len(toks)):
        v, n = parse_number_at(toks, i)
        if v is not None and toks[i] != "раз":
            return v
    return None


_UNIT_SEC = [
    (re.compile(r"^(час|часа|часов|часик|годину|години|годин|година|h)$"), 3600),
    (re.compile(r"^(минут|минуту|минуты|минута|минутку|мин|хвилин|хвилину|хвилини|хвилина|хв|m)$"), 60),
    (re.compile(r"^(секунд|секунду|секунды|секунда|сек|секунди|с|s)$"), 1),
]
_HALF = {"полчаса": 1800, "півгодини": 1800, "полминуты": 30, "півхвилини": 30, "полчасика": 1800}


def _unit_of(tok):
    for rx, sec in _UNIT_SEC:
        if rx.match(tok):
            return sec
    return None


def parse_duration(text: str):
    """«на 5 минут» → 300, «полтора часа» → 5400, «час двадцать минут» → 4800. Нет длительности — None."""
    toks = normalize(text).split()
    total, found, i = 0.0, False, 0
    while i < len(toks):
        t = toks[i]
        if t in _HALF:
            total += _HALF[t]
            found = True
            i += 1
            continue
        v, n = parse_number_at(toks, i)
        if v is not None and toks[i] != "раз":
            unit = _unit_of(toks[i + n]) if i + n < len(toks) else None
            if unit:
                total += v * unit
                found = True
                i += n + 1
                continue
            i += n
            continue
        unit = _unit_of(t)
        if unit and unit >= 60 and t not in ("мин", "хв", "m", "h"):
            # «на час», «через минуту» — без числа
            total += unit
            found = True
        i += 1
    return int(round(total)) if found and total > 0 else None


def say_duration(sec: int) -> str:
    """300 → «5 минут», 90 → «1 минуту 30 секунд»."""
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append(f"{h} {plural(h, 'час', 'часа', 'часов')}")
    if m:
        parts.append(f"{m} {plural(m, 'минуту', 'минуты', 'минут')}")
    if s and not h:
        parts.append(f"{s} {plural(s, 'секунду', 'секунды', 'секунд')}")
    return " ".join(parts) or "0 секунд"


def plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def clean_for_speech(s: str) -> str:
    """Убирает разметку и эмодзи из ответа нейросети, чтобы голос не читал звёздочки."""
    s = re.sub(r"```.*?```", " ", s or "", flags=re.S)
    s = re.sub(r"<think>.*?</think>", " ", s, flags=re.S)
    s = re.sub(r"[*_#`>|~]+", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"https?://\S+", "ссылка", s)
    s = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️]", "", s)
    s = re.sub(r"^\s*[-•]\s*", "", s, flags=re.M)
    return re.sub(r"\s+", " ", s).strip()


# Галлюцинации Whisper на шуме/тишине — такие «фразы» выкидываем.
_HALLUCINATIONS = [
    "продолжение следует", "субтитры", "редактор субтитров", "спасибо за просмотр", "подписывайтесь",
    "подпишись", "dimatorzok", "корректор", "ставьте лайк", "до новых встреч", "благодарю за внимание",
    "с вами был", "amara org", "дякую за перегляд", "підписуйтесь", "музыкальная заставка", "веселая музыка",
    "грустная музыка", "аплодисменты", "смех", "тишина",
]


def is_hallucination(text: str) -> bool:
    n = normalize(text)
    if not n:
        return True
    if any(h in n for h in _HALLUCINATIONS):
        return True
    words = n.split()
    # «а а а а», «угу угу угу»
    if len(words) >= 4 and len(set(words)) == 1:
        return True
    return False
