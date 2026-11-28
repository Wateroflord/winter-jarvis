"""Новые сообщения из Winter Chat: Джарвис берёт вход из приложения Winter Chat на этом ПК."""
import glob
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

from . import log


def pb_date(d: datetime) -> str:
    """Формат даты PocketBase: 2026-11-06 07:00:00.000Z."""
    return d.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.000Z")


def find_prefs():
    appdata = os.environ.get("APPDATA", "")
    pats = [os.path.join(appdata, "*", "winter_chat", "shared_preferences.json"),
            os.path.join(appdata, "*", "Winter Chat", "shared_preferences.json"),
            os.path.join(appdata, "*", "winter-chat", "shared_preferences.json")]
    for p in pats:
        hits = sorted(glob.glob(p), key=lambda x: os.path.getmtime(x), reverse=True)
        if hits:
            return hits[0]
    return None


def read_login():
    """(адрес сервера, токен, мой id) из настроек Winter Chat или None."""
    p = find_prefs()
    if not p:
        return None
    try:
        d = json.load(open(p, encoding="utf-8"))
        server = d.get("flutter.server") or ""
        auth = d.get("flutter.auth") or ""
        a = json.loads(auth) if isinstance(auth, str) and auth else (auth or {})
        token = a.get("token") or ""
        rec = a.get("record") or a.get("model") or {}
        me = rec.get("id") or ""
        muted = set(d.get("flutter.set_muted_chats") or [])
        if server and token and me:
            return server.rstrip("/"), token, me, muted
    except Exception as e:  # noqa: BLE001
        log.get().info("winter chat prefs: %s", e)
    return None


def format_items(res: dict, muted=frozenset()):
    out = []
    for m in res.get("items", []) or []:
        if m.get("chat") in muted:
            continue
        ex = m.get("expand") or {}
        a = ex.get("author") or {}
        c = ex.get("chat") or {}
        who = (a.get("name") or "").strip() or a.get("username") or "Кто-то"
        text = (m.get("text") or "").strip()
        if not text:
            text = "📎 файл" if m.get("files") else "сообщение"
        if len(text) > 160:
            text = text[:160] + "…"
        group = c.get("name") if c.get("is_group") and (c.get("name") or "").strip() else ""
        out.append({"id": m.get("id"), "who": who, "group": group, "text": text, "created": m.get("created", "")})
    return out


class WinterChat(threading.Thread):
    def __init__(self, cfg=None):
        super().__init__(name="winterchat", daemon=True)
        self.cfg = cfg
        self.status = "нет входа"
        self.messages = []        # последние сообщения (новые сверху)
        self.new_count = 0        # новых с момента «прочитал вслух»
        self.running = True
        self._seen = pb_date(datetime.now(timezone.utc))
        self._spoken_until = self._seen

    def poll_once(self):
        login = read_login()
        if not login:
            self.status = "нет входа"
            return
        server, token, me, muted = login
        since = pb_date(datetime.now(timezone.utc) - timedelta(days=2))
        params = {"filter": f"created > '{since}' && author != '{me}'", "sort": "-created", "perPage": "6",
                  "expand": "author,chat",
                  "fields": "id,chat,created,text,files,expand.author.name,expand.author.username,expand.chat.name,expand.chat.is_group"}
        r = requests.get(f"{server}/api/collections/messages/records", params=params, headers={"Authorization": token}, timeout=10)
        if r.status_code in (401, 403):
            self.status = "войди в Winter Chat"
            return
        r.raise_for_status()
        self.messages = format_items(r.json(), muted)
        self.new_count = sum(1 for m in self.messages if m["created"] > self._spoken_until)
        self.status = "ok"

    def run(self):
        last = None
        while self.running:
            if self.cfg is not None and not self.cfg.get("f_winterchat", True):
                self.status = "выключено в настройках"
                self.messages, self.new_count = [], 0
                time.sleep(30)
                continue
            try:
                self.poll_once()
            except Exception as e:  # noqa: BLE001
                self.status = "сервер недоступен"
                if last != self.status:  # пишем в журнал один раз, а не каждые 20 секунд
                    log.get().info("winter chat: сервер недоступен (%s)", e.__class__.__name__)
            if last != self.status and self.status == "ok" and last is not None:
                log.get().info("winter chat: снова на связи")
            last = self.status
            time.sleep(20 if self.status == "ok" else 60)

    def read_aloud(self) -> str:
        if self.status != "ok":
            if self.status == "нет входа":
                return "Я не вижу Winter Chat на этом компьютере. Войдите в него, и я буду следить за сообщениями."
            return "Не могу связаться с сервером Winter Chat."
        new = [m for m in self.messages if m["created"] > self._spoken_until]
        if not new:
            return "Новых сообщений нет."
        self._spoken_until = new[0]["created"]
        self.new_count = 0
        parts = []
        for m in reversed(new[:3]):
            where = f" в группе {m['group']}" if m["group"] else ""
            parts.append(f"{m['who']}{where} пишет: {m['text']}")
        more = f" И ещё {len(new) - 3}." if len(new) > 3 else ""
        return " ".join(parts) + more


# --- отправка ------------------------------------------------------------------------------------
_NAME_ENDINGS = re.compile(r"(у|ю|е|ой|ей|ом|ем|ам|ям|ах|ях|и|а)$")


def _name_keys(s: str) -> list:
    """«Кириллу» ~ «Кирилл»: убираем падежные окончания для сравнения."""
    s = (s or "").strip().lower()
    out = [s]
    base = _NAME_ENDINGS.sub("", s)
    if base and base != s and len(base) >= 3:
        out.append(base)
    return out


def chat_targets(server, token, me) -> list:
    """[{id, name, group}] — личные чаты (имя друга) и группы (название)."""
    r = requests.get(f"{server}/api/collections/chats/records", headers={"Authorization": token}, timeout=10,
                     params={"perPage": "200", "sort": "-last_at", "expand": "members",
                             "fields": "id,name,is_group,members,expand.members.id,expand.members.name,expand.members.username"})
    r.raise_for_status()
    out = []
    for c in r.json().get("items", []) or []:
        if c.get("is_group"):
            if (c.get("name") or "").strip():
                out.append({"id": c["id"], "name": c["name"].strip(), "group": True, "aliases": []})
            continue
        others = [m for m in (c.get("expand") or {}).get("members", []) or [] if m.get("id") != me]
        if others:
            m = others[0]
            out.append({"id": c["id"], "name": (m.get("name") or m.get("username") or "").strip(), "group": False,
                        "aliases": [m.get("username") or ""]})
    return out


def find_target(targets, who: str):
    from .apps_index import similarity
    best, score = None, 0.0
    for t in targets:
        for cand in [t["name"]] + t["aliases"]:
            if not cand:
                continue
            for k in _name_keys(who):
                s = similarity(k, cand)
                if s > score:
                    best, score = t, s
    return best if score >= 0.6 else None


def send_message(who: str, text: str):
    """(успех, описание). Сообщение уходит от имени пользователя — как будто он написал сам в Winter Chat."""
    login = read_login()
    if not login:
        return False, "Winter Chat на этом ПК не найден или не выполнен вход"
    server, token, me, _ = login
    targets = chat_targets(server, token, me)
    t = find_target(targets, who)
    if not t:
        names = ", ".join(x["name"] for x in targets[:12])
        return False, f"не нашёл чат «{who}». Есть: {names}"
    r = requests.post(f"{server}/api/collections/messages/records", headers={"Authorization": token}, timeout=15,
                      json={"chat": t["id"], "text": text.strip()})
    if r.status_code in (401, 403):
        return False, "Winter Chat не пустил: войди в приложение заново"
    r.raise_for_status()
    return True, ("в группу " if t["group"] else "") + t["name"]


def resolve_name(who: str) -> str:
    """Как зовут получателя в Winter Chat (для подтверждения), или исходное имя."""
    login = read_login()
    if not login:
        return who
    try:
        t = find_target(chat_targets(*login[:3]), who)
        return (("группа " if t["group"] else "") + t["name"]) if t else who
    except Exception:  # noqa: BLE001
        return who


def tool_send(holder, need_confirm: bool, args: dict) -> str:
    """Инструмент мозга «отправить в Winter Chat». holder.pending_send хранит ждущее подтверждения сообщение.

    С подтверждением: первый вызов только спрашивает; отправка — когда модель вызовет ещё раз с confirmed=true
    в СЛЕДУЮЩЕЙ реплике пользователя (то есть он реально ответил «да»), а не в той же.
    """
    to, text = str(args.get("to") or "").strip(), str(args.get("text") or "").strip()
    if not to or not text:
        return "нужно: кому и что отправить"
    turn = int(args.get("_turn") or 0)
    if not need_confirm:
        ok, what = send_message(to, text)
        return f"отправлено: {what}" if ok else f"не отправилось: {what}"
    ps = holder.pending_send
    if (args.get("confirmed") and ps and time.time() < ps["until"] and turn > ps["turn"]
            and ps["to"].lower() == to.lower()):
        holder.pending_send = None
        ok, what = send_message(ps["to"], ps["text"])
        return f"отправлено: {what}" if ok else f"не отправилось: {what}"
    name = resolve_name(to)
    holder.pending_send = {"to": to, "name": name, "text": text, "until": time.time() + 120, "turn": turn}
    return (f"ещё НЕ отправлено. Спроси пользователя: «Отправить {name}: {text}?» — и отправляй только после его «да» "
            "(вызови send_winter_chat ещё раз с confirmed=true)")
