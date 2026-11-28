"""Новые сообщения из Winter Chat: Джарвис берёт вход из приложения Winter Chat на этом ПК."""
import glob
import json
import os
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
    def __init__(self):
        super().__init__(name="winterchat", daemon=True)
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
