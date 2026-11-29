"""Джарвис целиком: слушает → понимает → делает → отвечает голосом. Состояния показывает HUD."""
import base64
import os
import random
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from . import devtools, filetools, log, news, router, scenarios, skills, steamtools, web, winapi, winterchat
from .audio import MicWorker, beep, normalize_phrase, set_output_config
from .llm import MONTHS, WEEKDAYS, Ollama
from .memory import Memory
from .router import yes_no
from . import stt as stt_mod
from .stt import STT
from .text import parse_duration, plural, say_duration, split_wake
from .tts import FOREIGN, TTS, is_downloaded

LANGS = {"pl": "польский", "en": "английский", "uk": "украинский", "de": "немецкий", "ru": "русский"}
# какие интенты от каких возможностей зависят (выключенная возможность — команда не выполняется)
INTENT_FEATURE = {"briefing": "news", "translate": "translate", "listen_foreign": "translate", "chat": "winterchat",
                  "live": "translate", "translate_screen": "vision"}
TRANSLATE_PROMPT = ("Ты профессиональный переводчик. Переведи текст пользователя на {lang} язык — естественно, как сказал бы "
                    "носитель в обычной жизни (магазин, работа, разговор). Ответь ТОЛЬКО переводом, без кавычек, "
                    "транскрипции и пояснений.")

STATE_TEXT = {
    "loading": "Загрузка…",
    "idle": "Жду «Джарвис»",
    "hotkey": "Жду кнопку",
    "listening": "Слушаю…",
    "thinking": "Думаю…",
    "speaking": "Говорю…",
    "error": "Ошибка",
    "paused": "Не слушаю (пауза)",
}


class Assistant(QObject):
    state_changed = Signal(str, str)   # состояние, подпись
    heard = Signal(str)                # что сказал пользователь (команда)
    heard_raw = Signal(str)            # всё, что распознал микрофон (даже без «Джарвис»)
    replied = Signal(str)              # что ответил Джарвис
    gui_action = Signal(str, object)   # действия, которые нужно сделать в окне (скриншот, HUD, настройки)
    timers_changed = Signal()
    progress = Signal(str, float)      # что загружается, доля
    ptt_text = Signal(str)             # «держи и говори»: распознанный текст для чата

    def __init__(self, cfg, sensors, media, chat):
        super().__init__()
        self.cfg = cfg
        set_output_config(cfg)
        web.CFG = cfg
        self.sensors = sensors
        self.media = media
        self.chat = chat
        self.mic = MicWorker(cfg)
        self.stt = STT(cfg)
        self.tts = TTS(cfg, on_start=self._tts_start, on_end=self._tts_end)
        self.memory = Memory()
        self.llm = Ollama(cfg, memory=self.memory)          # голосовой разговор
        self.chat_llm = Ollama(cfg, memory=self.memory)     # текстовый чат (своя история)
        self._ptt_timer = None
        self._ptt_vk = 0
        self._ptt_button = False
        self._ptt_mode = "chat"     # chat — текст в чат Джарвиса; type — напечатать в активное окно
        self.next_lang = ""         # переводчик: следующую фразу слушаем на этом языке
        self.foreign_until = 0.0
        self.pending_send = None    # Winter Chat: {"to", "name", "text", "until", "turn"} — ждём «да»
        self.pending_sort = None    # разбор Загрузок: (папка, план, до какого времени ждём «да», номер реплики)
        self.live_mic = None        # живой перевод речи вокруг: сюда идут фразы на чужом языке
        self.live = None            # LiveTranslator (создаёт окно перевода)
        self.remote_llm = Ollama(cfg, memory=self.memory)   # команды с телефона (своя история)
        self.apps = skills.Apps()
        self.state = "loading"
        self.detail = STATE_TEXT["loading"]
        self.await_until = 0.0
        self._listen_after_speech = False
        self._followup = False
        self.pending_power = None   # (действие, до какого времени ждём «да»)
        self.pending_timer = 0.0    # ждём «на сколько» после «поставь таймер»
        self.timers = []            # {"end", "total", "label"}
        self._tlock = threading.Lock()
        self.ready_stt = False
        self.ready_tts = False
        self._llm_ok_at = 0.0
        self.last_heard = ""
        self.last_raw = ""
        self.last_reply = ""
        self.load_what, self.load_frac = "", 0.0
        self.test_callback = None   # тест микрофона в настройках: следующая фраза уходит сюда
        self.progress.connect(self._remember_progress)
        cfg.on_change(self._on_cfg)

    # --- запуск ---------------------------------------------------------------------------------
    def start(self):
        self.tts.start()
        self.mic.start()
        threading.Thread(target=self._load_all, name="loader", daemon=True).start()
        threading.Thread(target=self._loop, name="brain", daemon=True).start()
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._check_timers)
        self._tick.start(500)

    def _load_all(self):
        try:
            self._set_state("loading", "Загружаю голос…")
            self.tts.load(lambda d, t: self.progress.emit("Скачиваю голос", d / t if t else 0))
            self.ready_tts = True
        except Exception as e:  # noqa: BLE001
            log.get().error("tts load: %s", e)
            self.tts.error = str(e)
        want = self.cfg.get("stt_model")
        fallback = None
        if not stt_mod.is_downloaded(want):
            fallback = next((m for m in ("small", "medium", "large-v3-turbo") if m != want and stt_mod.is_downloaded(m)), None)
        if fallback:
            # Нужная модель ещё не скачана — пока работаем на уже скачанной, нужную качаем в фоне.
            try:
                self._set_state("loading", "Загружаю слух…")
                self.stt.load(name=fallback)
                self.ready_stt = True
                threading.Thread(target=self._upgrade_stt, args=(want,), name="stt-upgrade", daemon=True).start()
            except Exception as e:  # noqa: BLE001
                log.get().warning("stt fallback %s: %s", fallback, e)
        for attempt in range(1000):
            if self.ready_stt:
                break
            try:
                self._set_state("loading", "Загружаю слух…")
                self.stt.load(lambda d, t: self.progress.emit("Скачиваю слух", d / t if t else 0))
                self.ready_stt = True
                break
            except Exception as e:  # noqa: BLE001
                log.get().error("stt load (попытка %d): %s", attempt + 1, e)
                self._set_state("loading", "Нет связи — повторю через 30 с")
                time.sleep(30)
        if not self.ready_stt:
            self._set_state("error", "Нет распознавания речи")
            return
        self.progress.emit("", 1.0)
        self._idle()
        first = not self.cfg.get("first_run_done")
        if first:
            self.cfg.set("first_run_done", True)
            self.reply(f"Джарвис к вашим услугам, {self.addr}. Скажите «Джарвис» и команду, например: Джарвис, сколько времени.",
                       followup=False)
        else:
            self.say_only(random.choice(["Системы запущены.", f"С возвращением, {self.addr}.", "Джарвис на связи."]))
        if self.cfg.get("llm_enabled") and self.llm.installed():
            def start_brain():
                if self.llm.start() and self.llm.has_model():
                    self.llm.warm_up()
            threading.Thread(target=start_brain, name="ollama-start", daemon=True).start()

    def _upgrade_stt(self, name):
        for attempt in range(100):
            try:
                stt_mod.download(name)
                self.stt.load(name=name)
                log.get().info("распознавание переключено на %s", name)
                return
            except Exception as e:  # noqa: BLE001
                log.get().warning("stt upgrade %s (попытка %d): %s", name, attempt + 1, e)
                time.sleep(60)

    def _remember_progress(self, what, frac):
        self.load_what, self.load_frac = what, frac

    def _on_cfg(self, key, value):
        if key == "listening" and self.ready_stt:
            self._idle()

    def loading_text(self) -> str:
        if self.load_what and self.load_frac < 1:
            return f"{self.load_what}: {int(self.load_frac * 100)}%"
        return "загружаю распознавание речи"

    @property
    def addr(self):
        return self.cfg.get("address") or "сэр"

    # --- состояние ------------------------------------------------------------------------------
    def _set_state(self, st, detail=None):
        self.state = st
        self.detail = detail or STATE_TEXT.get(st, st)
        self.state_changed.emit(self.state, self.detail)

    def _idle(self):
        if not self.ready_stt:
            self._set_state("loading", self.loading_text())
        elif time.time() < self.await_until and self.mic.active():
            self._set_state("listening")
        elif not self.cfg.get("listening"):
            self._set_state("paused", f"Не слушаю · {self.cfg.get('hotkey_listen')} — сказать команду")
        elif self.mic.silent:
            self._set_state("error", "Микрофон молчит — он выключен?")
        else:
            self._set_state("idle" if self.cfg.get("wake_enabled") else "hotkey",
                            None if self.cfg.get("wake_enabled") else f"Жми {self.cfg.get('hotkey_listen')}")

    def _ducking(self):
        return bool(self.live and self.live.running and self.cfg.get("live_dub") and self.cfg.get("live_duck", True))

    def _tts_start(self, dur):
        if self._ducking():
            skills.duck(True)
        self.mic.mute_for(dur + 0.6)
        self._set_state("speaking")

    def _tts_end(self):
        if not self.tts.q.empty():
            self.mic.mute_for(1.5)  # следующее предложение уже в очереди — микрофон не открываем
            return
        if skills._ducked:
            skills.duck(False)
        self.mic.unmute_after(0.35)
        if self._listen_after_speech:
            self._listen_after_speech = False
            self.await_until = time.time() + 8
        elif self._followup:
            self.await_until = time.time() + float(self.cfg.get("followup_seconds") or 0)
        self._followup = False
        self._idle()

    # --- голос ----------------------------------------------------------------------------------
    def say_only(self, text):
        if self.cfg.get("tts_enabled") and self.ready_tts:
            self.tts.say(text)

    def reply(self, text, followup=True):
        text = (text or "").strip()
        if not text:
            self._idle()
            return
        self.last_reply = text
        self.replied.emit(text)
        if self.cfg.get("tts_enabled") and self.ready_tts:
            self._followup = followup
            self.tts.say(text)
        else:
            if followup:
                self.await_until = time.time() + float(self.cfg.get("followup_seconds") or 0)
            self._idle()

    def listen_now(self):
        """Горячая клавиша: следующая фраза — команда (без слова «Джарвис»)."""
        self.tts.stop_speaking()
        if not self.ready_stt:
            beep("error")
            self.reply(f"Подождите, {self.addr}, я ещё не готов: {self.loading_text()}.", followup=False)
            return
        if not self.cfg.get("listening"):
            self.mic.force_listen(10)  # микрофон выключен — включаем на одну команду
        self.await_until = time.time() + 8
        beep("start")
        self._set_state("listening")

    # --- «держи и говори» (в чат) ----------------------------------------------------------------
    def dictate_start(self, vk: int):
        """Горячая клавиша диктовки: держишь — говоришь, отпустил — текст печатается в активное окно."""
        self.ptt_start(vk, mode="type")

    def ptt_start(self, vk: int, mode: str = "chat"):
        if not self.ready_stt:
            beep("error")
            self.reply(f"Подождите, я ещё не готов: {self.loading_text()}.", followup=False)
            return
        if self._ptt_timer is not None and self._ptt_timer.isActive():
            return
        self.tts.stop_speaking()
        self.mic.capture_start()
        beep("start")
        self._ptt_mode = mode
        self._set_state("listening", "Диктовка… отпустите клавиши — напечатаю" if mode == "type" else
                        "Говорите… отпустите клавиши — отправлю в чат")
        self._ptt_vk, self._ptt_t0 = vk, time.time()
        self._ptt_button = vk == 0
        if self._ptt_timer is None:
            self._ptt_timer = QTimer(self)
            self._ptt_timer.setInterval(40)
            self._ptt_timer.timeout.connect(self._ptt_poll)
        self._ptt_timer.start()

    def ptt_release(self):
        """Кнопка 🎙 в чате отпущена."""
        self._ptt_button = False

    def _ptt_poll(self):
        held = winapi.key_down(self._ptt_vk) if self._ptt_vk else self._ptt_button
        if held and time.time() - self._ptt_t0 < 90:
            return
        self._ptt_timer.stop()
        audio = self.mic.capture_stop()
        if not self.cfg.get("listening"):
            self.mic.force_until = 0
        beep("done")
        if len(audio) < 16000 * 0.3:
            self._idle()
            return
        self._set_state("thinking", "Распознаю…")
        threading.Thread(target=self._ptt_transcribe, args=(audio,), name="ptt", daemon=True).start()

    def _ptt_transcribe(self, audio):
        try:
            text = self.stt.transcribe(normalize_phrase(audio))
        except Exception as e:  # noqa: BLE001
            log.get().warning("ptt stt: %s", e)
            text = ""
        mode = self._ptt_mode
        if mode != "type":
            found, rest = split_wake(text, self.cfg.get("wake_words") or [])
            if found and rest:
                text = rest
        log.get().info("%s: %.1fs → %d симв.", "диктовка" if mode == "type" else "ptt", len(audio) / 16000, len(text))
        self._idle()
        if not text:
            return
        if mode == "type":
            winapi.wait_modifiers_released()
            winapi.type_text(text + " ")
        else:
            self.ptt_text.emit(text)

    def set_listening(self, on: bool, speak=True):
        """Кнопка «Не слушать»: микрофон полностью закрывается."""
        self.cfg.set("listening", bool(on))
        if on:
            beep("start")
            if speak:
                self.say_only("Снова слушаю.")
        else:
            self.await_until = 0
            self.mic.force_until = 0
            beep("off")
        self._idle()

    def stop_speaking(self):
        self.tts.stop_speaking()

    # --- главный цикл ---------------------------------------------------------------------------
    def _loop(self):
        while True:
            phrase = self.mic.phrases.get()
            if not self.ready_stt:
                continue
            foreign = self.next_lang if self.next_lang and time.time() < self.foreign_until else ""
            awaiting = time.time() < self.await_until or bool(foreign)
            if awaiting:
                self._set_state("thinking", "Распознаю…")
            live_mic = self.live_mic if not foreign and not awaiting else None
            heard_lang = ""
            try:
                t = time.time()
                if live_mic:  # живой перевод: язык угадывает Whisper — свою речь (ru/uk) разбираем как команды
                    text, heard_lang = self.stt.transcribe_info(normalize_phrase(phrase), language="auto")
                else:
                    text = self.stt.transcribe(normalize_phrase(phrase), language=foreign)
                took = time.time() - t
            except Exception as e:  # noqa: BLE001
                log.get().warning("stt: %s", e)
                text = ""
            cb = self.test_callback
            if cb is not None:
                self.test_callback = None
                cb(text or "(ничего не разобрал)")
                self._idle()
                continue
            if not text:
                if awaiting:
                    self._idle()
                continue
            if live_mic and heard_lang and heard_lang not in ("ru", "uk") \
                    and not split_wake(text, self.cfg.get("wake_words") or [])[0]:
                live_mic(text, heard_lang)
                continue
            # В журнал попадают только команды (с «Джарвис» или после горячей клавиши), а не разговоры в комнате.
            if awaiting or split_wake(text, self.cfg.get("wake_words") or [])[0]:
                log.get().info("heard (%.1fs audio, %.2fs): %r", len(phrase) / 16000, took, text)
            else:
                log.get().info("услышал фразу без «Джарвис» (%.1fs, распознано за %.2fs)", len(phrase) / 16000, took)
            self.last_raw = text
            self.heard_raw.emit(text)
            if foreign:
                self.next_lang = ""
                self.heard.emit(text)
                self.ask_llm(f"Собеседник сказал на другом языке: «{text}». Переведи на русский и скажи только перевод.")
                continue
            try:
                self._on_text(text, awaiting)
            except Exception as e:  # noqa: BLE001
                log.get().exception("handle: %s", e)
                self.reply("Что-то пошло не так. Подробности в журнале.", followup=False)

    def _on_text(self, text, awaiting):
        found, rest = split_wake(text, self.cfg.get("wake_words") or [])
        if not found and not awaiting:
            return
        if found and not awaiting and not self.cfg.get("wake_enabled"):
            return
        cmd = rest if found else text
        if found and not rest:
            self._listen_after_speech = True
            self.heard.emit("Джарвис")
            if self.cfg.get("tts_enabled") and self.ready_tts:
                self.tts.say(random.choice([f"Да, {self.addr}?", "Слушаю.", f"Слушаю, {self.addr}.", "Да?"]))
            else:
                self._listen_after_speech = False
                self.await_until = time.time() + 8
                beep("start")
                self._set_state("listening")
            return
        self.await_until = 0
        self.last_heard = cmd
        self.heard.emit(cmd)
        self.handle(cmd)

    def handle(self, cmd: str):
        now = time.time()
        if self.pending_power:
            action, deadline = self.pending_power
            self.pending_power = None
            if now < deadline:
                yn = yes_no(cmd)
                if yn is True:
                    self.reply({"shutdown": "Выключаю компьютер. До встречи.", "restart": "Перезагружаю.",
                                "sleep": "Спокойной ночи."}.get(action, "Выполняю."), followup=False)
                    threading.Timer(2.5, winapi.power, args=(action,)).start()
                    return
                if yn is False:
                    self.reply("Отменено.", followup=False)
                    return
        if self.pending_send:
            ps = self.pending_send
            self.pending_send = None
            if now < ps["until"]:
                yn = yes_no(cmd)
                if yn is True:
                    try:
                        ok, what = winterchat.send_message(ps["to"], ps["text"])
                    except Exception as e:  # noqa: BLE001
                        ok, what = False, f"ошибка: {e}"
                    self.reply(f"Отправил: {what}." if ok else f"Не отправилось: {what}.", followup=False)
                    return
                if yn is False:
                    self.reply("Не отправляю.", followup=False)
                    return
        if self.pending_timer and now < self.pending_timer:
            self.pending_timer = 0.0
            sec = parse_duration(cmd)
            if sec:
                self.add_timer(sec, "")
                self.reply(f"Таймер на {say_duration(sec)} запущен.", followup=False)
                return
        if self.pending_sort:
            folder, plan, until, _turn = self.pending_sort
            self.pending_sort = None
            if now < until and yes_no(cmd) is not None:
                self.reply(filetools.apply_sort(folder, plan) if yes_no(cmd) else "Ничего не трогаю.", followup=False)
                return
        c = scenarios.command(self.cfg.get("scenarios") or [], cmd) if self.feat("scenarios") else None
        if c and c[0] == "run":
            self.run_scenario(c[1])
            return
        if c:
            self.reply(self.scenario_command(cmd)[2], followup=False)
            return
        intent = router.match(cmd)
        if intent and INTENT_FEATURE.get(intent.name) and not self.feat(INTENT_FEATURE[intent.name]):
            self.reply("Эта возможность выключена: настройки, вкладка «Возможности».", followup=False)
            return
        first = re.split(r"(?<=[.!?…])\s+", cmd.strip())[0]
        if first != cmd.strip():
            # «Закрой Steam. Закрой.» / «Открой Baldur's Gate 3. А, че раз?» — команда в первой фразе
            fi = router.match(first)
            if fi and (intent is None or fi.name in ("open", "close", "volume", "media", "search", "timer")):
                intent = fi
        if intent:
            log.get().info("intent %s %s", intent.name, intent.args)
            self._set_state("thinking")
            self.do_intent(intent)
            return
        self.ask_llm(cmd)

    # --- нейросеть ------------------------------------------------------------------------------
    def llm_available(self) -> bool:
        if not self.cfg.get("llm_enabled"):
            return False
        if time.time() - self._llm_ok_at < 30:
            return True
        if self.llm.running() or (self.llm.installed() and self.llm.start(wait=25)):
            self._llm_ok_at = time.time()
            return True
        return False

    def ask_llm(self, cmd):
        self._set_state("thinking")
        if not self.llm_available():
            if not self.cfg.get("llm_enabled"):
                self.reply("Эту команду я не знаю, а разговоры с нейросетью выключены в настройках.")
            elif not self.llm.installed():
                self.reply(f"Эту команду я пока не знаю. Чтобы я мог отвечать на любые вопросы, {self.addr}, "
                           "установите мне мозг: настройки, вкладка «Мозг».")
            else:
                self.reply("Мой мозг не запускается. Проверьте Ollama в настройках.")
            return
        if not self.llm.has_model():
            self.reply(f"Модель {self.cfg.get('llm_model')} ещё не скачана. Откройте настройки, вкладка «Мозг».")
            return
        streamed = []

        def on_sentence(sent):
            # говорим по предложению, пока нейросеть дописывает остальное
            if not streamed:
                self._followup = True
            streamed.append(sent)
            self.replied.emit(" ".join(streamed))
            if self.cfg.get("tts_enabled") and self.ready_tts:
                self.tts.say(sent)

        try:
            gpu = (self.sensors.gpu.name if self.sensors and self.sensors.gpu.ok else "нет данных")
            answer = self.llm.chat(cmd, self.run_tool, gpu_name=gpu, on_sentence=on_sentence)
        except Exception as e:  # noqa: BLE001
            log.get().warning("llm: %s", e)
            self._llm_ok_at = 0
            if not streamed:
                self.reply("Не получилось связаться с моим мозгом. Попробуйте ещё раз.")
            return
        if streamed:
            self.last_reply = answer
            if not (self.cfg.get("tts_enabled") and self.ready_tts):
                self.await_until = time.time() + float(self.cfg.get("followup_seconds") or 0)
                self._idle()
            return
        if self.pending_power and not answer:
            answer = "Подтвердите, пожалуйста: да или нет?"
        self.reply(answer or "Готово.")

    def feat(self, name: str) -> bool:
        return bool(self.cfg.get("f_" + name, True))

    # --- сценарии: шаги ---
    def step_open(self, arg):
        ok, what = self.apps.open(arg)
        if not ok:
            raise RuntimeError(what)

    def step_close(self, arg):
        self.apps.close(arg)

    def step_url(self, arg):
        winapi.open_target(arg if re.match(r"^\w+://", arg) else "https://" + arg)

    def step_folder(self, arg):
        skills.open_folder(arg)

    def step_volume(self, arg):
        skills.set_volume(int(re.sub(r"\D", "", arg) or 50))

    def step_media(self, arg):
        a = (arg or "play").strip().lower()
        if a in ("mute", "unmute"):
            skills.set_mute(a == "mute")
        else:
            skills.media_key(a)

    def step_say(self, arg):
        self.say_only(arg)

    def step_wait(self, arg):
        time.sleep(max(0.0, min(600.0, float((arg or "1").replace(",", ".")))))

    def step_type(self, arg):
        winapi.wait_modifiers_released()
        winapi.type_text(arg)

    def step_command(self, arg):
        self.handle(arg)

    def scenario_command(self, text):
        """Сценарии точными командами (без нейросети): (инструмент, подпись, ответ) или None."""
        if not self.feat("scenarios"):
            return None
        scs = self.cfg.get("scenarios") or []
        c = scenarios.command(scs, text)
        if not c:
            return None
        kind, x = c
        if kind == "run":
            self.run_scenario(x, speak=False)
            return "run_scenario", x["name"], f"Запускаю сценарий «{x['name']}»."
        if kind == "delete":
            out, ok = scenarios.remove(scs, x)
            if ok:
                self.cfg.set("scenarios", out)
                return "delete_scenario", x, f"Удалил сценарий «{x}»."
            return "delete_scenario", x, f"Не нашёл сценарий «{x}»."
        if not scs:
            return "list_scenarios", "", "Сценариев пока нет. Скажи, например: «создай сценарий „отдых“: открой Steam и Discord»."
        return "list_scenarios", "", "Твои сценарии: " + "; ".join(scenarios.describe(s) for s in scs)

    def run_scenario(self, sc, speak=True):
        log.get().info("сценарий %s", sc["name"])
        if speak:
            self.reply(f"Запускаю «{sc['name']}».", followup=False)
        scenarios.run(sc, self, lambda done, errs: errs and log.get().info("сценарий %s: ошибок %d", sc["name"], len(errs)))

    # --- переозвучка и живой перевод ---
    def dub(self, text):
        if self.cfg.get("tts_enabled") and self.ready_tts:
            self.tts.say(text)

    def set_live(self, on: bool, source: str = ""):
        self.gui_action.emit("live", {"on": bool(on), "source": source})

    # --- команды с телефона (Winter Chat) ---
    def remote_command(self, text: str):
        """Команда из личного чата «Джарвис» → (ответ, PNG или None). Голосом дома ничего не говорим."""
        it = router.match(text)
        if it and it.name == "screenshot" or re.search(r"(скинь|пришли|кинь|покажи|скрин)\w*.*(экран|скрин)", text.lower()):
            png = self.grab_screen()
            return ("Скриншот экрана." if png else "Не получилось сделать скриншот."), (base64.b64decode(png) if png else None)
        if it and it.name == "clip":
            if not self.cfg.get("f_clips"):
                return "Клипы выключены — включи на ПК: настройки Джарвиса → «Возможности» → «Клипы из игр».", None
            self.gui_action.emit("clip", {"chat": ""})  # "" — в личную группу «Джарвис»
            return "Сохраняю последние секунды — клип придёт сюда.", None
        if self.pending_power:
            action, deadline = self.pending_power
            yn = yes_no(text)
            if yn is not None and time.time() < deadline:
                self.pending_power = None
                if yn:
                    threading.Timer(3, winapi.power, args=(action,)).start()
                    return {"shutdown": "Выключаю компьютер.", "restart": "Перезагружаю.", "sleep": "Отправляю в сон."}.get(
                        action, "Выполняю."), None
                return "Отменено.", None
        sc = self.scenario_command(text)
        if sc:
            return sc[2], None
        if not self.llm_available() or not self.remote_llm.has_model():
            return "Мой мозг сейчас не работает — с телефона понимаю только сценарии и «скинь скриншот».", None
        gpu = self.sensors.gpu.name if self.sensors and self.sensors.gpu.ok else "нет данных"
        ans = self.remote_llm.chat("[Команда пришла с телефона через Winter Chat, пользователь не у компьютера] " + text,
                                   self.run_tool, gpu_name=gpu, mode="chat")
        if self.pending_power:
            ans = (ans + "\n" if ans else "") + "Подтверди: напиши «да» или «нет»."
        return ans or "Готово.", None

    def _build_done(self, ok, text, folder):
        self.reply(text, followup=False)
        self.gui_action.emit("notify", text)
        if ok and folder:
            winapi.open_target(folder)

    def _tool_send(self, args):
        return winterchat.tool_send(self, bool(self.cfg.get("winterchat_confirm", True)), args)

    def translate(self, text: str, lang: str) -> str:
        return self.llm.complete(TRANSLATE_PROMPT.format(lang=LANGS.get(lang, lang)), text).strip().strip("«»\"")

    def say_foreign(self, text: str, lang: str):
        """Показать перевод и произнести его голосом этого языка (русский голос польский читает плохо)."""
        self.last_reply = text
        self.replied.emit(text)
        if self.cfg.get("tts_enabled") and self.ready_tts and lang in FOREIGN:
            self._followup = False
            self.tts.say(text, lang)
        else:
            self._idle()

    def briefing_prompt(self) -> str:
        return ("Пользователь сказал «доброе утро». Сделай короткий утренний брифинг: поздоровайся, "
                "погода на сегодня одной фразой, потом 2–3 самые громкие новости своими словами по-русски. "
                "Без источников и ссылок. Данные:\n" + self.briefing_data())

    def briefing_data(self) -> str:
        """Погода в городе пользователя + громкие новости — сырьё для брифинга."""
        city = (self.cfg.get("home_city") or "").strip()
        parts = []
        if city:
            try:
                parts.append("Погода: " + web.weather(city, 1))
            except Exception as e:  # noqa: BLE001
                parts.append(f"Погода недоступна ({e.__class__.__name__})")
        else:
            parts.append("Город не указан в настройках — погоду не знаю")
        nd = news.digest()
        parts.append("Новости за сутки (заголовки, выбери 2–3 самых громких и перескажи по-русски):\n" + nd if nd
                     else "Новости сейчас недоступны")
        return "\n".join(parts)

    def grab_screen(self, region=None, hide_live=False) -> str:
        """Снимок экрана для зрения (PNG в base64). Снимает главный поток — ждём его тут."""
        done, box = threading.Event(), {}
        self.gui_action.emit("grab", {"event": done, "box": box, "region": region, "hide_live": hide_live})
        done.wait(6)
        png = box.get("png")
        return base64.b64encode(png).decode() if png else ""

    def run_tool(self, name, args):
        """Инструменты для нейросети — те же действия, что у быстрых команд."""
        if name == "open_app":
            ok, what = self.apps.open(str(args.get("name", "")))
            return f"открыто: {what}" if ok else what
        if name == "close_app":
            ok, what = self.apps.close(str(args.get("name", "")))
            return f"закрыто: {what}" if ok else what
        if name == "web_search":
            skills.web_search(str(args.get("query", "")), str(args.get("site") or "google"))
            return "поиск открыт в браузере"
        if name == "set_volume":
            return f"громкость {skills.set_volume(int(args.get('percent', 50)))}%"
        if name == "media":
            a = str(args.get("action", "play"))
            if a in ("mute", "unmute"):
                skills.set_mute(a == "mute")
            else:
                skills.media_key(a)
            return "готово"
        if name == "set_timer":
            sec = int(args.get("seconds") or 0)
            if sec <= 0:
                return "не понял время"
            self.add_timer(sec, str(args.get("label") or ""))
            return f"таймер на {say_duration(sec)} запущен"
        if name == "take_screenshot":
            self.gui_action.emit("screenshot", {"silent": True})
            return "скриншот сохранён в Изображения/Jarvis"
        if name == "system_status":
            return self.sensors.describe() if self.sensors else "нет данных"
        if name == "open_folder":
            ok, what = skills.open_folder(str(args.get("name", "")))
            return f"открыта папка {what}" if ok else what
        if name == "open_url":
            url = str(args.get("url", "")).strip()
            if not re.match(r"^https?://", url):
                url = "https://" + url
            winapi.open_target(url)
            return "ссылка открыта"
        if name == "internet_search":
            return web.search_text(str(args.get("query", "")))
        if name == "read_webpage":
            try:
                return web.read_page(str(args.get("url", "")))
            except Exception as e:  # noqa: BLE001
                return f"не открылась: {e}"
        if name == "weather":
            city = str(args.get("city") or "").strip() or (self.cfg.get("home_city") or "").strip()
            if not city:
                return "город неизвестен: спроси у пользователя город или попроси указать его в настройках"
            return web.weather(city, int(args.get("days") or 1))
        if name == "window":
            return "готово" if winapi.window(str(args.get("action", ""))) else "не получилось"
        if name == "type_text":
            text = str(args.get("text", ""))
            threading.Timer(0.6, winapi.type_text, args=(text,)).start()
            return "напечатаю в активное окно"
        if name == "shutdown_timer":
            mins = int(args.get("minutes") or 0)
            if mins <= 0:
                winapi.cancel_shutdown()
                return "запланированное выключение отменено"
            winapi.shutdown_in(mins * 60)
            return f"компьютер выключится через {say_duration(mins * 60)}"
        if name == "remember":
            return self.memory.add(str(args.get("fact", "")))
        if name == "forget":
            return self.memory.forget(str(args.get("what", "")))
        if name == "read_winter_chat":
            return self.chat.read_aloud() if self.chat else "Winter Chat недоступен"
        if name == "send_winter_chat":
            return self._tool_send(args)
        if name == "morning_briefing":
            return self.briefing_data()
        if name == "news":
            tp = str(args.get("topic") or "world")
            return news.digest((tp,), 8) or "новости сейчас недоступны"
        if name == "look_at_screen":
            png = self.grab_screen()
            if not png:
                return "не получилось сделать снимок экрана"
            return self.llm.see(png, str(args.get("question") or "Что на экране?"))
        if name == "say_translation":
            lang = str(args.get("language") or "")
            text = str(args.get("text") or "").strip()
            if lang not in FOREIGN or not text:
                return "не знаю такого языка"
            first = not is_downloaded(FOREIGN[lang][0])
            self.replied.emit(text)
            if self.cfg.get("tts_enabled") and self.ready_tts:
                self.tts.say(text, lang)
            return ("перевод произносится" + (" (голос этого языка скачивается первый раз — это займёт минуту)" if first else "")
                    + ". Не повторяй перевод вслух — ответь пользователю очень коротко")
        if name == "listen_foreign":
            self.next_lang = str(args.get("language") or "auto")
            self.foreign_until = time.time() + 40
            return "слушаю собеседника: скажи пользователю одно слово — «Слушаю»"
        if name == "dev_projects":
            places = [p["name"] for p in devtools.parse_places(self.cfg.get("roblox_places") or "")]
            places += [re.sub(r"\.rbxlx?$", "", p.replace("\\", "/").rsplit("/", 1)[-1]) for p in devtools.local_places()[:8]]
            return f"Unity: {devtools.unity_list_text()}. Roblox: {', '.join(places) or 'мест не найдено'}"
        if name == "open_unity_project":
            return devtools.open_unity_project(str(args.get("name", "")))
        if name == "unity_build":
            return devtools.UnityBuild.start(str(args.get("name", "")), self._build_done)
        if name == "open_roblox_place":
            return devtools.open_roblox_place(str(args.get("name") or ""), self.cfg.get("roblox_places") or "")
        if name == "dev_errors":
            return devtools.roblox_errors() if args.get("engine") == "roblox" else devtools.unity_errors()
        if name == "create_scenario":
            sc = scenarios.clean(args)
            if not sc:
                return "не получилось: нужно название и хотя бы один шаг (" + ", ".join(scenarios.STEP_TYPES) + ")"
            self.cfg.set("scenarios", scenarios.upsert(self.cfg.get("scenarios") or [], sc))
            return "сценарий сохранён: " + scenarios.describe(sc)
        if name == "delete_scenario":
            out, ok = scenarios.remove(self.cfg.get("scenarios") or [], str(args.get("name", "")))
            if ok:
                self.cfg.set("scenarios", out)
            return "сценарий удалён" if ok else "такого сценария нет"
        if name == "list_scenarios":
            scs = self.cfg.get("scenarios") or []
            return "; ".join(scenarios.describe(x) for x in scs) if scs else "сценариев пока нет"
        if name == "run_scenario":
            sc = scenarios.find(self.cfg.get("scenarios") or [], str(args.get("name", "")))
            if not sc:
                return "такого сценария нет"
            self.run_scenario(sc, speak=False)
            return f"сценарий «{sc['name']}» запущен"
        if name == "steam_playtime":
            return steamtools.playtime_text(str(args.get("game") or ""))
        if name == "steam_wishlist_sales":
            return steamtools.wishlist_sales()
        if name == "steam_downloads":
            return steamtools.open_downloads()
        if name == "find_files":
            found = filetools.find_files(str(args.get("query", "")))
            return "\n".join(found) if found else "ничего похожего не нашёл в Рабочем столе, Документах, Загрузках, Изображениях и Видео"
        if name == "open_file":
            path = str(args.get("path", ""))
            if not os.path.exists(path):
                return "такого файла нет"
            if args.get("folder"):
                winapi.open_target(os.path.dirname(path))
            else:
                winapi.open_target(path)
            return "открыто"
        if name == "sort_downloads":
            folder = Path.home() / "Downloads"
            plan = filetools.plan_sort(folder)
            if not plan:
                return "в Загрузках нечего разбирать"
            self.pending_sort = (folder, plan, time.time() + 120, int(args.get("_turn") or 0))
            return ("НИЧЕГО ЕЩЁ НЕ ПЕРЕЛОЖЕНО. Скажи пользователю план и спроси «разложить?»: " + filetools.describe_plan(plan)
                    + ". После «да» вызови sort_downloads_confirm.")
        if name == "sort_downloads_confirm":
            if (not self.pending_sort or time.time() > self.pending_sort[2]
                    or int(args.get("_turn") or 0) <= self.pending_sort[3]):
                return "ещё рано: сначала спроси пользователя «разложить?» и дождись его «да» в следующем сообщении"
            folder, plan, _, _ = self.pending_sort
            self.pending_sort = None
            return filetools.apply_sort(folder, plan)
        if name == "undo_sort":
            return filetools.undo_sort()
        if name == "disk_usage":
            return filetools.disk_usage(str(args.get("path") or ""))
        if name == "translate_screen":
            png = self.grab_screen()
            if not png:
                return "не получилось сделать снимок экрана"
            return self.llm.see(png, "Переведи на русский весь текст на экране, который не на русском. Только перевод.")
        if name == "live_translate":
            on = bool(args.get("on", True))
            self.set_live(on, str(args.get("source") or ""))
            return "живой перевод включён" if on else "живой перевод выключен"
        if name == "power":
            a = str(args.get("action", ""))
            if a == "lock":
                winapi.power("lock")
                return "компьютер заблокирован"
            if a in ("shutdown", "restart", "sleep"):
                self.pending_power = (a, time.time() + 20)
                return "нужно подтверждение: спроси пользователя «точно?», он ответит да или нет"
        return "неизвестный инструмент"

    # --- быстрые команды ------------------------------------------------------------------------
    def do_intent(self, it):
        a = self.addr
        n, args = it.name, it.args
        if n == "stop":
            self.tts.stop_speaking()
            self._idle()
        elif n == "thanks":
            self.reply(random.choice([f"Всегда пожалуйста, {a}.", f"Обращайтесь, {a}.", "Рад помочь."]), followup=False)
        elif n == "hello":
            h = datetime.now().hour
            g = "Доброе утро" if 5 <= h < 12 else "Добрый день" if 12 <= h < 18 else "Добрый вечер" if 18 <= h < 23 else "Доброй ночи"
            self.reply(f"{g}, {a}. Чем могу помочь?")
        elif n == "translate":
            if not self.llm_available() or not self.llm.has_model():
                self.reply("Для перевода нужен мозг: настройки, вкладка «Мозг».", followup=False)
                return
            self._set_state("thinking", "Перевожу…")
            if not is_downloaded(FOREIGN[args["lang"]][0]):
                self.say_only("Секунду, скачиваю голос этого языка.")
            try:
                self.say_foreign(self.translate(args["text"], args["lang"]), args["lang"])
            except Exception as e:  # noqa: BLE001
                log.get().warning("translate: %s", e)
                self.reply("Не получилось перевести.", followup=False)
        elif n == "live":
            if args.get("dub"):
                self.cfg.set("live_dub", True)
            self.set_live(args.get("on", True), args.get("source") or "")
            self.reply("Включаю перевод." if args.get("on", True) else "Перевод выключен.", followup=False)
        elif n == "translate_screen":
            if not self.llm_available():
                self.reply("Для перевода с экрана нужен мозг.", followup=False)
                return
            self._set_state("thinking", "Смотрю на экран…")
            png = self.grab_screen()
            out = self.llm.see(png, "Переведи на русский весь текст на экране, который не на русском. Только перевод, "
                                    "коротко.") if png else "Не получилось сделать снимок экрана."
            self.reply(out, followup=False)
        elif n == "listen_foreign":
            self.next_lang = args.get("lang") or "auto"
            self.foreign_until = time.time() + 40
            self.reply("Слушаю.", followup=False)
        elif n == "briefing":
            self._set_state("thinking", "Собираю брифинг…")
            if self.cfg.get("llm_enabled") and self.cfg.get("llm_internet", True):
                self.ask_llm(self.briefing_prompt())
            else:
                city = (self.cfg.get("home_city") or "").strip()
                w = ""
                if city:
                    try:
                        w = " " + web.weather(city, 1)
                    except Exception:  # noqa: BLE001
                        w = ""
                self.reply(f"Доброе утро, {a}.{w} Новости расскажу, когда включите мне мозг и интернет в настройках.")
        elif n == "howru":
            self.reply(f"Все системы в норме, {a}. Спасибо, что спросили.")
        elif n == "who":
            self.reply("Я Джарвис, ваш помощник. Открываю программы, игры и сайты, управляю громкостью и музыкой, "
                       "ставлю таймеры, делаю скриншоты, ищу в интернете, слежу за системой, читаю и пишу в Winter Chat, "
                       "перевожу, смотрю на экран, помогаю с Unity и Roblox и рассказываю новости по утрам. "
                       "А с мозгом могу просто поговорить.")
        elif n == "time":
            d = datetime.now()
            self.reply(f"Сейчас {d.hour} {plural(d.hour, 'час', 'часа', 'часов')} {d.minute} "
                       f"{plural(d.minute, 'минута', 'минуты', 'минут')}.", followup=False)
        elif n == "date":
            d = datetime.now()
            self.reply(f"Сегодня {WEEKDAYS[d.weekday()]}, {d.day} {MONTHS[d.month - 1]}.", followup=False)
        elif n == "screenshot":
            self.gui_action.emit("screenshot", {})
        elif n == "clip":
            if not self.cfg.get("f_clips"):
                self.reply("Клипы выключены. Включи их в настройках: «Возможности» → «Клипы из игр».", followup=False)
            else:
                self.gui_action.emit("clip", {})
        elif n == "lock":
            self.reply("Блокирую.", followup=False)
            threading.Timer(1.0, winapi.power, args=("lock",)).start()
        elif n == "power":
            act = args["action"]
            self.pending_power = (act, time.time() + 15)
            q = {"shutdown": "Выключить компьютер?", "restart": "Перезагрузить компьютер?", "sleep": "Перевести компьютер в сон?"}[act]
            self.reply(f"{q} Скажите «да» или «нет».")
        elif n == "hud":
            self.gui_action.emit("hud", args)
            act = args.get("action")
            self.reply({"edit": "Режим настройки. Перетаскивайте виджеты мышкой, колёсико меняет размер.",
                        "show": "Интерфейс включён.", "hide": "Скрываю интерфейс."}.get(act, "Готово."), followup=False)
        elif n == "listen_off":
            self.reply(f"Хорошо, {self.addr}, не слушаю. Чтобы включить — {self.cfg.get('hotkey_mute')} или кнопка в настройках.",
                       followup=False)
            self.gui_action.emit("listening", (False, 4.0))
        elif n == "listen_on":
            self.set_listening(True, speak=False)
            self.reply("Слушаю.", followup=False)
        elif n == "chat_open":
            self.gui_action.emit("chat", None)
            self.reply("Открываю чат.", followup=False)
        elif n == "remember":
            m = re.search(r"(?i)(?:запомни(?:те)?|запам.?ятай(?:те)?|запиши себе|запиши в память|занеси в память)[,:]?\s*"
                          r"(?:что |що |то что |про то что )?(.+)$", self.last_heard)
            res = self.memory.add(m.group(1) if m else args["text"])
            self.reply("Я это уже знаю." if res == "уже помню" else "Запомнил.", followup=False)
        elif n == "forget":
            res = self.memory.forget(args.get("text") or "")
            self.reply("Такого не помню." if res.startswith("такого") else ("Забыл всё." if res.startswith("забыл всё") else "Забыл."),
                       followup=False)
        elif n == "memory":
            self.reply(self.memory.describe())
        elif n == "weather":
            city = args.get("city") or (self.cfg.get("home_city") or "").strip()
            if not city:
                self.reply(f"В каком городе, {a}? Можно указать свой город в настройках, вкладка «Мозг».")
                return
            try:
                self.reply(web.weather(city, args.get("days", 1)), followup=False)
            except Exception as e:  # noqa: BLE001
                log.get().warning("weather: %s", e)
                self.reply("Не получилось узнать погоду — нет связи с сервером погоды.", followup=False)
        elif n == "shutdown_timer":
            sec = args["seconds"]
            winapi.shutdown_in(sec)
            t = datetime.fromtimestamp(time.time() + sec).strftime("%H:%M")
            self.reply(f"Выключу компьютер через {say_duration(sec)}, в {t}. Передумаете — скажите «отмени выключение».",
                       followup=False)
        elif n == "shutdown_cancel":
            winapi.cancel_shutdown()
            self.pending_power = None
            self.reply("Выключение отменено.", followup=False)
        elif n == "window":
            ok = winapi.window(args["action"])
            self.reply({"show_desktop": "Сворачиваю всё.", "minimize": "Свернул.", "maximize": "Развернул.",
                        "close": "Закрываю окно."}.get(args["action"], "Готово.") if ok else "Не получилось.", followup=False)
        elif n == "type":
            m = re.search(r"(?i)(?:напечатай|набери|надрукуй|напиши текстом|введи текст|впиши)[,:]?\s+(.+)$", self.last_heard)
            text = m.group(1).strip() if m else args["text"]
            threading.Timer(0.4, winapi.type_text, args=(text,)).start()
            self._idle()
        elif n == "settings":
            self.gui_action.emit("settings", None)
            self.reply("Открываю настройки.", followup=False)
        elif n == "chat":
            self.reply(self.chat.read_aloud() if self.chat else "Winter Chat недоступен.")
        elif n == "status":
            self.reply(self.sensors.describe() if self.sensors else "Нет данных.")
        elif n == "media":
            self._media(args["action"])
        elif n == "volume":
            self._volume(args)
        elif n == "timer":
            self.add_timer(args["seconds"], args.get("label", ""))
            if args.get("label"):
                self.reply(f"Хорошо, напомню через {say_duration(args['seconds'])}.", followup=False)
            else:
                self.reply(f"Таймер на {say_duration(args['seconds'])} запущен.", followup=False)
        elif n == "timer_ask":
            self.pending_timer = time.time() + 15
            self.reply("На сколько поставить таймер?")
        elif n == "timer_cancel":
            with self._tlock:
                k = len(self.timers)
                self.timers = []
            self.timers_changed.emit()
            self.reply("Таймеры отменены." if k else "Активных таймеров нет.", followup=False)
        elif n == "timer_left":
            with self._tlock:
                ts = sorted(self.timers, key=lambda x: x["end"])
            if not ts:
                self.reply("Активных таймеров нет.", followup=False)
            else:
                parts = [f"{say_duration(max(1, t['end'] - time.time()))}" + (f" до «{t['label']}»" if t["label"] else "")
                         for t in ts[:3]]
                self.reply("Осталось " + ", ".join(parts) + ".", followup=False)
        elif n == "search":
            skills.web_search(args["query"], args.get("site", "google"))
            where = "на YouTube" if args.get("site") == "youtube" else "в интернете"
            self.reply(f"Ищу {where}: {args['query']}.", followup=False)
        elif n == "open" and re.match(r"^(папк|теку|каталог|диск )", args["name"]):
            ok, what = skills.open_folder(args["name"])
            self.reply(f"Открываю {what}." if ok else what, followup=False)
        elif n == "open":
            ok, what = self.apps.open(args["name"])
            self.reply(f"Открываю {what}." if ok else what, followup=not ok)
        elif n == "close":
            ok, what = self.apps.close(args["name"])
            self.reply(f"Закрываю {what}." if ok else what, followup=False)
        else:
            self.ask_llm(self.last_heard)

    def _media(self, act):
        info = self.media.info if self.media else {}
        if act == "now":
            self.reply(self.media.describe() if self.media else "Не вижу плеер.", followup=False)
            return
        if act == "pause" and info and info.get("paused"):
            self.reply("Уже на паузе.", followup=False)
            return
        if act == "play" and info and info.get("playing"):
            self.reply("Уже играет.", followup=False)
            return
        skills.media_key(act)
        self.reply({"pause": "Пауза.", "play": "Продолжаю.", "next": "Следующий трек.", "prev": "Предыдущий трек."}.get(act, "Готово."),
                   followup=False)

    def _volume(self, args):
        act = args["action"]
        if act == "set":
            v = skills.set_volume(args["level"])
            self.reply(f"Громкость {v} {plural(v, 'процент', 'процента', 'процентов')}.", followup=False)
        elif act in ("up", "down"):
            v = skills.change_volume(args.get("step", 10) * (1 if act == "up" else -1))
            self.reply(f"Громкость {v}." if v is not None else ("Громче." if act == "up" else "Тише."), followup=False)
        elif act == "mute":
            self.reply("Выключаю звук.", followup=False)
            threading.Timer(1.6, skills.set_mute, args=(True,)).start()
        elif act == "unmute":
            skills.set_mute(False)
            self.reply("Звук включён.", followup=False)

    # --- таймеры --------------------------------------------------------------------------------
    def add_timer(self, sec, label=""):
        with self._tlock:
            self.timers.append({"end": time.time() + sec, "total": sec, "label": label})
        self.timers_changed.emit()

    def _check_timers(self):
        now = time.time()
        if self.state == "listening" and now > self.await_until + 0.5 and not self.tts.speaking:
            self._idle()
        elif self.ready_stt and (self.mic.silent != (self.state == "error")) and self.state in ("idle", "error"):
            self._idle()  # никто ничего не сказал — перестаём показывать «Слушаю…»
        with self._tlock:
            done = [t for t in self.timers if t["end"] <= now]
            self.timers = [t for t in self.timers if t["end"] > now]
        for t in done:
            beep("done")
            if t["label"]:
                msg = f"{self.addr.capitalize()}, напоминаю: {t['label']}."
            else:
                msg = f"{self.addr.capitalize()}, время вышло. Таймер на {say_duration(t['total'])}."
            self.gui_action.emit("notify", msg)
            self.reply(msg, followup=False)
        if done:
            self.timers_changed.emit()
