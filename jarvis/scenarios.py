"""Свои сценарии: одна фраза — несколько действий («режим работы» → Unity, Discord, музыка).

Сценарий: {"name": "Режим работы", "phrases": ["режим работы", "работаем"], "steps": [{"do": "open", "arg": "Unity Hub"}, ...]}
Создаются в настройках (вкладка «Сценарии») или голосом через мозг.
"""
import re
import threading
import time

from . import log
from .text import normalize

STEP_TYPES = {
    "open": "Открыть программу / игру / сайт",
    "close": "Закрыть программу",
    "url": "Открыть ссылку",
    "folder": "Открыть папку",
    "volume": "Громкость, %",
    "media": "Музыка: play / pause / next / prev",
    "say": "Сказать вслух",
    "wait": "Подождать, секунд",
    "type": "Напечатать текст",
    "command": "Любая команда Джарвису",
}

SHORT = {"open": "открыть", "close": "закрыть", "url": "ссылка", "folder": "папка", "volume": "громкость",
         "media": "музыка", "say": "сказать", "wait": "пауза", "type": "напечатать", "command": "команда"}

_PREFIX = re.compile(r"^(запусти|включи|активируй|давай|запуск|увімкни|запусти сценарий|сценарий|включи режим|режим)\s+")


def _strip(n: str) -> str:
    """Снимаем слова-команды спереди по одному: «запусти сценарий режим работы» ~ «режим работы»."""
    while True:
        m = _PREFIX.sub("", n, count=1)
        if m == n:
            return n
        n = m


def clean(sc: dict) -> dict | None:
    """Привести сценарий к правильному виду (из настроек или от мозга). None — если пустой."""
    name = str(sc.get("name") or "").strip()
    phrases = sc.get("phrases") or []
    if isinstance(phrases, str):
        phrases = re.split(r"[,;\n]", phrases)
    phrases = [p.strip() for p in phrases if str(p).strip()]
    if name and normalize(name) not in [normalize(p) for p in phrases]:
        phrases.insert(0, name)
    steps = []
    for st in sc.get("steps") or []:
        do = str(st.get("do") or "").strip()
        if do in STEP_TYPES:
            steps.append({"do": do, "arg": str(st.get("arg") if st.get("arg") is not None else "").strip()})
    if not name or not steps:
        return None
    return {"name": name, "phrases": phrases, "steps": steps}


def find(scenarios, text: str):
    """Сценарий, который запускает эта фраза (или None)."""
    n = normalize(text)
    if not n:
        return None
    n2 = _strip(n)
    for sc in scenarios or []:
        for p in sc.get("phrases") or [sc.get("name", "")]:
            pn = normalize(p)
            if pn and (n == pn or n2 == pn or n2 == _strip(pn)):
                return sc
    return None


def upsert(scenarios: list, sc: dict) -> list:
    out = [x for x in scenarios or [] if normalize(x.get("name", "")) != normalize(sc["name"])]
    return out + [sc]


def remove(scenarios: list, name: str) -> tuple:
    n = normalize(name)
    out = [x for x in scenarios or [] if normalize(x.get("name", "")) != n]
    return out, len(out) != len(scenarios or [])


def describe(sc: dict) -> str:
    parts = []
    for st in sc["steps"]:
        parts.append(SHORT[st["do"]] + (" " + st["arg"] if st["arg"] else ""))
    return f"«{sc['name']}»: " + ", ".join(parts)


def run(sc: dict, actions, on_done=None):
    """Выполнить шаги по очереди в фоне. actions — объект с методами для каждого типа шага."""
    def work():
        done, errors = 0, []
        for st in sc["steps"]:
            try:
                getattr(actions, f"step_{st['do']}")(st["arg"])
                done += 1
            except Exception as e:  # noqa: BLE001
                errors.append(f"{st['do']} {st['arg']}: {e}")
                log.get().info("сценарий %s: %s", sc["name"], errors[-1])
            time.sleep(0.3)
        if on_done:
            on_done(done, errors)

    threading.Thread(target=work, name="scenario", daemon=True).start()


_DEL = re.compile(r"^(удали|удалить|убери|сотри|видали|видалити)\s+(сценарий|сценарій|режим)\s+(.+)$")
_LIST = re.compile(r"^(какие|мои|покажи|список|перечисли|які|мої|що за)\b.*(сценари|сценарі)")
_CREATE = re.compile(r"^(создай|создать|сделай|добавь|запиши|створи|зроби|додай)\b")


def command(scs: list, text: str):
    """Точные команды без нейросети: («run»|«delete»|«list», сценарий/имя/None) или None."""
    n = normalize(text)
    if _CREATE.match(n):
        return None
    m = _DEL.match(n)
    if m:
        return "delete", m.group(3).strip()
    if _LIST.search(n):
        return "list", None
    sc = find(scs, text)
    if sc:
        return "run", sc
    return None
