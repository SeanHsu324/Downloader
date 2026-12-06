'''DC 音樂機器人：在背景執行緒跑使用者自己的 Discord 機器人（discord.py），設定在「DC 音樂機器人」頁。

放在 ui/ 而不是 module_py/：module_py 打包前會用 Cython 編成 .pyd，而 discord.py 需要讀取指令函式的
參數與型別註記來建立斜線指令，編譯後可能讀不到。

discord.py 等套件不打包進程式：是需要的人在「DC 音樂機器人」頁另外下載的擴充（modules/dcbot_core），
只在啟動機器人時才匯入（不拖慢程式啟動）。

指令與功能在 ui/dcbot_cogs.py。Token 用 Windows DPAPI 加密後才存進 settings.json。
'''

import asyncio
import base64
import collections
import ctypes
import logging
import os
import threading
import time
from ctypes import wintypes

from modules.log import logger  # type: ignore

STOPPED, STARTING, ONLINE, STOPPING, ERROR = "stopped", "starting", "online", "stopping", "error"
STATE_TEXT = {STOPPED: "未啟動", STARTING: "連線中…", ONLINE: "已上線", STOPPING: "正在停止…", ERROR: "發生錯誤"}

DEVELOPER_PORTAL = "https://discord.com/developers/applications"
EXTENSION_MB = 10             # 擴充大約多大（顯示用）
CORE_WAIT_S = 120             # 啟動時擴充還在更新：最多等這麼久就用目前的版本
# 邀請連結的權限：檢視頻道、傳送訊息、嵌入連結、讀取訊息紀錄、連線、說話
BASE_PERMISSIONS = (1 << 10) | (1 << 11) | (1 << 14) | (1 << 16) | (1 << 20) | (1 << 21)


# --- Token 加密（Windows DPAPI：只有這台電腦的這個 Windows 使用者解得開）---

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not function(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)):  # UI_FORBIDDEN
        raise OSError("DPAPI 失敗")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def save_token(settings, token):
    token = (token or "").strip()
    value = base64.b64encode(_dpapi(token.encode("utf-8"), True)).decode("ascii") if token else ""
    settings.set("dcbot_token", value)


def load_token(settings):
    value = settings.get("dcbot_token") or ""
    if not value:
        return ""
    try:
        return _dpapi(base64.b64decode(value), False).decode("utf-8")
    except Exception:
        return ""          # 換了電腦或使用者：解不開，要重新輸入


def parse_id(text):
    """Discord ID（數字）；空白或格式不對回傳 None。"""
    text = (text or "").strip()
    return int(text) if text.isdigit() else None


class BotService:
    """機器人的生命週期與狀態。start / stop 在介面執行緒呼叫；機器人在自己的執行緒和 asyncio 迴圈裡跑。

    狀態改變或有新記錄時呼叫 listener（在機器人執行緒，介面要自己轉回 UI 執行緒）。
    """

    def __init__(self, settings):
        self.settings = settings
        self.state = STOPPED
        self.error = ""
        self.name = ""
        self.app_id = None
        self.guilds = 0
        self.playing = {}                        # guild id → (伺服器名稱, 歌名)
        self.logs = collections.deque(maxlen=400)
        self.log_count = 0                       # 累計筆數（介面判斷有沒有新記錄）
        self.forward = collections.deque(maxlen=200)   # 要轉發到記錄頻道的訊息
        self._listeners = []
        self._thread = None
        self._loop = None
        self.bot = None
        self.library = None                      # 音樂頁的 MusicLibrary（/library 指令用；主程式設定）

    # --- 狀態 ---

    def add_listener(self, callback):
        self._listeners.append(callback)

    def _notify(self):
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                pass

    def _set_state(self, state, error=""):
        self.state = state
        self.error = error
        self._notify()

    def log(self, message, forward=True):
        line = f"{time.strftime('%H:%M:%S')}  {message}"
        self.logs.append(line)
        self.log_count += 1
        if forward:
            self.forward.append(message)
        try:
            logger.write_log(f"[dcbot] {message}")
        except Exception:
            pass
        self._notify()

    def set_playing(self, guild, title):
        if title:
            self.playing[guild.id] = (guild.name, title)
        else:
            self.playing.pop(guild.id, None)
        self._notify()

    def on_ready(self, bot):
        self.name = str(bot.user) if bot.user else ""
        self.app_id = bot.application_id or (bot.user.id if bot.user else None)
        self.guilds = len(bot.guilds)
        self._set_state(ONLINE)

    def update_guilds(self, bot):
        self.guilds = len(bot.guilds)
        self._notify()

    @property
    def running(self):
        return self.state in (STARTING, ONLINE, STOPPING)

    # --- 啟動 / 停止 ---

    def start(self):
        if self.running:
            return True
        if not self.extension_installed():
            self._set_state(ERROR, "請先下載 DC 音樂機器人擴充")
            return False
        token = load_token(self.settings)
        if not token:
            self._set_state(ERROR, "還沒有設定 Token")
            return False
        self.playing.clear()
        self._set_state(STARTING)
        self.log("正在連線到 Discord…", forward=False)
        self._thread = threading.Thread(target=self._run, args=(token,), name="dcbot", daemon=True)
        self._thread.start()
        return True

    def _run(self, token):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        error = ""
        try:
            loop.run_until_complete(self._main(token))
        except Exception as exc:          # discord 的例外在 _main 裡轉成中文說明
            error = _describe_error(exc)
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                pass
            loop.close()
            self._loop = None
            self.bot = None
            self.playing.clear()
            if error:
                self.log(f"錯誤：{error}", forward=False)
                self._set_state(ERROR, error)
            else:
                self.log("機器人已停止", forward=False)
                self._set_state(STOPPED)

    async def _main(self, token):
        await self._use_extension()
        import discord
        from discord.ext import commands
        from ui import dcbot_cogs

        settings = self.settings
        _check_davey(self)
        # 只用斜線指令：不需要讀訊息內容（Message Content Intent），一般權限就夠
        bot = commands.Bot(command_prefix=commands.when_mentioned, intents=discord.Intents.default(),
                           help_command=None)
        self.bot = bot
        handler = _LogHandler(self)
        discord_logger = logging.getLogger("discord")
        discord_logger.addHandler(handler)
        discord_logger.setLevel(logging.INFO)
        discord_logger.propagate = False       # 只寫進機器人記錄，不往 Python 根記錄器送
        for name in ("discord.gateway", "discord.voice_state"):     # 端對端加密（DAVE / MLS）的過程是 debug
            logging.getLogger(name).setLevel(logging.DEBUG)
        try:
            async with bot:                    # 先初始化 bot，再加入功能（背景迴圈要等 bot 準備好）
                await dcbot_cogs.setup(bot, self)
                await bot.start(token)
        finally:
            discord_logger.removeHandler(handler)

    async def _use_extension(self):
        """啟動時的擴充更新還在跑就先等它（最多 CORE_WAIT_S 秒），再把擴充資料夾加進匯入路徑。"""
        from modules import dcbot_core  # type: ignore
        if not dcbot_core.ready.is_set():
            self.log("正在檢查擴充的更新…", forward=False)
            await asyncio.to_thread(dcbot_core.ready.wait, CORE_WAIT_S)
        packages = dcbot_core.activate(self.bin_path())      # 沒安裝時丟出 NotInstalled
        stale = dcbot_core.loaded_elsewhere(packages)
        if stale:
            self.log(f"擴充已更新（{'、'.join(stale)}），重新開啟 Downloader 後生效", forward=False)
        import discord
        self.log(f"discord.py {discord.__version__}", forward=False)

    # --- 擴充（discord.py 等需要另外下載）---

    @staticmethod
    def bin_path():
        from modules import config  # type: ignore
        return os.path.join(config.INSTALL_DIR, "bin")

    def extension_installed(self):
        try:
            from modules import dcbot_core  # type: ignore
            return dcbot_core.is_installed(self.bin_path())
        except Exception:
            return False

    def extension_info(self):
        """(discord.py 版本, 佔用位元組)；沒安裝時 (None, 0)。"""
        from modules import dcbot_core  # type: ignore
        return dcbot_core.installed_version(self.bin_path()), dcbot_core.folder_size(self.bin_path())

    def install_extension(self, on_status, on_progress, on_done):
        """在背景下載擴充。回呼都在背景執行緒（介面自己轉回 UI 執行緒）；on_done(錯誤說明或 None)。"""
        def worker():
            from modules import dcbot_core  # type: ignore
            try:
                version = dcbot_core.install(self.bin_path(), on_status, on_progress)
                self.log(f"已下載 DC 音樂機器人擴充（discord.py {version}）", forward=False)
                on_done(None)
            except Exception as error:
                message = _describe_error(error)
                self.log(f"擴充下載失敗：{message}", forward=False)
                on_done(message)
        threading.Thread(target=worker, name="dcbot-install", daemon=True).start()

    def uninstall_extension(self):
        """移除擴充（會先停止機器人）。回傳 True＝全部刪除；False＝有檔案使用中，重開程式後會刪掉。"""
        from modules import dcbot_core  # type: ignore
        if self.running:
            self.shutdown()
        removed = dcbot_core.uninstall(self.bin_path())
        self.log("已移除 DC 音樂機器人擴充" + ("" if removed else "（部分檔案使用中，重新開啟程式後刪除）"),
                 forward=False)
        self._notify()
        return removed

    def stop(self):
        bot, loop = self.bot, self._loop
        if bot is None or loop is None or self.state == STOPPING:
            return
        self._set_state(STOPPING)
        try:
            asyncio.run_coroutine_threadsafe(bot.close(), loop)
        except RuntimeError:
            pass

    def shutdown(self, timeout=5.0):
        """關閉程式時：停止機器人並等它結束（最多 timeout 秒）。"""
        self.stop()
        if self._thread is not None:
            self._thread.join(timeout)

    # --- 邀請連結 ---

    def invite_url(self):
        if not self.app_id:
            return None
        return (f"https://discord.com/oauth2/authorize?client_id={self.app_id}&permissions={BASE_PERMISSIONS}"
                "&scope=bot%20applications.commands")


class _LogHandler(logging.Handler):
    """discord.py 的警告與語音連線訊息寫進機器人記錄（沒聲音時看得出卡在哪一步）。"""

    VOICE = ("discord.voice_state", "discord.voice_client", "discord.player")

    KEYWORDS = ("dave", "mls", "transition", "epoch")

    def __init__(self, service):
        super().__init__(logging.DEBUG)
        self.service = service

    def emit(self, record):
        if record.levelno < logging.WARNING:
            if record.levelno < logging.INFO:            # debug 只留端對端加密相關的
                if not any(word in str(record.msg).lower() for word in self.KEYWORDS):
                    return
            elif not record.name.startswith(self.VOICE):
                return
        try:
            self.service.log(f"discord：{record.getMessage()}", forward=record.levelno >= logging.WARNING)
        except Exception:
            pass


def _check_davey(service):
    """discord.py 2.7 是照 davey 0.1.x 寫的：davey 0.2 起金鑰要另外呼叫 prepare/execute_transition 才會生效，
    discord.py 不會呼叫，結果加密頻道裡永遠送出沒加密的聲音（大家聽不到）。版本不對時寫進記錄。"""
    try:
        import davey
    except ImportError:
        service.log("缺少 davey 套件：語音頻道需要端對端加密，機器人會沒有聲音")
        return
    import discord
    # 只有 discord.py 2.7 已知不相容；之後的版本自己宣告需要哪個 davey，自動更新會照它的要求下載
    if discord.__version__.startswith("2.7.") and hasattr(davey.DaveSession, "prepare_transition"):
        service.log(f"davey {davey.__version__} 與 discord.py {discord.__version__} 不相容（播放會沒聲音），請改裝 davey 0.1.7")


def _describe_error(exc):
    name = type(exc).__name__
    if name == "LoginFailure":
        return "Token 無效：請到 Discord 開發者入口重新產生 Token 後貼上"
    if name == "NotInstalled":
        return "請先下載 DC 音樂機器人擴充"
    if name in ("ClientConnectorError", "ClientConnectorDNSError", "gaierror", "URLError", "timeout", "TimeoutError"):
        return "無法連線到 Discord，請檢查網路"
    return f"{name}: {exc}" if str(exc) else name
