'''其他程式的播放狀態（不含介面）：Spotify、瀏覽器裡的 YouTube、Apple Music…

透過 Windows 的「系統媒體傳輸控制」(SMTC) 讀取目前的播放來源，並可控制播放 / 暫停 / 上一首 / 下一首。
在背景執行緒用 asyncio 每秒更新一次；介面只讀 snapshot。沒有安裝 winrt 套件時自動停用。
'''

import asyncio
import ctypes
import os
import threading
import time

try:
    from .log import logger
except ImportError:
    logger = None

POLL_S = 1.0
THUMBNAIL_MAX_BYTES = 8 * 1024 * 1024
THUMBNAIL_RETRIES = 5        # 剛換歌時縮圖可能還沒準備好：再試幾次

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
    "308046b0af4a39cb": "Firefox",          # Firefox 回報的是這串代碼，不是名稱
}
# 來源代碼和執行檔名對不上的：代碼裡的關鍵字 → 執行檔名（不含 .exe）
APP_PROCESSES = {"308046b0af4a39cb": "firefox", "zunemusic": "microsoft.media.player"}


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


def _window_process(user32, kernel32, hwnd):
    """視窗所屬程式的執行檔名（小寫、不含 .exe）；讀不到時回傳空字串。"""
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buffer, size = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return os.path.splitext(os.path.basename(buffer.value))[0].lower()
    finally:
        kernel32.CloseHandle(handle)


def open_window_processes():
    """畫面上開著（看得到、沒有最小化）的視窗各屬於哪些程式：執行檔名的集合。"""
    try:
        user32, kernel32, dwmapi = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.dwmapi
    except Exception:
        return set()
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p,
                                                    ctypes.POINTER(ctypes.c_ulong)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    for function in (user32.IsWindowVisible, user32.IsIconic, user32.GetWindowTextLengthW):
        function.argtypes = [ctypes.c_void_p]
    user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    dwmapi.DwmGetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]
    names = set()

    def visit(hwnd, _param):
        try:
            if (not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd)
                    or not user32.GetWindowTextLengthW(hwnd)
                    or user32.GetWindowLongW(hwnd, -20) & 0x80):       # WS_EX_TOOLWINDOW：浮動小工具不算
                return True
            cloaked = ctypes.c_int(0)                                   # 在別的虛擬桌面、或被系統藏起來
            dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            if not cloaked.value:
                name = _window_process(user32, kernel32, hwnd)
                if name:
                    names.add(name)
        except Exception:
            pass
        return True

    callback = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(visit)
    try:
        user32.EnumWindows(callback, 0)
    except Exception:
        return set()
    return names


def window_open(app_id, processes):
    """這個播放來源的視窗是不是開在畫面上（processes：open_window_processes() 的結果）。"""
    lower = (app_id or "").lower()
    if not lower:
        return False
    wanted = {process for key, process in APP_PROCESSES.items() if key in lower}
    stem = os.path.splitext(lower.split("!")[-1].split("\\")[-1])[0]
    for process in processes:
        if process in wanted or process == stem or (len(process) >= 4 and process in lower):
            return True
    return False


class MediaSessions:
    """snapshot：{"app", "title", "artist", "playing", "can_next", "can_previous", "thumbnail", "key"} 或 None。

    thumbnail 是圖片檔的內容（bytes，沒有時是 None）；key 在換歌時才會變，介面用它判斷要不要重新載入縮圖。
    window_open：那個程式的視窗開在畫面上（沒有最小化）——使用者本來就看得到，靈動島不必再顯示。
    """

    def __init__(self):
        self.snapshot = None
        self.available = True
        self._loop = None
        self._session = None
        self._thumbnail = (None, None, 0)       # (key, 圖片內容, 已嘗試次數)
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

    async def _read_thumbnail(self, key, props):
        """同一首歌只讀一次；讀不到時再試幾次（瀏覽器常常晚一點才提供縮圖）。"""
        cached_key, data, tries = self._thumbnail
        if cached_key == key and (data is not None or tries >= THUMBNAIL_RETRIES):
            return data
        tries = tries + 1 if cached_key == key else 1
        data = None
        try:
            reference = props.thumbnail
            if reference is not None:
                from winrt.windows.storage.streams import Buffer, InputStreamOptions
                stream = await reference.open_read_async()
                try:
                    size = int(stream.size)
                    if 0 < size <= THUMBNAIL_MAX_BYTES:
                        buffer = Buffer(size)
                        await stream.read_async(buffer, size, InputStreamOptions.READ_AHEAD)
                        data = bytes(buffer)[:int(buffer.length)] or None
                finally:
                    stream.close()
        except Exception:
            data = None
        self._thumbnail = (key, data, tries)
        return data

    async def _read(self, session):
        props = await session.try_get_media_properties_async()
        info = session.get_playback_info()
        controls = info.controls
        title = (props.title or "").strip()
        if not title:
            return None
        artist = (props.artist or "").strip()
        key = (session.source_app_user_model_id, title, artist)
        return {
            "app": app_name(session.source_app_user_model_id),
            "title": title,
            "artist": artist,
            "key": key,
            "window_open": window_open(session.source_app_user_model_id, open_window_processes()),
            "thumbnail": await self._read_thumbnail(key, props),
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
