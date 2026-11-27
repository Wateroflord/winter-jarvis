"""Что сейчас играет (Spotify, браузер, Winter Music, любой плеер Windows) — через системные медиа-сессии."""
import asyncio
import threading
import time

from . import log


class NowPlaying(threading.Thread):
    def __init__(self):
        super().__init__(name="media", daemon=True)
        self.info = {}
        self.ok = True
        self.running = True

    async def _read(self, MediaManager):
        mgr = await MediaManager.request_async()
        s = mgr.get_current_session()
        if s is None:
            return {}
        props = await s.try_get_media_properties_async()
        pb = s.get_playback_info()
        tl = s.get_timeline_properties()
        status = int(pb.playback_status) if pb is not None else 0

        def secs(v):
            try:
                return v.total_seconds()
            except AttributeError:
                return (v.duration if hasattr(v, "duration") else int(v)) / 10_000_000

        pos = end = 0.0
        try:
            pos, end = secs(tl.position), secs(tl.end_time)
            # позиция обновляется только при событиях — досчитываем сами
            if status == 4:
                upd = tl.last_updated_time
                age = time.time() - upd.timestamp()
                if 0 < age < 3600:
                    pos = min(end, pos + age)
        except Exception:  # noqa: BLE001
            pass
        app = s.source_app_user_model_id or ""
        app = app.split("!")[0].split("\\")[-1].replace(".exe", "")
        if "spotify" in app.lower():
            app = "Spotify"
        elif "chrome" in app.lower():
            app = "Chrome"
        elif "opera" in app.lower():
            app = "Opera"
        elif "firefox" in app.lower():
            app = "Firefox"
        elif "msedge" in app.lower():
            app = "Edge"
        return {"title": props.title or "", "artist": props.artist or "", "app": app,
                "playing": status == 4, "paused": status == 5, "pos": pos, "end": end}

    def run(self):
        try:
            from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MediaManager
        except Exception as e:  # noqa: BLE001
            self.ok = False
            log.get().info("медиа-сессии недоступны: %s", e)
            return
        loop = asyncio.new_event_loop()
        fails = 0
        while self.running:
            try:
                self.info = loop.run_until_complete(asyncio.wait_for(self._read(MediaManager), 5))
                fails = 0
            except Exception as e:  # noqa: BLE001
                fails += 1
                if fails in (1, 30):
                    log.get().warning("now playing: %s", e)
                self.info = {}
            time.sleep(1.5)

    def describe(self) -> str:
        i = self.info
        if not i or not i.get("title"):
            return "Сейчас ничего не играет."
        who = f"{i['artist']} — " if i.get("artist") else ""
        state = "" if i.get("playing") else " (на паузе)"
        return f"Сейчас играет {who}{i['title']}{state}."
