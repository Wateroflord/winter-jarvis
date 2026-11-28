"""Steam: сколько наиграно, что из списка желаемого со скидкой, загрузки/обновления."""
import glob
import os
import re
import time

import requests

from . import log, winapi
from .apps_index import _steam_root, similarity

STEAMID64_BASE = 76561197960265728


def parse_vdf(text: str) -> dict:
    """Простой разбор KeyValues (VDF) Steam в словарь."""
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text)
    stack, cur, key = [], {}, None
    for s, brace in tokens:
        if brace == "{":
            new = {}
            if key is not None:
                cur[key] = new
            stack.append(cur)
            cur, key = new, None
        elif brace == "}":
            cur = stack.pop() if stack else cur
            key = None
        elif key is None:
            key = s
        else:
            cur[key] = s.replace('\\"', '"').replace("\\\\", "\\")
            key = None
    return cur


def _ci(d: dict, *path):
    """Достать вложенный ключ без учёта регистра (в VDF то Software, то software)."""
    for p in path:
        if not isinstance(d, dict):
            return {}
        d = next((v for k, v in d.items() if k.lower() == p.lower()), {})
    return d


def accounts():
    """[(accountid, имя профиля)] из userdata и loginusers.vdf, последний вошедший первым."""
    root = _steam_root()
    if not root:
        return []
    names, recent = {}, None
    try:
        users = parse_vdf(open(os.path.join(root, "config", "loginusers.vdf"), encoding="utf-8", errors="replace").read())
        for sid, u in _ci(users, "users").items():
            aid = str(int(sid) - STEAMID64_BASE)
            names[aid] = u.get("PersonaName") or u.get("AccountName") or aid
            if str(u.get("MostRecent", "0")) == "1":
                recent = aid
    except (OSError, ValueError):
        pass
    ids = [os.path.basename(p) for p in glob.glob(os.path.join(root, "userdata", "*")) if os.path.basename(p).isdigit()]
    ids.sort(key=lambda a: (a != recent, a))
    return [(a, names.get(a, a)) for a in ids]


def installed_names() -> dict:
    """appid → название для установленных игр (из appmanifest_*.acf)."""
    root = _steam_root()
    out = {}
    if not root:
        return out
    libs = [root]
    try:
        lf = parse_vdf(open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace").read())
        for v in _ci(lf, "libraryfolders").values():
            if isinstance(v, dict) and v.get("path"):
                libs.append(v["path"])
    except (OSError, ValueError):
        pass
    for lib in set(libs):
        for acf in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            try:
                d = _ci(parse_vdf(open(acf, encoding="utf-8", errors="replace").read()), "AppState")
                if d.get("appid") and d.get("name"):
                    out[d["appid"]] = d["name"]
            except OSError:
                continue
    return out


def playtimes(account: str) -> dict:
    """appid → (минуты, последний запуск unix) из localconfig.vdf этого аккаунта."""
    root = _steam_root()
    path = os.path.join(root or "", "userdata", account, "config", "localconfig.vdf")
    try:
        d = parse_vdf(open(path, encoding="utf-8", errors="replace").read())
    except OSError:
        return {}
    apps = _ci(d, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
    out = {}
    for aid, a in apps.items():
        if isinstance(a, dict) and a.get("Playtime"):
            try:
                out[aid] = (int(a.get("Playtime") or 0), int(a.get("LastPlayed") or 0))
            except ValueError:
                continue
    return out


def _hours(m):
    h = m / 60
    return f"{h:.0f} ч" if h >= 10 else f"{h:.1f} ч".replace(".", ",")


def playtime_text(game: str = "") -> str:
    accs = accounts()
    if not accs:
        return "не нашёл Steam на этом ПК"
    acc, who = accs[0]
    pt = playtimes(acc)
    if not pt:
        return "Steam не хранит время игры локально для этого аккаунта (зайди в Steam хотя бы раз)"
    names = installed_names()
    rows = [(names.get(a, f"игра {a}"), m, last) for a, (m, last) in pt.items() if m > 0]
    if game.strip():
        best = max(rows, key=lambda r: similarity(game, r[0]), default=None)
        if not best or similarity(game, best[0]) < 0.55:
            return f"не нашёл «{game}» среди наигранных игр"
        last = time.strftime("%d.%m.%Y", time.localtime(best[2])) if best[2] else "давно"
        return f"{best[0]}: {_hours(best[1])}, последний запуск {last}"
    rows.sort(key=lambda r: -r[1])
    total = sum(r[1] for r in rows)
    top = "; ".join(f"{n} — {_hours(m)}" for n, m, _ in rows[:8])
    return f"Аккаунт {who}: всего {_hours(total)} в {len(rows)} играх. Больше всего: {top}"


def wishlist_sales(cc: str = "pl") -> str:
    accs = accounts()
    if not accs:
        return "не нашёл Steam на этом ПК"
    sid = str(int(accs[0][0]) + STEAMID64_BASE)
    r = requests.get("https://api.steampowered.com/IWishlistService/GetWishlist/v1/", params={"steamid": sid}, timeout=15)
    if not r.ok:
        return f"список желаемого не открылся (HTTP {r.status_code}) — в Steam он должен быть открыт для всех"
    items = (r.json().get("response") or {}).get("items") or []
    if not items:
        return "список желаемого пуст или скрыт настройками приватности Steam"
    ids = [str(i["appid"]) for i in items][:100]
    sales = []
    for i in range(0, len(ids), 25):
        chunk = ids[i:i + 25]
        p = requests.get("https://store.steampowered.com/api/appdetails", timeout=15,
                         params={"appids": ",".join(chunk), "cc": cc, "filters": "price_overview"})
        if not p.ok:
            continue
        for aid, v in (p.json() or {}).items():
            po = ((v or {}).get("data") or {}).get("price_overview") if isinstance(v, dict) else None
            if po and po.get("discount_percent"):
                sales.append((aid, po["discount_percent"], po.get("final_formatted", "")))
    if not sales:
        return f"в списке желаемого ({len(items)} игр) сейчас скидок нет"
    names = {}
    for aid, _, _ in sales[:10]:
        try:
            d = requests.get("https://store.steampowered.com/api/appdetails", params={"appids": aid, "cc": cc,
                                                                                     "filters": "basic"}, timeout=10).json()
            names[aid] = d[aid]["data"]["name"]
        except Exception:  # noqa: BLE001
            names[aid] = f"игра {aid}"
    sales.sort(key=lambda s: -s[1])
    return "Скидки из списка желаемого: " + "; ".join(f"{names.get(a, a)} −{d}% ({p})" for a, d, p in sales[:10])


def open_downloads() -> str:
    winapi.open_target("steam://open/downloads")
    return "открыл загрузки Steam — там видно, что обновляется"


def log_error(e):
    log.get().info("steam: %s", e)
