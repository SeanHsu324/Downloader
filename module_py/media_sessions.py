'''其他程式的播放狀態（不含介面）：Spotify、瀏覽器裡的 YouTube、Apple Music…

透過 Windows 的「系統媒體傳輸控制」(SMTC) 讀取目前的播放來源，並可控制播放 / 暫停 / 上一首 / 下一首。
在背景執行緒用 asyncio 每秒更新一次；介面只讀 snapshot。沒有安裝 winrt 套件時自動停用。
'''

import asyncio
import threading
import time

try:
    from .log import logger
except ImportError:
    logger = None

POLL_S = 1.0

# AppUserModelID / 執行檔名稱 → 顯示名稱（其他的取執行檔名）
APP_NAMES = {
    "spotify": "Spotify",
    "chrome": "Chrome",
    "msedge": "Edge",
    "firefox": "Firefox",
    "brave": "Brave",
    "opera": "Opera",
    "zunemusic": "媒體播放器",
    "applemusic": "Apple Music",
    "itunes": "iTunes",
    "vlc": "VLC",
    "potplayer": "PotPlayer",
    "foobar2000": "foobar2000",
    "musicbee": "MusicBee",
    "netease": "網易雲音樂",
    "kkbox": "KKBOX",
}


def media_set_logger(log_instance):
    global logger
    logger = log_instance


def log(message):
    message_text = f"[media] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


def app_name(app_id):
    lower = (app_id or "").lower()
    for key, name in APP_NAMES.items():
        if key in lower:
            return name
    name = (app_id or "").split("!")[-1].split("\\")[-1]
    return name[:-4] if name.lower().endswith(".exe") else (name or "其他程式")


class MediaSessions:
    """snapshot：{"app", "title", "artist", "playing", "can_next", "can_previous"} 或 None。"""

    def __init__(self):
        self.snapshot = None
        self.available = True
        self._loop = None
        self._session = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="MediaSessions", daemon=True)
        self._thread.start()

    def _run(self):
        try:
            from winrt.windows.media.control import \
                GlobalSystemMediaTransportControlsSessionManager as Manager  # noqa
        except Exception as error:
            log(f"無法讀取系統播放狀態（缺少 winrt）：{error}")
            self.available = False
            return
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._poll(Manager))
        except Exception as error:
            log(f"系統播放狀態讀取停止：{error}")
            self.available = False

    async def _poll(self, manager_class):
        manager = await manager_class.request_async()
        while not self._stop.is_set():
            try:
                session = manager.get_current_session()
                self._session = session
                self.snapshot = await self._read(session) if session is not None else None
            except Exception:
                self.snapshot = None
            await asyncio.sleep(POLL_S)

    @staticmethod
    async def _read(session):
        props = await session.try_get_media_properties_async()
        info = session.get_playback_info()
        controls = info.controls
        title = (props.title or "").strip()
        if not title:
            return None
        return {
            "app": app_name(session.source_app_user_model_id),
            "title": title,
            "artist": (props.artist or "").strip(),
            "playing": int(info.playback_status) == 4,          # 4 = Playing
            "can_next": bool(controls.is_next_enabled),
            "can_previous": bool(controls.is_previous_enabled),
            "updated": time.monotonic(),
        }

    # --- 控制（任何執行緒都可呼叫）---

    def _command(self, name):
        session, loop = self._session, self._loop
        if session is None or loop is None:
            return

        async def run():
            try:
                await getattr(session, name)()
            except Exception as error:
                log(f"控制播放失敗（{name}）：{error}")
        asyncio.run_coroutine_threadsafe(run(), loop)

    def toggle(self):
        self._command("try_toggle_play_pause_async")

    def next(self):
        self._command("try_skip_next_async")

    def previous(self):
        self._command("try_skip_previous_async")

    def stop(self):
        self._stop.set()
