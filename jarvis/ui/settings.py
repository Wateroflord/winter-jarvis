"""Окно настроек Джарвиса и первое приветствие (установка «мозга»)."""
import os
import subprocess
import threading

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSlider,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .. import APP_TITLE, VERSION, gpu_pack, log, silero, stt, tts, web, winapi
from ..audio import beep, default_name, list_inputs, list_outputs, scan_inputs
from ..llm import PERSONAS, RECOMMENDED
from ..paths import data_dir, exe_path
from .theme import QSS

COMMANDS = """<b>Скажи «Джарвис» и команду</b> (или нажми горячую клавишу и говори без «Джарвис»):<br><br>
• Джарвис, <i>открой Steam / Discord / Телеграм / ютуб / Baldur's Gate</i><br>
• Джарвис, <i>закрой хром</i><br>
• Джарвис, <i>громкость 40</i> · <i>громче</i> · <i>тише</i> · <i>выключи звук</i><br>
• Джарвис, <i>пауза</i> · <i>следующий трек</i> · <i>что играет</i><br>
• Джарвис, <i>таймер на 10 минут</i> · <i>напомни через полчаса проверить духовку</i><br>
• Джарвис, <i>сделай скриншот</i><br>
• Джарвис, <i>найди на ютубе обзор БГ3</i> · <i>загугли погоду</i><br>
• Джарвис, <i>как там система</i> · <i>температура видеокарты</i><br>
• Джарвис, <i>что пишут в чате</i> (Winter Chat)<br>
• Джарвис, <i>настрой интерфейс</i> · <i>скрой интерфейс</i> · <i>скрой часы</i><br>
• Джарвис, <i>выключи компьютер</i> (спросит подтверждение)<br>
• Джарвис, <i>какая погода</i> · <i>погода в Кракове на неделю</i><br>
• Джарвис, <i>запомни, что я люблю пиццу</i> · <i>что ты обо мне знаешь</i> · <i>забудь про пиццу</i><br>
• Джарвис, <i>сверни все окна</i> · <i>сверни окно</i> · <i>закрой окно</i> · <i>открой папку загрузки</i><br>
• Джарвис, <i>выключи компьютер через 30 минут</i> · <i>отмени выключение</i> · <i>напечатай привет</i><br>
• Джарвис, <i>открой чат</i> — текстовый чат; <b>держи Ctrl+Alt+V</b> и говори — текст уйдёт в чат<br>
• <b>Держи Ctrl+Alt+D</b> и говори — текст напечатается в любое окно (Discord, браузер, Unity)<br>
• Джарвис, <i>доброе утро</i> — погода и громкие новости · <i>какие новости</i><br>
• Джарвис, <i>как по-польски «где касса»</i> · <i>переведи, что он скажет по-польски</i><br>
• Джарвис, <i>что у меня на экране</i> · <i>что за ошибка на экране</i><br>
• Джарвис, <i>открой проект FalseMemory</i> · <i>собери билд</i> · <i>что за ошибка в Unity / в Роблоксе</i> · <i>открой мою игру в Роблоксе</i><br>
• Джарвис, <i>напиши Кириллу, что буду через час</i> (Winter Chat, переспросит перед отправкой)<br>
• Джарвис, <i>включи перевод</i> (экрана / звука / речи) · <i>включи переозвучку</i> · <i>переведи, что на экране</i> · <b>Ctrl+Alt+T</b><br>
• Джарвис, <i>создай сценарий «отдых»: открой Steam и Discord, громкость 40</i> — потом просто <i>отдых</i><br>
• Джарвис, <i>сколько я наиграл в BG3</i> · <i>что со скидкой в желаемом</i> · <i>найди файл резюме</i> · <i>разбери загрузки</i> · <i>что занимает место</i><br>
• Любой вопрос — ответит «мозг», при необходимости поищет в интернете: <i>Джарвис, когда выходит GTA 6?</i><br>
• <i>Стоп</i> — замолчать. Можно говорить по-русски, по-украински и на суржике."""


def _row(*ws):
    h = QHBoxLayout()
    for w in ws:
        if w == "stretch":
            h.addStretch(1)
        else:
            h.addWidget(w)
    return h


def _label(text, name=None, wrap=True):
    lb = QLabel(text)
    lb.setWordWrap(wrap)
    if name:
        lb.setObjectName(name)
    lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    lb.setOpenExternalLinks(True)
    return lb


class JobRow(QWidget):
    """Кнопка + полоска прогресса + статус для фоновой задачи."""

    def __init__(self, job, button_text):
        super().__init__()
        self.job = job
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.btn = QPushButton(button_text)
        self.btn.clicked.connect(self.start)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.hide()
        self.status = _label("", "muted")
        v.addLayout(_row(self.btn, "stretch"))
        v.addWidget(self.bar)
        v.addWidget(self.status)
        job.progress.connect(self._on_progress)
        job.finished.connect(self._on_done)
        if job.running:
            self.btn.setEnabled(False)
            self.bar.show()

    def start(self):
        self.btn.setEnabled(False)
        self.bar.show()
        self.bar.setRange(0, 0)
        self.status.setObjectName("muted")
        self.status.setText("Начинаю…")
        self.job.start()

    def _on_progress(self, text, frac):
        if frac >= 0:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(frac * 1000))
        else:
            self.bar.setRange(0, 0)
        self.status.setText(text)

    def _on_done(self, ok, msg):
        self.btn.setEnabled(True)
        self.bar.hide()
        self.status.setObjectName("ok" if ok else "err")
        self.status.setStyleSheet("")
        self.status.setText(("✓ " if ok else "Ошибка: ") + msg)


class SettingsDialog(QDialog):
    ui_call = Signal(object)  # выполнить функцию в окне (из фонового потока)

    def __init__(self, app_ctx):
        super().__init__()
        self.ui_call.connect(self._run_ui)
        self.ctx = app_ctx
        self.cfg = app_ctx.cfg
        self.a = app_ctx.assistant
        self.setWindowTitle(f"{APP_TITLE} — настройки")
        self.setStyleSheet(QSS)
        self.resize(720, 640)
        v = QVBoxLayout(self)
        head = QLabel("Д Ж А Р В И С")
        head.setObjectName("h1")
        self.listen_btn = QPushButton()
        self.listen_btn.setMinimumHeight(38)
        self.listen_btn.clicked.connect(lambda: self.a.set_listening(not self.cfg.get("listening")))
        self.state_lbl = _label("", "muted", wrap=False)
        v.addLayout(_row(head, "stretch", _label(f"версия {VERSION}", "muted", wrap=False)))
        v.addLayout(_row(self.listen_btn, self.state_lbl, "stretch"))
        self.tabs = QTabWidget()
        v.addWidget(self.tabs)
        self.tabs.addTab(self._scroll(self._tab_main()), "Основное")
        self.tabs.addTab(self._scroll(self._tab_mic()), "Микрофон")
        self.tabs.addTab(self._scroll(self._tab_stt()), "Распознавание")
        self.tabs.addTab(self._scroll(self._tab_brain()), "Мозг")
        self.tabs.addTab(self._tab_memory(), "Память")
        self.tabs.addTab(self._scroll(self._tab_voice()), "Голос")
        self.tabs.addTab(self._scroll(self._tab_hud()), "HUD")
        self.tabs.addTab(self._scroll(self._tab_features()), "Возможности")
        self.tabs.addTab(self._tab_scenarios(), "Сценарии")
        self.tabs.addTab(self._scroll(self._tab_about()), "Команды")
        close = QPushButton("Закрыть")
        close.clicked.connect(self.close)
        v.addLayout(_row("stretch", close))
        # В QDialog Enter в любом поле «нажимает» кнопку по умолчанию — здесь это выключало прослушивание.
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
            b.setDefault(False)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(250)

    def _run_ui(self, fn):
        fn()

    def _on_heard_raw(self, t):
        self.last_heard.setText(f"Последнее, что услышал: «{t}»")

    @staticmethod
    def _scroll(w):
        # длинные пункты списков не должны растягивать вкладку шире окна (иначе текст обрезается справа)
        for cb in w.findChildren(QComboBox):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(16)
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        s.setWidget(w)
        return s

    def open_tab(self, name):
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == name:
                self.tabs.setCurrentIndex(i)

    # --- вкладки --------------------------------------------------------------------------------
    def _tab_main(self):
        w = QWidget()
        f = QFormLayout(w)
        addr = QLineEdit(self.cfg.get("address"))
        addr.editingFinished.connect(lambda: self.cfg.set("address", addr.text().strip() or "сэр"))
        f.addRow("Как обращаться к тебе", addr)
        wake = QCheckBox("Всегда слушать слово «Джарвис»")
        wake.setChecked(bool(self.cfg.get("wake_enabled")))
        wake.toggled.connect(lambda on: self.cfg.set("wake_enabled", on))
        f.addRow(wake)
        extra = QLineEdit(", ".join(w for w in self.cfg.get("wake_words") if w != "джарвис"))
        extra.setPlaceholderText("например: пятница, компьютер")
        extra.editingFinished.connect(lambda: self.cfg.set(
            "wake_words", ["джарвис"] + [x.strip().lower() for x in extra.text().split(",") if x.strip()]))
        f.addRow("Другие имена (через запятую)", extra)
        fol = QSpinBox()
        fol.setRange(0, 30)
        fol.setSuffix(" с")
        fol.setValue(int(self.cfg.get("followup_seconds") or 0))
        fol.valueChanged.connect(lambda x: self.cfg.set("followup_seconds", x))
        f.addRow("После ответа слушать без «Джарвис»", fol)
        auto = QCheckBox("Запускать вместе с Windows")
        auto.setChecked(bool(self.cfg.get("autostart")))
        auto.toggled.connect(self._autostart)
        f.addRow(auto)
        f.addRow(_label("<b>Горячие клавиши</b> (работают и в играх в оконном режиме без рамки):", "h2"))
        for key, title in (("hotkey_listen", "Сказать команду (без «Джарвис»)"), ("hotkey_mute", "Не слушать / слушать"),
                           ("hotkey_chat", "Чат с Джарвисом"), ("hotkey_ptt", "Держать — говорить в чат"),
                           ("hotkey_dictate", "Держать — диктовка в любое окно"),
                           ("hotkey_live", "Перевод в реальном времени"),
                           ("hotkey_clip", "Клип: сохранить последние секунды"),
                           ("hotkey_hud", "Показать / скрыть HUD"), ("hotkey_edit", "Настроить HUD")):
            e = QLineEdit(self.cfg.get(key))
            e.setPlaceholderText("например Ctrl+Alt+J")
            e.editingFinished.connect(lambda k=key, ed=e: self._set_hotkey(k, ed.text()))
            f.addRow(title, e)
        self.hk_status = _label("", "warn")
        f.addRow(self.hk_status)
        self._show_hotkey_status()
        return w

    def _set_hotkey(self, key, text):
        self.cfg.set(key, text.strip())
        self.ctx.register_hotkeys()
        self._show_hotkey_status()

    def _show_hotkey_status(self):
        failed = self.ctx.hotkeys.failed if self.ctx.hotkeys else []
        self.hk_status.setText(("Эти сочетания заняты другой программой: " + ", ".join(failed)) if failed else "")

    def _autostart(self, on):
        self.cfg.set("autostart", on)
        try:
            winapi.set_autostart(on, f'"{exe_path()}" --autostart' if winapi.is_frozen() else exe_path())
        except Exception as e:  # noqa: BLE001
            log.get().warning("autostart: %s", e)

    def _tab_mic(self):
        w = QWidget()
        f = QFormLayout(w)
        self.mic_box = QComboBox()
        self.out_box = QComboBox()
        self._fill_devices()
        self.mic_box.currentIndexChanged.connect(lambda _i: self.cfg.set("mic_device", self.mic_box.currentData() or ""))
        self.out_box.currentIndexChanged.connect(lambda _i: self.cfg.set("out_device", self.out_box.currentData() or ""))
        f.addRow("Микрофон (вход)", self.mic_box)
        f.addRow("Наушники / колонки (выход)", self.out_box)
        refresh = QPushButton("Обновить список")
        refresh.clicked.connect(self._fill_devices)
        self.find_btn = QPushButton("Найти мой микрофон")
        self.find_btn.setToolTip("Нажми и говори 5 секунд — Джарвис выберет микрофон, который тебя слышит лучше всех")
        self.find_btn.clicked.connect(self._find_mic)
        self.find_out = _label("", "muted")
        test_out = QPushButton("Проверить звук")
        test_out.clicked.connect(lambda: (beep("start"), self.a.say_only("Проверка звука. Вы меня слышите?")))
        f.addRow(_row(refresh, test_out, self.find_btn, "stretch"))
        f.addRow(self.find_out)
        sens = QSlider(Qt.Orientation.Horizontal)
        sens.setRange(1, 10)
        sens.setValue(int(self.cfg.get("mic_sensitivity") or 5))
        sens.valueChanged.connect(lambda x: self.cfg.set("mic_sensitivity", x))
        f.addRow("Чувствительность", _row(_label("тихо", "muted", False), sens, _label("громко", "muted", False)))
        self.level = QProgressBar()
        self.level.setRange(0, 100)
        self.level.setTextVisible(False)
        f.addRow("Уровень", self.level)
        self.mic_status = _label("", "muted")
        f.addRow(self.mic_status)
        g = QGroupBox("Проверка распознавания")
        gv = QVBoxLayout(g)
        self.test_btn = QPushButton("Проверить: нажми и скажи любую фразу")
        self.test_btn.clicked.connect(self._mic_test)
        self.test_out = _label("", "h2")
        self.last_heard = _label("Последнее, что услышал: —", "muted")
        self.a.heard_raw.connect(self._on_heard_raw)
        gv.addLayout(_row(self.test_btn, "stretch"))
        gv.addWidget(self.test_out)
        gv.addWidget(self.last_heard)
        f.addRow(g)
        f.addRow(_label("Полоска «Уровень» должна прыгать, когда говоришь. Если не прыгает — выбран не тот микрофон. "
                        "Если Джарвис реагирует на шум игры — уменьши чувствительность, если не слышит тебя — увеличь.",
                        "muted"))
        return w

    def _fill_devices(self):
        for box, kind, names, key in ((self.mic_box, "in", list_inputs(), "mic_device"),
                                      (self.out_box, "out", list_outputs(), "out_device")):
            box.blockSignals(True)
            box.clear()
            d = default_name(kind)
            box.addItem(f"Как в Windows{f' ({d})' if d else ''}", "")
            for n in names:
                box.addItem(n, n)
            cur = self.cfg.get(key) or ""
            i = box.findData(cur)
            if i < 0 and cur:
                box.addItem(f"{cur} (не подключено)", cur)
                i = box.count() - 1
            box.setCurrentIndex(max(0, i))
            box.blockSignals(False)

    def _find_mic(self):
        self.find_btn.setEnabled(False)
        self.find_out.setText("Говори что-нибудь 5 секунд… (например: «раз, два, три, Джарвис»)")

        def work():
            try:
                res = scan_inputs(5.0)
            except Exception as e:  # noqa: BLE001
                res, err = [], str(e)
            else:
                err = ""
            self.ui_call.emit(lambda: self._find_mic_done(res, err))

        threading.Thread(target=work, daemon=True).start()

    def _find_mic_done(self, res, err):
        self.find_btn.setEnabled(True)
        if err or not res:
            self.find_out.setText(f"Не получилось проверить микрофоны: {err or 'нет микрофонов'}")
            return
        lines = [f"{'█' * max(1, int(p * 20))}{'░' * (20 - max(1, int(p * 20)))}  {n}" for n, p in res[:5]]
        best, p = res[0]
        if p < 0.08:
            self.find_out.setText("Ни один микрофон тебя почти не услышал. Проверь кнопку выключения на микрофоне "
                                  "и громкость микрофона в Windows.\n" + "\n".join(lines))
            return
        i = self.mic_box.findData(best)
        if i >= 0:
            self.mic_box.setCurrentIndex(i)
        self.find_out.setText(f"✓ Выбран: {best}\n" + "\n".join(lines))

    def _mic_test(self):
        if not self.a.ready_stt:
            self.test_out.setText(f"Ещё не готово: {self.a.loading_text()}. Подожди, пока скачается.")
            return
        if not self.cfg.get("listening"):
            self.a.mic.force_listen(12)
        self.test_btn.setEnabled(False)
        self.test_out.setText("Говори…")
        self.a.test_callback = lambda text: self.ui_call.emit(lambda: self._mic_test_done(text))
        QTimer.singleShot(12000, self._mic_test_timeout)

    def _mic_test_done(self, text):
        self.test_btn.setEnabled(True)
        self.test_out.setText(f"Распознано: «{text}»")

    def _mic_test_timeout(self):
        if self.a.test_callback is not None:
            self.a.test_callback = None
            self.test_btn.setEnabled(True)
            self.test_out.setText("Ничего не услышал. Проверь микрофон и полоску «Уровень».")

    def _tab_stt(self):
        w = QWidget()
        v = QVBoxLayout(w)
        f = QFormLayout()
        model = QComboBox()
        for k, (_repo, desc) in stt.MODELS.items():
            if k != "tiny":
                model.addItem(f"{k} — {desc}", k)
        model.setCurrentIndex(max(0, model.findData(self.cfg.get("stt_model"))))
        model.currentIndexChanged.connect(lambda _i: self.cfg.set("stt_model", model.currentData()))
        f.addRow("Модель", model)
        lang = QComboBox()
        for k, t in (("ru", "Русский (суржик тоже понимает)"), ("uk", "Украинский"), ("auto", "Определять сам")):
            lang.addItem(t, k)
        lang.setCurrentIndex(max(0, lang.findData(self.cfg.get("stt_language"))))
        lang.currentIndexChanged.connect(lambda _i: self.cfg.set("stt_language", lang.currentData()))
        f.addRow("Язык", lang)
        dev = QComboBox()
        for k, t in (("auto", "Авто (видеокарта, если есть пакет)"), ("cuda", "Видеокарта NVIDIA"), ("cpu", "Процессор")):
            dev.addItem(t, k)
        dev.setCurrentIndex(max(0, dev.findData(self.cfg.get("stt_device"))))
        dev.currentIndexChanged.connect(lambda _i: self.cfg.set("stt_device", dev.currentData()))
        f.addRow("Где считать", dev)
        v.addLayout(f)
        self.stt_status = _label("", "muted")
        v.addWidget(self.stt_status)
        v.addWidget(JobRow(self.ctx.job("stt_reload"), "Применить (перезагрузить распознавание)"))
        g = QGroupBox("Ускорение видеокартой")
        gv = QVBoxLayout(g)
        gv.addWidget(_label("Распознавание на видеокарте в 3–5 раз быстрее и позволяет взять самую точную модель "
                            "(large-v3-turbo). Нужен пакет NVIDIA cuBLAS + cuDNN (~1 ГБ, скачивается один раз).", "muted"))
        self.gpu_status = _label("", "muted")
        gv.addWidget(self.gpu_status)
        gv.addWidget(JobRow(self.ctx.job("gpu_pack"), "Скачать пакет для видеокарты"))
        v.addWidget(g)
        v.addStretch(1)
        return w

    def _tab_brain(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(_label("«Мозг» — локальная нейросеть, с ней Джарвис отвечает на любые вопросы и сам решает, что сделать. "
                           "Работает через бесплатную программу <b>Ollama</b> прямо на твоей видеокарте, без интернета.",
                           "muted"))
        en = QCheckBox("Использовать мозг")
        en.setChecked(bool(self.cfg.get("llm_enabled")))
        en.toggled.connect(lambda on: self.cfg.set("llm_enabled", on))
        v.addWidget(en)
        chat = QPushButton(f"💬 Открыть чат с Джарвисом ({self.cfg.get('hotkey_chat')})")
        chat.setObjectName("primary")
        chat.clicked.connect(lambda: self.ctx.show_chat())
        v.addLayout(_row(chat, "stretch"))
        pf = QFormLayout()
        persona = QComboBox()
        for k, (title, _t) in PERSONAS.items():
            persona.addItem(title, k)
        persona.setCurrentIndex(max(0, persona.findData(self.cfg.get("llm_persona") or "movie")))
        persona.currentIndexChanged.connect(lambda _i: self.cfg.set("llm_persona", persona.currentData()))
        pf.addRow("Характер", persona)
        city = QLineEdit(self.cfg.get("home_city") or "")
        city.setPlaceholderText("например: Краков — для «какая погода» без города")
        city.editingFinished.connect(lambda: self.cfg.set("home_city", city.text().strip()))
        pf.addRow("Мой город", city)
        net = QCheckBox("Интернет: погода, поиск, чтение страниц")
        net.setChecked(bool(self.cfg.get("llm_internet")))
        net.toggled.connect(lambda on: self.cfg.set("llm_internet", on))
        pf.addRow(net)
        v.addLayout(pf)
        g = QGroupBox("Поиск в интернете")
        gv = QVBoxLayout(g)
        gv.addWidget(_label("Погода и поиск работают сразу и бесплатно: поиск идёт через сервисы поиска для ИИ (Tavily, "
                            "Firecrawl) без аккаунта, но с дневным лимитом. Если Джарвис скажет, что поиск не отвечает, — "
                            "создай бесплатный ключ (app.tavily.com — 1000 поисков в месяц, или firecrawl.dev, без карты) "
                            "и вставь его сюда.", "muted"))
        kf = QFormLayout()
        tkey = QLineEdit(self.cfg.get("tavily_api_key") or "")
        tkey.setEchoMode(QLineEdit.Password)
        tkey.setPlaceholderText("необязательно — ключ с app.tavily.com")
        tkey.editingFinished.connect(lambda: (self.cfg.set("tavily_api_key", tkey.text().strip()), web.reset()))
        kf.addRow("Ключ Tavily", tkey)
        fkey = QLineEdit(self.cfg.get("firecrawl_api_key") or "")
        fkey.setEchoMode(QLineEdit.Password)
        fkey.setPlaceholderText("необязательно — ключ с firecrawl.dev")
        fkey.editingFinished.connect(lambda: (self.cfg.set("firecrawl_api_key", fkey.text().strip()), web.reset()))
        kf.addRow("Ключ Firecrawl", fkey)
        gv.addLayout(kf)
        chk = QPushButton("Проверить поиск")
        chk.clicked.connect(self._test_search)
        gv.addLayout(_row(chk, "stretch"))
        self.search_out = _label("", "muted")
        self.search_out.setTextFormat(Qt.TextFormat.RichText)
        self.search_out.setOpenExternalLinks(True)
        self.search_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        gv.addWidget(self.search_out)
        v.addWidget(g)
        g2 = QGroupBox("Зрение, Winter Chat, Unity и Roblox")
        f2 = QFormLayout(g2)
        self.vision_lbl = _label("Зрение («что на экране?»): проверяю…", "muted")
        f2.addRow(self.vision_lbl)
        vm = QLineEdit(self.cfg.get("vision_model") or "")
        vm.setPlaceholderText(f"пусто — та же модель ({self.cfg.get('llm_model')})")
        vm.editingFinished.connect(lambda: (self.cfg.set("vision_model", vm.text().strip()), self._check_vision()))
        f2.addRow("Модель для зрения", vm)
        wc = QCheckBox("Переспрашивать перед отправкой сообщения в Winter Chat")
        wc.setChecked(bool(self.cfg.get("winterchat_confirm", True)))
        wc.toggled.connect(lambda on: self.cfg.set("winterchat_confirm", on))
        f2.addRow(wc)
        rp = QPlainTextEdit(self.cfg.get("roblox_places") or "")
        rp.setPlaceholderText("Моя игра = https://www.roblox.com/games/1234567890/...\n(файлы .rbxl из Документов находятся сами)")
        rp.setFixedHeight(70)
        rp.textChanged.connect(lambda: self.cfg.set("roblox_places", rp.toPlainText()))
        f2.addRow("Места Roblox", rp)
        f2.addRow(_label("Проекты Unity берутся из Unity Hub. Скажи: «открой проект …», «собери билд …», "
                         "«что за ошибка в Unity?», «открой мою игру в Роблоксе».", "muted"))
        v.addWidget(g2)
        QTimer.singleShot(500, self._check_vision)
        self.brain_status = _label("Проверяю…", "muted")
        v.addWidget(self.brain_status)
        v.addWidget(JobRow(self.ctx.job("ollama_install"), "Установить Ollama и модель"))
        f = QFormLayout()
        self.model_box = QComboBox()
        self.model_box.setEditable(True)
        for name, desc in RECOMMENDED:
            self.model_box.addItem(f"{name} — {desc}", name)
        cur = self.cfg.get("llm_model")
        i = self.model_box.findData(cur)
        if i < 0:
            self.model_box.addItem(cur, cur)
            i = self.model_box.count() - 1
        self.model_box.setCurrentIndex(i)
        self.model_box.currentIndexChanged.connect(self._model_changed)
        f.addRow("Модель", self.model_box)
        keep = QComboBox()
        for k, t in (("2m", "2 минуты (больше памяти играм)"), ("10m", "10 минут"), ("30m", "30 минут"), ("-1", "Всегда в памяти")):
            keep.addItem(t, k)
        keep.setCurrentIndex(max(0, keep.findData(self.cfg.get("llm_keep_alive"))))
        keep.currentIndexChanged.connect(lambda _i: self.cfg.set("llm_keep_alive", keep.currentData()))
        f.addRow("Выгружать из видеопамяти через", keep)
        v.addLayout(f)
        v.addWidget(JobRow(self.ctx.job("llm_pull"), "Скачать выбранную модель"))
        test = QPushButton("Проверить: «Привет, кто ты?»")
        self.test_out = _label("", "muted")
        test.clicked.connect(self._test_brain)
        v.addLayout(_row(test, "stretch"))
        v.addWidget(self.test_out)
        v.addStretch(1)
        self._refresh_brain()
        return w

    def _model_changed(self, _i):
        name = self.model_box.currentData() or self.model_box.currentText().split(" — ")[0].strip()
        if name:
            self.cfg.set("llm_model", name)
        self._refresh_brain()

    def _refresh_brain(self):
        def work():
            llm = self.a.llm
            if not llm.installed():
                s, n = "Ollama не установлена.", "warn"
            elif not llm.running():
                s, n = "Ollama установлена, но не запущена — Джарвис запустит её сам.", "warn"
            elif not llm.has_model():
                s, n = f"Ollama работает, но модель {self.cfg.get('llm_model')} не скачана.", "warn"
            else:
                s, n = f"✓ Мозг готов: {self.cfg.get('llm_model')}", "ok"
            self.ui_call.emit(lambda: self._set_brain_status(s, n))

        threading.Thread(target=work, daemon=True).start()

    def _set_brain_status(self, s, n):
        self.brain_status.setText(s)
        self.brain_status.setObjectName(n)
        self.brain_status.setStyleSheet(self.brain_status.styleSheet())
        self.brain_status.style().unpolish(self.brain_status)
        self.brain_status.style().polish(self.brain_status)

    def _test_brain(self):
        self.test_out.setText("Думаю…")

        def work():
            try:
                if not self.a.llm_available():
                    raise RuntimeError("мозг не запущен")
                ans = self.a.llm.chat("Привет, кто ты? Ответь одним предложением.", lambda n, a: "ок")
            except Exception as e:  # noqa: BLE001
                ans = f"Ошибка: {e}"
            self.ui_call.emit(lambda: self.test_out.setText(ans))

        threading.Thread(target=work, daemon=True).start()

    def _check_vision(self):
        def work():
            caps = self.a.llm.capabilities(self.a.llm.vision_model())
            model = self.a.llm.vision_model()
            if not caps:
                txt = f"Зрение: не могу спросить Ollama про модель {model} (мозг не запущен или модель не скачана)"
            elif "vision" in caps:
                txt = f"✓ Зрение работает: {model} понимает картинки — спроси «что у меня на экране?»"
            else:
                txt = f"Модель {model} не понимает картинки — впиши ниже модель с поддержкой изображений и скачай её"
            self.ui_call.emit(lambda: self.vision_lbl.setText(txt))
        threading.Thread(target=work, daemon=True).start()

    def _test_search(self):
        self.search_out.setText("Ищу «Baldur's Gate 3 последний патч»…")

        def work():
            web.reset()
            try:
                res = web.search("Baldur's Gate 3 последний патч")
                user = web.ollama_user() if web._state["last"] == "ollama" else ""
                src = {"tavily": "✓ Поиск работает (Tavily)", "firecrawl": "✓ Поиск работает (Firecrawl)",
                       "ollama": "✓ Веб-поиск Ollama работает" + (f" (аккаунт {user})" if user else ""),
                       "wikipedia": "Нашлось только в Википедии — поиск не ответил",
                       "": "Ничего не нашлось"}.get(web._state["last"], f"✓ Нашёл через {web._state['last']}")
                txt = src + (f": {res[0]['title']}" if res else "")
            except Exception as e:  # noqa: BLE001
                txt = f"Ошибка: {e}"
            self.ui_call.emit(lambda: self.search_out.setText(txt))

        threading.Thread(target=work, daemon=True).start()

    def _tab_memory(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(_label("Что Джарвис помнит о тебе. Скажи «Джарвис, запомни, что…» или «забудь про…». "
                           "Хранится только на этом ПК (папка Джарвиса, memory.json).", "muted"))
        self.mem_list = QListWidget()
        v.addWidget(self.mem_list, 1)
        add = QLineEdit()
        add.setPlaceholderText("Добавить вручную: например «Меня зовут Макс»")
        add_btn = QPushButton("Добавить")

        def do_add():
            if add.text().strip():
                self.a.memory.add(add.text().strip())
                add.clear()
                self._fill_memory()

        add.returnPressed.connect(do_add)
        add_btn.clicked.connect(do_add)
        v.addLayout(_row(add, add_btn))
        rm = QPushButton("Удалить выбранное")
        rm.clicked.connect(lambda: (self.a.memory.remove_index(self.mem_list.currentRow()), self._fill_memory()))
        clear = QPushButton("Забыть всё")
        clear.clicked.connect(lambda: (self.a.memory.forget("всё"), self._fill_memory()))
        v.addLayout(_row(rm, clear, "stretch"))
        self._fill_memory()
        return w

    def _fill_memory(self):
        self.mem_list.clear()
        for f in self.a.memory.facts:
            self.mem_list.addItem(f["text"])

    def showEvent(self, e):
        super().showEvent(e)
        if hasattr(self, "mem_list"):
            self._fill_memory()

    def _tab_voice(self):
        w = QWidget()
        f = QFormLayout(w)
        en = QCheckBox("Отвечать голосом")
        en.setChecked(bool(self.cfg.get("tts_enabled")))
        en.toggled.connect(lambda on: self.cfg.set("tts_enabled", on))
        f.addRow(en)
        voice = QComboBox()
        for k, (_p, t) in tts.VOICES.items():
            voice.addItem(t, k)
        voice.setCurrentIndex(max(0, voice.findData(self.cfg.get("tts_voice"))))
        voice.currentIndexChanged.connect(lambda _i: (self.cfg.set("tts_voice", voice.currentData()), self.ctx.job("tts_reload").start()))
        eng = QComboBox()
        eng.addItem("Piper — быстрый, лёгкий", "piper")
        eng.addItem("Silero — живее (ставится отдельно)", "silero")
        eng.setCurrentIndex(max(0, eng.findData(self.cfg.get("tts_engine") or "piper")))
        eng.currentIndexChanged.connect(lambda _i: self.cfg.set("tts_engine", eng.currentData()))
        f.addRow("Движок голоса", eng)
        f.addRow("Голос Piper", voice)
        sp = QComboBox()
        for k, t in silero.SPEAKERS.items():
            sp.addItem(t, k)
        sp.setCurrentIndex(max(0, sp.findData(self.cfg.get("silero_speaker") or "aidar")))
        sp.currentIndexChanged.connect(lambda _i: self.cfg.set("silero_speaker", sp.currentData()))
        f.addRow("Голос Silero", sp)
        f.addRow(JobRow(self.ctx.job("silero"), "Установить Silero (~250 МБ)" if not silero.installed()
                        else "Переустановить Silero"))
        f.addRow(_label("Silero звучит естественнее Piper, работает на процессоре. Лицензия моделей Silero — только "
                        "для личного некоммерческого использования.", "muted"))
        speed = QSlider(Qt.Orientation.Horizontal)
        speed.setRange(70, 150)
        speed.setValue(int(float(self.cfg.get("tts_speed") or 1.0) * 100))
        speed.valueChanged.connect(lambda x: self.cfg.set("tts_speed", x / 100))
        f.addRow("Скорость", speed)
        vol = QSlider(Qt.Orientation.Horizontal)
        vol.setRange(10, 100)
        vol.setValue(int(float(self.cfg.get("tts_volume") or 0.9) * 100))
        vol.valueChanged.connect(lambda x: self.cfg.set("tts_volume", x / 100))
        f.addRow("Громкость", vol)
        test = QPushButton("Проверить голос")
        test.clicked.connect(lambda: self.a.say_only(f"Все системы в норме, {self.cfg.get('address')}."))
        f.addRow(test)
        f.addRow(JobRow(self.ctx.job("tts_reload"), "Перезагрузить голос"))
        return w

    def _tab_hud(self):
        w = QWidget()
        f = QFormLayout(w)
        hud = self.ctx.hud
        en = QCheckBox("Показывать HUD")
        en.setChecked(bool(self.cfg.get("hud_enabled")))
        en.toggled.connect(hud.set_visible)
        f.addRow(en)
        edit = QPushButton("Настроить расположение и виджеты…")
        edit.clicked.connect(lambda: (hud.set_edit(True), self.showMinimized()))
        f.addRow(edit)
        allh = QCheckBox("Показывать всё, что слышу (даже фразы без «Джарвис»)")
        allh.setChecked(bool(self.cfg.get("show_all_heard")))
        allh.toggled.connect(lambda on: self.cfg.set("show_all_heard", on))
        f.addRow(allh)
        anim = QCheckBox("Анимации")
        anim.setChecked(bool(self.cfg.get("hud_animations")))
        anim.toggled.connect(lambda on: self.cfg.set("hud_animations", on))
        f.addRow(anim)
        op = QSlider(Qt.Orientation.Horizontal)
        op.setRange(25, 100)
        op.setValue(int(hud.opacity * 100))
        op.valueChanged.connect(lambda x: hud.set_opacity(x / 100))
        f.addRow("Прозрачность", op)
        scr = QComboBox()
        for i, s in enumerate(QGuiApplication.screens()):
            g = s.geometry()
            scr.addItem(f"Экран {i + 1}: {g.width()}×{g.height()}", i)
        scr.setCurrentIndex(max(0, scr.findData(int(self.cfg.get("hud_screen") or 0))))
        scr.currentIndexChanged.connect(lambda _i: (self.cfg.set("hud_screen", scr.currentData()), hud.place_all()))
        f.addRow("Монитор", scr)
        gm = QCheckBox("Игровой режим: когда игра или видео на весь экран — оставлять только выбранные виджеты")
        gm.setChecked(bool(self.cfg.get("game_mode", True)))
        gm.toggled.connect(lambda on: self.cfg.set("game_mode", on))
        f.addRow(gm)
        names = {"dialog": "Субтитры", "clock": "Часы", "cpu": "Процессор", "gpu": "Видеокарта", "ram": "Память",
                 "net": "Сеть", "music": "Музыка", "timers": "Таймеры", "core": "Ядро", "chat": "Winter Chat", "disk": "Диск"}
        keep = set(self.cfg.get("game_widgets") or [])
        gw = QWidget()
        grid = QGridLayout(gw)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, (wid, title) in enumerate(names.items()):
            cb = QCheckBox(title)
            cb.setChecked(wid in keep)

            def flip(on, wid=wid):
                cur = [x for x in (self.cfg.get("game_widgets") or []) if x != wid] + ([wid] if on else [])
                self.cfg.set("game_widgets", cur)
                if hud.game:
                    hud.show_all()
            cb.toggled.connect(flip)
            grid.addWidget(cb, i // 4, i % 4)
        f.addRow("В игре оставить", gw)
        f.addRow(_label("FPS в HUD пока не показываю: Windows отдаёт его только программам с правами администратора "
                        "(или через RivaTuner). Видна загрузка и температура видеокарты.", "muted"))
        f.addRow(_label("HUD виден поверх игр в режиме «Оконный без рамки» (Borderless). В полноэкранном режиме "
                        "Windows не даёт рисовать поверх игры.<br><br>Температура процессора: Windows не отдаёт её "
                        "без прав администратора. Запусти бесплатный <a href='https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases'>"
                        "LibreHardwareMonitor</a> и включи в нём Options → Remote Web Server — Джарвис возьмёт температуру оттуда.",
                        "muted"))
        return w

    def _tab_features(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(_label("Выключенная возможность не держит фоновых задач, не занимает горячую клавишу и не попадает в "
                           "подсказки мозгу — Джарвис отвечает быстрее и меньше грузит ПК.", "muted"))
        f = QFormLayout()
        items = [
            ("wake_enabled", "Слово «Джарвис» (микрофон слушает всё время)", True),
            ("llm_enabled", "Мозг — нейросеть (больше всего видеопамяти)", True),
            ("llm_internet", "Интернет: погода и поиск", True),
            ("f_news", "Брифинг «доброе утро» и новости", True),
            ("f_vision", "Зрение: «что на экране», перевод текста с экрана", True),
            ("f_translate", "Переводчик голосом и перевод в реальном времени", True),
            ("game_mode", "Игровой режим HUD (проверка окна раз в 2 с)", True),
            ("f_dictate", "Диктовка в любое окно (держи Ctrl+Alt+D)", True),
            ("f_winterchat", "Winter Chat: следить за сообщениями и писать друзьям", True),
            ("f_presence", "Статус «🎮 играет в …» в Winter Chat, пока запущена игра", True),
            ("f_dev", "Unity и Roblox", True),
            ("f_steam", "Steam: часы, скидки, загрузки", True),
            ("f_files", "Файлы: поиск, разбор Загрузок, место на диске", True),
            ("f_scenarios", "Свои сценарии", True),
        ]
        for key, title, dflt in items:
            cb = QCheckBox(title)
            cb.setChecked(bool(self.cfg.get(key, dflt)))
            cb.toggled.connect(lambda on, key=key: self.cfg.set(key, on))
            f.addRow(cb)
        v.addLayout(f)
        g = QGroupBox("Перевод в реальном времени")
        gv = QVBoxLayout(g)
        gv.addWidget(_label("Отдельное окно поверх всего: речь вокруг, звук ПК (видео, игры, Discord) или текст на экране "
                            "→ по-русски. Можно включить переозвучку русским голосом. Пока окно закрыто — ничего не "
                            "работает. Горячая клавиша: Ctrl+Alt+T.", "muted"))
        lb = QPushButton("Открыть / закрыть окно перевода")
        lb.clicked.connect(lambda: self.ctx.set_live(not (self.ctx._live is not None and self.ctx._live.isVisible())))
        gv.addLayout(_row(lb, "stretch"))
        v.addWidget(g)
        g2 = QGroupBox("Управление ПК с телефона (через Winter Chat)")
        gv2 = QVBoxLayout(g2)
        gv2.addWidget(_label("Джарвис заведёт в Winter Chat личную группу «Джарвис», где участник только ты. Пиши туда с "
                             "телефона: «открой Steam», «скинь скриншот», «что на экране?», «выключи компьютер через 10 "
                             "минут» — Джарвис выполнит и ответит. Команды принимаются только от твоего аккаунта. "
                             "Работает, пока ПК и сервер Winter Chat включены.", "muted"))
        rc = QCheckBox("Включить управление с телефона")
        rc.setChecked(bool(self.cfg.get("f_remote")))
        rc.toggled.connect(lambda on: self.cfg.set("f_remote", on))
        self.remote_lbl = _label("", "muted")
        gv2.addWidget(rc)
        gv2.addWidget(self.remote_lbl)
        v.addWidget(g2)
        v.addWidget(self._clips_box())
        v.addStretch(1)
        t = QTimer(w)
        t.timeout.connect(lambda: self.remote_lbl.setText("Состояние: " + (getattr(self.ctx, "remote", None).status
                                                                            if getattr(self.ctx, "remote", None) else "—")))
        t.timeout.connect(lambda: self.dota_lbl.setText("Дота: " + (getattr(self.ctx, "dota_clips", None).status
                                                                       if getattr(self.ctx, "dota_clips", None) else "—")))
        t.timeout.connect(lambda: self.clips_lbl.setText("Состояние: " + (getattr(self.ctx, "clips", None).status
                                                                           if getattr(self.ctx, "clips", None) else "—")))
        t.start(1500)
        return w

    def _clips_box(self):
        """Клипы из игр: настройки записи и куда отправлять."""
        g = QGroupBox("Клипы из игр (как ShadowPlay)")
        gv = QVBoxLayout(g)
        gv.addWidget(_label("Джарвис всё время держит в памяти последние секунды экрана и звука ПК. Нажал "
                            f"<b>{self.cfg.get('hotkey_clip') or 'Ctrl+Alt+R'}</b> (или сказал «Джарвис, сохрани клип») — "
                            "клип сохраняется в «Видео» → «Jarvis Clips» и сразу улетает в Winter Chat. "
                            "Пишет видеокарта (NVENC/AMF), на FPS в игре почти не влияет. При первом включении "
                            "Джарвис скачает ffmpeg (≈100–150 МБ).", "muted"))
        en = QCheckBox("Включить клипы")
        en.setChecked(bool(self.cfg.get("f_clips")))
        en.toggled.connect(lambda on: self.cfg.set("f_clips", on))
        gv.addWidget(en)
        f = QFormLayout()
        sec = QComboBox()
        for s_ in (15, 30, 60, 120):
            sec.addItem(f"{s_} секунд", s_)
        sec.setCurrentIndex(max(0, sec.findData(int(self.cfg.get("clips_seconds") or 30))))
        sec.currentIndexChanged.connect(lambda _i: self.cfg.set("clips_seconds", sec.currentData()))
        f.addRow("Длина клипа", sec)
        fps = QComboBox()
        fps.addItem("60 кадров/с", 60)
        fps.addItem("30 кадров/с (легче для ПК)", 30)
        fps.setCurrentIndex(0 if int(self.cfg.get("clips_fps") or 60) >= 60 else 1)
        fps.currentIndexChanged.connect(lambda _i: self.cfg.set("clips_fps", fps.currentData()))
        f.addRow("Плавность", fps)
        mon = QComboBox()
        for i, scr in enumerate(QGuiApplication.screens()):
            mon.addItem(f"Монитор {i + 1}: {scr.size().width()}×{scr.size().height()}", i)
        mon.setCurrentIndex(max(0, mon.findData(int(self.cfg.get("clips_monitor") or 0))))
        mon.currentIndexChanged.connect(lambda _i: self.cfg.set("clips_monitor", mon.currentData()))
        f.addRow("Что писать", mon)
        gv.addLayout(f)
        au = QCheckBox("Со звуком ПК (игра, Discord, музыка)")
        au.setChecked(bool(self.cfg.get("clips_audio", True)))
        au.toggled.connect(lambda on: self.cfg.set("clips_audio", on))
        gv.addWidget(au)
        snd = QCheckBox("Сразу отправлять клип в Winter Chat")
        snd.setChecked(bool(self.cfg.get("clips_send", True)))
        snd.toggled.connect(lambda on: self.cfg.set("clips_send", on))
        gv.addWidget(snd)
        target = QLabel()

        def show_target():
            name = self.cfg.get("clips_chat_name") or ""
            target.setText("Куда: " + (f"«{name}»" if self.cfg.get("clips_chat_id") else "личная группа «Джарвис» (видно только тебе)"))

        def pick():
            from PySide6.QtWidgets import QInputDialog
            from ..winterchat import chat_targets, read_login
            login = read_login()
            if not login:
                target.setText("Winter Chat на этом ПК не найден — войди в приложение Winter Chat")
                return
            try:
                ts = chat_targets(*login[:3])
            except Exception as e:  # noqa: BLE001
                target.setText(f"Не получил список чатов: {e}")
                return
            names = ["Личная группа «Джарвис»"] + [("Группа " if t["group"] else "") + t["name"] for t in ts]
            item, ok = QInputDialog.getItem(self, "Куда кидать клипы", "Чат:", names, 0, False)
            if not ok:
                return
            i = names.index(item)
            self.cfg.set("clips_chat_id", "" if i == 0 else ts[i - 1]["id"])
            self.cfg.set("clips_chat_name", "" if i == 0 else ts[i - 1]["name"])
            show_target()

        show_target()
        pb = QPushButton("Выбрать чат…")
        pb.clicked.connect(pick)
        op = QPushButton("Открыть папку клипов")

        def open_dir():
            from ..clips import clips_dir
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(clips_dir())))

        op.clicked.connect(open_dir)
        gv.addWidget(target)
        gv.addLayout(_row(pb, op, "stretch"))
        self.clips_lbl = _label("", "muted")
        gv.addWidget(self.clips_lbl)
        gv.addWidget(_label("<b>Авто-клипы в Dota 2</b> — Джарвис сам сохраняет клип после серии убийств и победы. "
                            "Один раз допиши в Steam → Dota 2 → Свойства → Параметры запуска: <b>-gamestateintegration</b>",
                            "muted"))
        dm = QComboBox()
        for code, title in (("multi", "Серии убийств (2+) и победа"), ("all", "Каждое убийство и победа"), ("off", "Выключено")):
            dm.addItem(title, code)
        dm.setCurrentIndex(max(0, dm.findData(self.cfg.get("clips_dota") or "multi")))
        dm.currentIndexChanged.connect(lambda _i: self.cfg.set("clips_dota", dm.currentData()))
        ds = QCheckBox("Авто-клипы тоже отправлять в Winter Chat")
        ds.setChecked(bool(self.cfg.get("clips_dota_send")))
        ds.toggled.connect(lambda on: self.cfg.set("clips_dota_send", on))
        gv.addLayout(_row(QLabel("Когда сохранять:"), dm, "stretch"))
        gv.addWidget(ds)
        self.dota_lbl = _label("", "muted")
        gv.addWidget(self.dota_lbl)
        return g

    def _tab_scenarios(self):
        from ..scenarios import STEP_TYPES, clean
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(_label("Свой сценарий: фраза → несколько действий по очереди. Скажи «Джарвис, режим работы» — и он "
                           "откроет всё сразу. Можно создать и голосом: «Джарвис, создай сценарий „отдых“: открой Steam "
                           "и Discord, громкость 40».", "muted"))
        top = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(_label("Мои сценарии", "h2"))
        self.sc_list = QListWidget()
        self.sc_list.setMaximumWidth(200)
        left.addWidget(self.sc_list, 1)
        self.sc_empty = _label("Пока пусто — заполни справа и нажми «Сохранить».", "muted")
        self.sc_empty.setMaximumWidth(200)
        left.addWidget(self.sc_empty)
        top.addLayout(left)
        ed = QVBoxLayout()
        ff = QFormLayout()
        self.sc_name = QLineEdit()
        self.sc_name.setPlaceholderText("Режим работы")
        self.sc_phr = QLineEdit()
        self.sc_phr.setPlaceholderText("другие фразы через запятую: работаем, рабочий режим")
        ff.addRow("Название", self.sc_name)
        ff.addRow("Ещё фразы", self.sc_phr)
        ed.addLayout(ff)
        self.sc_steps = QVBoxLayout()
        stepbox = QWidget()
        stepbox.setLayout(self.sc_steps)
        ed.addWidget(stepbox)
        addb = QPushButton("+ шаг")
        save = QPushButton("Сохранить")
        test = QPushButton("Запустить")
        dele = QPushButton("Удалить")
        new = QPushButton("Новый")
        ed.addLayout(_row(addb, "stretch", new, test, save, dele))
        ed.addStretch(1)
        top.addLayout(ed, 1)
        v.addLayout(top, 1)
        self._sc_rows = []

        def add_step(do="open", arg=""):
            row = QHBoxLayout()
            cb = QComboBox()
            for k, t in STEP_TYPES.items():
                cb.addItem(t, k)
            cb.setCurrentIndex(max(0, cb.findData(do)))
            le = QLineEdit(arg)
            rm = QPushButton("×")
            rm.setToolTip("Убрать шаг")
            rm.setFixedWidth(34)
            rm.setStyleSheet("padding: 4px 0; font-size: 16px;")
            holder = QWidget()
            holder.setLayout(row)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(cb, 2)
            row.addWidget(le, 3)
            row.addWidget(rm)
            item = (holder, cb, le)
            self._sc_rows.append(item)
            rm.clicked.connect(lambda: (self._sc_rows.remove(item), holder.deleteLater()))
            self.sc_steps.addWidget(holder)

        def load(i):
            for holder, _cb, _le in self._sc_rows:
                holder.deleteLater()
            self._sc_rows.clear()
            scs = self.cfg.get("scenarios") or []
            if 0 <= i < len(scs):
                sc = scs[i]
                self.sc_name.setText(sc["name"])
                self.sc_phr.setText(", ".join(p for p in sc.get("phrases", []) if p != sc["name"]))
                for st in sc["steps"]:
                    add_step(st["do"], st["arg"])
            else:
                self.sc_name.clear()
                self.sc_phr.clear()
                add_step()

        def refill(select=None):
            self.sc_list.blockSignals(True)
            self.sc_list.clear()
            for sc in self.cfg.get("scenarios") or []:
                self.sc_list.addItem(sc["name"])
            self.sc_list.blockSignals(False)
            self.sc_empty.setVisible(self.sc_list.count() == 0)
            if select is not None:
                self.sc_list.setCurrentRow(select)
            load(self.sc_list.currentRow())

        def current():
            return clean({"name": self.sc_name.text(), "phrases": self.sc_phr.text(),
                          "steps": [{"do": cb.currentData(), "arg": le.text()} for _h, cb, le in self._sc_rows]})

        def do_save():
            sc = current()
            if not sc:
                self.sc_name.setPlaceholderText("Нужно название и хотя бы один шаг")
                return
            scs = [x for i, x in enumerate(self.cfg.get("scenarios") or []) if i != self.sc_list.currentRow()]
            scs = [x for x in scs if x["name"].lower() != sc["name"].lower()] + [sc]
            self.cfg.set("scenarios", scs)
            refill(len(scs) - 1)

        def do_delete():
            i = self.sc_list.currentRow()
            scs = list(self.cfg.get("scenarios") or [])
            if 0 <= i < len(scs):
                scs.pop(i)
                self.cfg.set("scenarios", scs)
            refill(min(i, len(scs) - 1) if scs else None)

        def do_test():
            sc = current()
            if sc:
                self.a.run_scenario(sc)

        self.sc_list.currentRowChanged.connect(load)
        addb.clicked.connect(lambda: add_step())
        save.clicked.connect(do_save)
        dele.clicked.connect(do_delete)
        test.clicked.connect(do_test)
        new.clicked.connect(lambda: (self.sc_list.setCurrentRow(-1), load(-1)))
        refill(0 if self.cfg.get("scenarios") else None)
        return w

    def _tab_about(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(_label(COMMANDS))
        b1 = QPushButton("Открыть папку Джарвиса")
        b1.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))))
        b2 = QPushButton("Открыть журнал")
        b2.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir() / "jarvis.log"))))
        v.addLayout(_row(b1, b2, "stretch"))
        v.addStretch(1)
        return w

    # --- обновление -----------------------------------------------------------------------------
    def _tick(self):
        if not self.isVisible():
            return
        a = self.a
        on = bool(self.cfg.get("listening"))
        self.listen_btn.setText("🎙  Слушаю — нажми, чтобы выключить" if on else "⏸  Не слушаю — нажми, чтобы включить")
        self.listen_btn.setObjectName("primary" if on else "")
        self.listen_btn.style().unpolish(self.listen_btn)
        self.listen_btn.style().polish(self.listen_btn)
        self.state_lbl.setText(a.detail)
        self.level.setValue(int(a.mic.level * 100))
        if not a.mic.is_open:
            self.mic_status.setText(a.mic.error or "Микрофон выключен (пауза)")
        elif a.mic.silent:
            self.mic_status.setText("⚠ " + a.mic.error)
        else:
            self.mic_status.setText(f"Слушаю: {a.mic.device_name}")
        dev = {"cuda": "видеокарте", "cpu": "процессоре"}.get(a.stt.device, "—")
        if not a.ready_stt:
            self.stt_status.setText(f"Ещё не готово: {a.loading_text()}")
        else:
            self.stt_status.setText(f"Сейчас: модель {a.stt.loaded_name or '—'} на {dev}" + (f" · {a.stt.error}" if a.stt.error else ""))
        if gpu_pack.installed():
            self.gpu_status.setText("✓ Пакет для видеокарты установлен")
        else:
            self.gpu_status.setText("Пакет не установлен")


class WelcomeDialog(QDialog):
    """Первый запуск: что такое Джарвис и установка мозга одной кнопкой."""

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("Добро пожаловать")
        self.setStyleSheet(QSS)
        self.resize(560, 460)
        v = QVBoxLayout(self)
        h = QLabel("Д Ж А Р В И С")
        h.setObjectName("h1")
        v.addWidget(h)
        v.addWidget(_label(
            "Привет! Я уже скачиваю <b>слух</b> (распознавание речи, ~0.5 ГБ) и <b>голос</b> (~60 МБ) — это нужно один раз.<br><br>"
            "Скажи <b>«Джарвис, открой Steam»</b> или нажми <b>Ctrl+Alt+J</b> и говори.<br>"
            "<b>Ctrl+Alt+H</b> — настроить HUD (перетаскивать виджеты), <b>Ctrl+Alt+K</b> — показать/скрыть HUD.<br><br>"
            "Чтобы я мог <b>разговаривать и отвечать на любые вопросы</b>, нужен «мозг»: бесплатная программа Ollama "
            "и нейросеть Qwen 3.5 (~7 ГБ). Всё работает на твоём ПК, без интернета и подписок."))
        v.addWidget(JobRow(ctx.job("ollama_install"), "Установить мозг (Ollama + Qwen 3.5)"))
        if gpu_pack.has_nvidia() and not gpu_pack.installed():
            v.addWidget(_label("У тебя видеокарта NVIDIA — можно ускорить распознавание речи (пакет ~1 ГБ):", "muted"))
            v.addWidget(JobRow(ctx.job("gpu_pack"), "Ускорить видеокартой"))
        v.addStretch(1)
        ok = QPushButton("Готово")
        ok.setObjectName("primary")
        ok.clicked.connect(self.accept)
        v.addLayout(_row(_label("Установка продолжится, даже если закрыть это окно.", "muted"), "stretch", ok))


def open_path(p):
    try:
        os.startfile(str(p))  # noqa: S606
    except Exception:  # noqa: BLE001
        subprocess.Popen(["xdg-open", str(p)])
