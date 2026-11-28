"""Текстовый чат с Джарвисом: тот же «мозг» (локальная нейросеть) и те же инструменты, что у голоса.

Открывается по Ctrl+Alt+C, из трея, из настроек или фразой «Джарвис, открой чат».
Держи Ctrl+Alt+V (или кнопку 🎙) и говори — распознанный текст отправится сюда.
"""
import html
import re
import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QTextDocument
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTextBrowser, QVBoxLayout,
                               QWidget)

from .. import log, router
from ..paths import resource
from .theme import QSS

CHAT_QSS = QSS + """
QTextBrowser { background: #040e16; border: 1px solid rgba(86,214,255,90); padding: 6px; font-size: 14px; }
QPlainTextEdit { background: #0a1d2b; border: 1px solid rgba(86,214,255,140); padding: 6px; font-size: 14px; }
QPushButton#mic { font-size: 18px; min-width: 44px; }
QPushButton#mic:pressed { background: #ff5454; }
QPushButton#send { font-size: 16px; min-width: 44px; background: #56d6ff; color: #02131e; font-weight: 600; }
"""

TOOL_NAMES = {
    "internet_search": "ищу в интернете", "read_webpage": "читаю страницу", "weather": "смотрю погоду",
    "open_app": "открываю", "close_app": "закрываю", "open_folder": "открываю папку", "open_url": "открываю ссылку",
    "web_search": "открываю поиск", "set_volume": "громкость", "media": "музыка", "set_timer": "таймер",
    "take_screenshot": "скриншот", "system_status": "смотрю систему", "window": "окно", "type_text": "печатаю",
    "shutdown_timer": "выключение по таймеру", "power": "питание", "remember": "запоминаю", "forget": "забываю",
    "read_winter_chat": "читаю Winter Chat", "send_winter_chat": "Winter Chat", "morning_briefing": "собираю брифинг",
    "news": "читаю новости", "look_at_screen": "смотрю на экран", "say_translation": "произношу перевод",
    "listen_foreign": "слушаю собеседника", "dev_projects": "смотрю проекты", "open_unity_project": "открываю Unity",
    "unity_build": "собираю билд", "open_roblox_place": "открываю Roblox Studio", "dev_errors": "читаю лог ошибок",
    "translate": "перевожу", "create_scenario": "сохраняю сценарий", "delete_scenario": "удаляю сценарий",
    "list_scenarios": "сценарии", "run_scenario": "запускаю сценарий", "steam_playtime": "смотрю Steam",
    "steam_wishlist_sales": "скидки Steam", "steam_downloads": "загрузки Steam", "find_files": "ищу файл",
    "open_file": "открываю файл", "sort_downloads": "смотрю Загрузки", "sort_downloads_confirm": "раскладываю Загрузки",
    "undo_sort": "возвращаю файлы", "disk_usage": "смотрю диск", "translate_screen": "перевожу экран",
    "live_translate": "перевод в реальном времени",
}


LANG_NAMES = {"pl": "на польский", "en": "на английский", "uk": "на украинский", "de": "на немецкий"}


def md_to_html(text: str) -> str:
    doc = QTextDocument()
    doc.setMarkdown(text or "")
    h = doc.toHtml()
    m = re.search(r"<body[^>]*>(.*)</body>", h, re.S)
    return m.group(1) if m else html.escape(text)


class _Input(QPlainTextEdit):
    submit = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submit.emit()
            return
        super().keyPressEvent(e)


class ChatWindow(QWidget):
    piece = Signal(str)
    tool = Signal(str, str)
    done = Signal(str)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.a = ctx.assistant
        self.cfg = ctx.cfg
        self.msgs = []      # {"role": "user"|"jarvis", "text", "tools": [..]}
        self.busy = False
        self.setWindowTitle("Джарвис — чат")
        self.setWindowIcon(QIcon(str(resource("assets/icon/icon.png"))))
        self.setStyleSheet(CHAT_QSS)
        self.resize(600, 760)
        v = QVBoxLayout(self)
        head = QLabel("Д Ж А Р В И С  ·  Ч А Т")
        head.setObjectName("h1")
        self.model_lbl = QLabel("")
        self.model_lbl.setObjectName("muted")
        self.speak = QCheckBox("🔊 Озвучивать")
        self.speak.setChecked(bool(self.cfg.get("chat_speak")))
        self.speak.toggled.connect(lambda on: self.cfg.set("chat_speak", on))
        new = QPushButton("Новый разговор")
        new.clicked.connect(self.new_chat)
        top = QHBoxLayout()
        top.addWidget(head)
        top.addStretch(1)
        top.addWidget(self.speak)
        top.addWidget(new)
        v.addLayout(top)
        v.addWidget(self.model_lbl)
        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(True)
        v.addWidget(self.view, 1)
        self.input = _Input()
        self.input.setPlaceholderText("Напиши сообщение… Enter — отправить, Shift+Enter — новая строка")
        self.input.setFixedHeight(84)
        self.input.submit.connect(self._send_input)
        self.mic = QPushButton("🎙")
        self.mic.setObjectName("mic")
        self.mic.setToolTip("Держи и говори — отпусти, и текст отправится")
        self.mic.pressed.connect(lambda: self.a.ptt_start(0))
        self.mic.released.connect(self.a.ptt_release)
        self.send_btn = QPushButton("➤")
        self.send_btn.setObjectName("send")
        self.send_btn.clicked.connect(self._send_input)
        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        col = QVBoxLayout()
        col.addWidget(self.send_btn)
        col.addWidget(self.mic)
        row.addLayout(col)
        v.addLayout(row)
        self.hint = QLabel("")
        self.hint.setObjectName("muted")
        v.addWidget(self.hint)
        self.piece.connect(self._on_piece)
        self.tool.connect(self._on_tool)
        self.done.connect(self._on_done)
        self.a.ptt_text.connect(self.on_voice_text)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(60)
        self._render_timer.timeout.connect(self.render)
        self._refresh_labels()
        self.render()

    def _refresh_labels(self):
        self.model_lbl.setText(f"Мозг: {self.cfg.get('llm_model')} · работает на твоём ПК, без подписок")
        self.hint.setText(f"Держи {self.cfg.get('hotkey_ptt')} (или 🎙) и говори — текст придёт сюда. "
                          f"{self.cfg.get('hotkey_chat')} — открыть/скрыть чат.")

    # --- показ ------------------------------------------------------------------------------------
    def toggle(self):
        if self.isVisible() and self.isActiveWindow():
            self.hide()
        else:
            self.open()

    def open(self):
        self._refresh_labels()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def closeEvent(self, e):
        e.ignore()
        self.hide()

    # --- сообщения ------------------------------------------------------------------------------
    def new_chat(self):
        if self.busy:
            return
        self.a.chat_llm.reset()
        self.msgs = []
        self.render()

    def on_voice_text(self, text):
        self.open()
        self.send(text, voice=True)

    def _send_input(self):
        text = self.input.toPlainText().strip()
        if text and not self.busy:
            self.input.clear()
            self.send(text)

    def send(self, text, voice=False):
        if self.busy:
            self.input.setPlainText(text)
            return
        self.msgs.append({"role": "user", "text": text, "voice": voice})
        self.msgs.append({"role": "jarvis", "text": "", "tools": []})
        self.busy = True
        self.send_btn.setEnabled(False)
        self.render()
        speak = bool(self.cfg.get("chat_speak"))
        threading.Thread(target=self._work, args=(text, speak), name="chat", daemon=True).start()

    def _work(self, text, speak):
        a = self.a
        try:
            sc = a.scenario_command(text)
            if sc:  # сценарии — точной командой, без нейросети
                self.tool.emit(sc[0], sc[1])
                self.done.emit(sc[2])
                return
            if not a.llm_available():
                if not a.llm.installed():
                    raise RuntimeError("Мозг не установлен: Настройки → «Мозг» → «Установить Ollama и модель».")
                raise RuntimeError("Мозг не запускается. Проверь Ollama в настройках.")
            if not a.chat_llm.has_model():
                raise RuntimeError(f"Модель {self.cfg.get('llm_model')} не скачана: Настройки → «Мозг».")
            it = router.match(text)
            if it and it.name == "translate":  # перевод — отдельным точным запросом и голосом нужного языка
                self.tool.emit("translate", LANG_NAMES.get(it.args["lang"], ""))
                tr = a.translate(it.args["text"], it.args["lang"])
                if a.ready_tts and a.cfg.get("tts_enabled"):
                    a.tts.say(tr, it.args["lang"])
                self.done.emit(tr)
                return
            if it and it.name == "briefing":
                self.tool.emit("morning_briefing", "")
                text = a.briefing_prompt()
            gpu = a.sensors.gpu.name if a.sensors and a.sensors.gpu.ok else "нет данных"
            on_sentence = (lambda s: a.tts.say(s)) if speak and a.ready_tts else None
            answer = a.chat_llm.chat(text, a.run_tool, gpu_name=gpu, mode="chat", on_piece=self.piece.emit,
                                     on_tool=lambda n, args: self.tool.emit(n, str(args.get("query") or args.get("name")
                                                                                  or args.get("city") or args.get("url") or "")),
                                     on_sentence=on_sentence)
            self.done.emit(answer or "")
        except Exception as e:  # noqa: BLE001
            log.get().warning("chat: %s", e)
            self.done.emit(f"⚠ {e}")

    def _on_piece(self, p):
        if self.msgs and self.msgs[-1]["role"] == "jarvis":
            self.msgs[-1]["text"] += p
            if not self._render_timer.isActive():
                self._render_timer.start()

    def _on_tool(self, name, arg):
        if self.msgs and self.msgs[-1]["role"] == "jarvis":
            label = TOOL_NAMES.get(name, name) + (f": {arg}" if arg else "")
            self.msgs[-1]["tools"].append(label)
            # после инструмента нейросеть пишет ответ заново — начатый текст не нужен
            self.msgs[-1]["text"] = ""
            self.render()

    def _on_done(self, answer):
        if self.msgs and self.msgs[-1]["role"] == "jarvis":
            if answer.startswith("⚠") or not self.msgs[-1]["text"].strip():
                self.msgs[-1]["text"] = answer or "…"
        self.busy = False
        self.send_btn.setEnabled(True)
        self.render()

    # --- отрисовка ------------------------------------------------------------------------------
    def render(self):
        parts = ["<div style='color:#cdf4ff'>"]
        if not self.msgs:
            parts.append("<p style='color:#7fb8cc'>Спроси что угодно: «какая погода завтра», «найди, когда выходит "
                         "новый патч для БГ3», «открой Steam», «запомни, что я люблю пиццу». "
                         "Джарвис умеет то же, что и голосом, а ещё отвечает подробно, со списками и кодом.</p>")
        for m in self.msgs:
            if m["role"] == "user":
                icon = "🎙 " if m.get("voice") else ""
                parts.append("<table align='right' cellpadding='9' cellspacing='0' bgcolor='#0f3d56' style='margin:6px 0 6px 60px'>"
                             f"<tr><td>{icon}{html.escape(m['text']).replace(chr(10), '<br>')}</td></tr></table>"
                             "<br clear='all'>")
            else:
                tools = "".join(f"<div style='color:#ffb040;font-size:12px'>🔧 {html.escape(t)}</div>" for t in m.get("tools", []))
                body = md_to_html(m["text"]) if m["text"] else "<span style='color:#7fb8cc'>думаю…</span>"
                parts.append("<table align='left' cellpadding='9' cellspacing='0' bgcolor='#0a1d2b' style='margin:6px 60px 6px 0'>"
                             f"<tr><td><div style='color:#56d6ff;font-size:11px;font-weight:600'>ДЖАРВИС</div>{tools}{body}"
                             "</td></tr></table><br clear='all'>")
        parts.append("</div>")
        sb = self.view.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 30
        self.view.setHtml("".join(parts))
        if at_bottom or self.busy:
            sb.setValue(sb.maximum())
