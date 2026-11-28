"""Управление ПК с телефона через Winter Chat.

Джарвис заводит личную группу «Джарвис», где участник только ты. Пишешь туда с телефона «открой Steam» или
«скинь скриншот» — Джарвис на ПК выполняет и отвечает в этот же чат. Команды принимаются только от твоего
аккаунта и только в этой группе. Ответы Джарвиса начинаются с 🤖 — их он сам не читает как команды.
"""
import threading
import time
from datetime import datetime, timezone

import requests

from . import log
from .winterchat import pb_date, read_login

MARK = "🤖"
CHAT_NAME = "Джарвис"


def ensure_chat(server, token, me, known_id=""):
    """id личной группы «Джарвис» (создаёт, если её нет)."""
    h = {"Authorization": token}
    if known_id:
        r = requests.get(f"{server}/api/collections/chats/records/{known_id}", headers=h, timeout=10,
                         params={"fields": "id,members,is_group"})
        if r.ok and r.json().get("members") == [me]:
            return known_id
    r = requests.get(f"{server}/api/collections/chats/records", headers=h, timeout=10,
                     params={"filter": f"is_group = true && name = '{CHAT_NAME}'", "fields": "id,members", "perPage": "50"})
    r.raise_for_status()
    for c in r.json().get("items", []) or []:
        if c.get("members") == [me]:
            return c["id"]
    r = requests.post(f"{server}/api/collections/chats/records", headers=h, timeout=10,
                      json={"name": CHAT_NAME, "is_group": True, "members": [me]})
    r.raise_for_status()
    return r.json()["id"]


def post(server, token, chat_id, text="", png=None):
    h = {"Authorization": token}
    text = f"{MARK} {text}".strip()
    if png:
        r = requests.post(f"{server}/api/collections/messages/records", headers=h, timeout=30,
                          data={"chat": chat_id, "text": text}, files={"files": ("screenshot.png", png, "image/png")})
    else:
        r = requests.post(f"{server}/api/collections/messages/records", headers=h, timeout=15,
                          json={"chat": chat_id, "text": text[:4000]})
    r.raise_for_status()


def new_commands(items, me, since: str):
    """Команды: мои сообщения после since, не ответы Джарвиса. Старые сверху."""
    out = []
    for m in items or []:
        text = (m.get("text") or "").strip()
        if m.get("author") != me or not text or text.startswith(MARK) or m.get("created", "") <= since:
            continue
        out.append(m)
    return sorted(out, key=lambda m: m.get("created", ""))


class Remote(threading.Thread):
    """Опрос группы «Джарвис». handler(text) → (ответ, png или None)."""

    def __init__(self, cfg, handler):
        super().__init__(name="remote", daemon=True)
        self.cfg = cfg
        self.handler = handler
        self.status = "выключено"
        self._since = pb_date(datetime.now(timezone.utc))
        self._wake = threading.Event()

    def poke(self):
        self._wake.set()

    def run(self):
        last_status = None
        while True:
            if not self.cfg.get("f_remote"):
                self.status = "выключено"
                self._since = pb_date(datetime.now(timezone.utc))  # не выполняем то, что писали, пока было выключено
            else:
                try:
                    self.poll_once()
                except Exception as e:  # noqa: BLE001
                    self.status = f"нет связи с Winter Chat ({e.__class__.__name__})"
            if self.status != last_status:
                log.get().info("удалёнка: %s", self.status)
                last_status = self.status
            self._wake.wait(5 if self.cfg.get("f_remote") else 30)
            self._wake.clear()

    def poll_once(self):
        login = read_login()
        if not login:
            self.status = "нет входа в Winter Chat на этом ПК"
            return
        server, token, me, _ = login
        cid = ensure_chat(server, token, me, self.cfg.get("remote_chat_id") or "")
        if cid != self.cfg.get("remote_chat_id"):
            self.cfg.set("remote_chat_id", cid)
            post(server, token, cid, "Я на связи. Пиши сюда команды: «открой Steam», «скинь скриншот», "
                                     "«что на экране?», «громкость 30», «выключи компьютер через 10 минут»…")
        r = requests.get(f"{server}/api/collections/messages/records", headers={"Authorization": token}, timeout=10,
                         params={"filter": f"chat = '{cid}' && created > '{self._since}'", "sort": "-created",
                                 "perPage": "10", "fields": "id,author,text,created"})
        r.raise_for_status()
        self.status = "на связи"
        for m in new_commands(r.json().get("items"), me, self._since):
            self._since = max(self._since, m["created"])
            text = m["text"].strip()
            log.get().info("удалёнка: команда (%d симв.)", len(text))
            try:
                reply, png = self.handler(text)
            except Exception as e:  # noqa: BLE001
                reply, png = f"Ошибка: {e}", None
            post(server, token, cid, reply or "Готово.", png)
            time.sleep(0.3)
