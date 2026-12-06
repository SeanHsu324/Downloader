'''共用設定：安裝路徑、外部工具路徑與 settings.json 讀寫。

所有模組都從這裡取得路徑，不再各自讀取 renew.json。
'''

import json
import os
import sys
import threading

JSON_ENCODING = "utf-8"

# 更新器使用的本機資料（Updater.exe 與 renew 模組共用）
WORK_PATH = r"c:\downloadsitt"
RENEW_JSON_PATH = os.path.join(WORK_PATH, "renew.json")

DEFAULT_DOWNLOAD_FOLDER = os.path.join(os.path.expanduser("~"), "Desktop", "youtube下載")


def resource_path(relative_path: str) -> str:
    """取得資源的正確路徑（適用於開發和打包後的環境）。"""
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)


def read_json(path: str) -> dict:
    """讀取 JSON 物件；檔案不存在、損毀或不是物件時回傳空字典。"""
    try:
        with open(path, "r", encoding=JSON_ENCODING) as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(path: str, data: dict) -> None:
    """以暫存檔 + 取代的方式寫入，避免寫到一半當機造成檔案損毀。"""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    temporary_path = f"{path}.tmp"
    try:
        with open(temporary_path, "w", encoding=JSON_ENCODING) as file:
            json.dump(data, file, ensure_ascii=False, indent=4)
            file.write("\n")
        os.replace(temporary_path, path)
    except BaseException:
        try:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)
        except OSError:
            pass
        raise


def _resolve_install_dir() -> str:
    """安裝目錄 = renew.json 的「下載位置」。

    沒有時：打包版以 exe 所在資料夾為準並寫回；原始碼執行只使用目前資料夾、不寫回。
    注意：DownloadSetup.exe 解除安裝時會整個刪除「下載位置」資料夾，
    所以絕不能把任意的工作目錄（例如桌面）寫進去。
    """
    renew_data = read_json(RENEW_JSON_PATH)
    install_dir = renew_data.get("下載位置")
    if isinstance(install_dir, str) and install_dir.strip():
        return install_dir

    if not getattr(sys, "frozen", False):
        return os.getcwd()

    install_dir = os.path.dirname(sys.executable)
    renew_data["下載位置"] = install_dir
    try:
        write_json(RENEW_JSON_PATH, renew_data)
    except OSError:
        pass  # 沒有權限寫入時不影響執行
    return install_dir


INSTALL_DIR = _resolve_install_dir()
BIN_DIR = os.path.join(INSTALL_DIR, "bin")
FFMPEG_PATH = os.path.join(BIN_DIR, "ffmpeg", "ffmpeg.exe")
YT_DLP_PATH = os.path.join(BIN_DIR, "yt_dlp", "yt-dlp.exe")
NODE_DIR = os.path.join(BIN_DIR, "nodejs")
SETTINGS_PATH = os.path.join(INSTALL_DIR, "settings.json")
COOKIE_PATH = os.path.join(INSTALL_DIR, "cookie.txt")

_COOKIE_HEADERS = ("# Netscape HTTP Cookie File", "# HTTP Cookie File")


def cookie_file():
    """cookie.txt 有內容且為 Netscape 格式時回傳路徑，否則回傳 None。

    只讀第一行判斷格式，不讀取或記錄 cookie 內容。
    空白檔（安裝程式預設建立的）視為未設定。
    """
    try:
        if os.path.getsize(COOKIE_PATH) == 0:
            return None
        with open(COOKIE_PATH, "r", encoding="utf-8", errors="replace") as file:
            first_line = file.readline().strip()
    except OSError:
        return None
    return COOKIE_PATH if first_line.startswith(_COOKIE_HEADERS) else None


def cookie_status() -> str:
    """"ok"、"empty"（未設定）或 "invalid"（有內容但格式不對）。"""
    try:
        if os.path.getsize(COOKIE_PATH) == 0:
            return "empty"
    except OSError:
        return "empty"
    return "ok" if cookie_file() else "invalid"


# --- settings.json ---

VIDEO_QUALITY_FORMATS = {
    "最高畫質": "bv*+ba/b",
    "1080p": "bv*[height<=1080]+ba/b",
    "720p": "bv*[height<=720]+ba/b",
    "480p": "bv*[height<=480]+ba/b",
    "240p": "bv*[height<=240]+ba/b",
    "144p": "bv*[height<=144]+ba/b",
}

AUDIO_FORMAT = "ba/best"

# 舊版設定的畫質字串 → 新字串
_QUALITY_FORMAT_MIGRATIONS = {
    "bestvideo[ext=mp4]+bestaudio/mp4": "bv*+ba/b",
    "bestvideo[height<=1080]+bestaudio/mp4": "bv*[height<=1080]+ba/b",
    "bestvideo[height<=720]+bestaudio/mp4": "bv*[height<=720]+ba/b",
    "bestvideo[height<=480]+bestaudio/mp4": "bv*[height<=480]+ba/b",
    "bestvideo[height<=240]+bestaudio/mp4": "bv*[height<=240]+ba/b",
    "bestvideo[height<=144]+bestaudio/mp4": "bv*[height<=144]+ba/b",
}

DEFAULT_SETTINGS = {
    "background_color": "Dark",
    "subject_color": "#3E6A85",
    "backdrop_colors": "#7FA6BF,#A9D3C8,#C3CFE6",
    "backdrop_flow": "True",
    "text_color": "white",
    "hover_color": "#355B72",
    "mp4": VIDEO_QUALITY_FORMATS["最高畫質"],
    "mp3": AUDIO_FORMAT,
    "download_folder": DEFAULT_DOWNLOAD_FOLDER,
    "check_button": "True",
    "renew_check_button": "True",
    "oauth_check_button": "False",
    "max_concurrent": "2",          # 同時下載數量
    "subtitles": "False",           # 下載中文/英文字幕
    "clipboard_watch": "True",      # 自動帶入剪貼簿中的 YouTube 網址
    "last_media": "mp4",            # 上次選的格式
    "window_geometry": "",          # 視窗大小與位置，例如 960x620+100+80
    "window_zoomed": "False",       # 關閉時是否為最大化
    "close_to_island": "True",      # 關閉主視窗時縮到靈動島（程式繼續在背景執行）
    "animations": "True",           # 介面動畫（視窗淡入淡出、頁面滑入）
    "island_theme": "black",        # 靈動島主題：black / graphite / glass / rose / lavender / peach
    "island_shape": "island",       # 靈動島造型：island（浮動膠囊）/ notch（瀏海）
    "island_tab": "NowTab",         # 靈動島面板上次看的分頁
    "agent_notify": "True",         # AI 助手完成 / 需要確認時，靈動島顯示通知
    "agent_detect": "True",         # 偵測 AI 助手（Claude Code、Codex）的狀態
    "clipboard_history": "True",    # 記錄剪貼簿（只存在記憶體；釘選的才存檔）
    "island_dwell": "normal",       # 滑鼠停在邊緣多久叫出凸片：fast / normal / slow
    "island_hidden_tabs": "",       # 面板不顯示的分頁（逗號分隔的類別名稱）
    "island_activities_off": "",    # 凸片不顯示的活動：music, external, downloads, clipboard, agents
    "focus_minutes": "25",          # 專注計時：專注分鐘
    "break_minutes": "5",           # 專注計時：休息分鐘
    # --- DC 音樂機器人（ui/dcbot.py）---
    "dcbot_token": "",              # Discord 機器人 Token（Windows DPAPI 加密後的 base64，只有這個使用者解得開）
    "dcbot_owner_id": "",           # 擁有者的 Discord 使用者 ID（可以用管理指令）
    "dcbot_autostart": "False",     # 開啟程式時自動啟動機器人
    "dcbot_library": "True",        # 伺服器成員可以用 /library 播放媒體庫的歌
    "dcbot_volume": "30",           # 機器人播放的預設音量（%，1–100；/volume 可以在伺服器裡調）
    "dcbot_log_channel": "",        # 把機器人記錄轉發到這個文字頻道 ID（空白＝不轉發）
}

MAX_CONCURRENT_CHOICES = ("1", "2", "3")

# 檔案中布林值以 "True"/"False" 字串保存，維持與舊版 settings.json 相容
_BOOL_KEYS = ("backdrop_flow", "check_button", "renew_check_button", "oauth_check_button", "subtitles", "clipboard_watch",
              "window_zoomed", "close_to_island", "animations", "agent_notify", "agent_detect",
              "clipboard_history", "dcbot_autostart", "dcbot_library")
_STRING_KEYS = ("subject_color", "text_color", "hover_color", "download_folder")


def _normalize(data: dict) -> bool:
    """修復缺少或不合法的欄位，回傳是否有修改。未知欄位保持不變。"""
    changed = False
    for key, value in DEFAULT_SETTINGS.items():
        if key not in data:
            data[key] = value
            changed = True

    if data.get("background_color") not in {"Dark", "Light", "System"}:
        data["background_color"] = DEFAULT_SETTINGS["background_color"]
        changed = True

    migrated = _QUALITY_FORMAT_MIGRATIONS.get(data.get("mp4"))
    if migrated:
        data["mp4"] = migrated
        changed = True
    if data.get("mp4") not in VIDEO_QUALITY_FORMATS.values():
        data["mp4"] = DEFAULT_SETTINGS["mp4"]
        changed = True

    if data.get("mp3") != AUDIO_FORMAT:
        data["mp3"] = AUDIO_FORMAT
        changed = True

    for key in _STRING_KEYS:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            data[key] = DEFAULT_SETTINGS[key]
            changed = True

    for key in _BOOL_KEYS:
        if data.get(key) not in {"True", "False"}:
            data[key] = DEFAULT_SETTINGS[key]
            changed = True

    if data.get("last_media") not in ("mp4", "mp3"):
        data["last_media"] = "mp4"
        changed = True
    if not isinstance(data.get("window_geometry"), str):
        data["window_geometry"] = ""
        changed = True

    if data.get("max_concurrent") not in MAX_CONCURRENT_CHOICES:
        data["max_concurrent"] = DEFAULT_SETTINGS["max_concurrent"]
        changed = True

    # OAuth2 功能尚未完成，暫時強制關閉
    if data.get("oauth_check_button") == "True":
        data["oauth_check_button"] = "False"
        changed = True

    return changed


class Settings:
    """settings.json 的唯一入口。介面只透過 get/set 存取，set 會立即存檔。"""

    def __init__(self, path: str = SETTINGS_PATH):
        self.path = path
        self._lock = threading.RLock()
        self._data = read_json(path)
        if _normalize(self._data) or not os.path.exists(path):
            self.save()

    def get(self, key: str):
        with self._lock:
            return self._data.get(key, DEFAULT_SETTINGS.get(key))

    def get_bool(self, key: str) -> bool:
        return self.get(key) == "True"

    def set(self, key: str, value) -> bool:
        if isinstance(value, bool):
            value = "True" if value else "False"
        with self._lock:
            self._data[key] = value
        return self.save()

    def update(self, **values) -> bool:
        with self._lock:
            for key, value in values.items():
                if isinstance(value, bool):
                    value = "True" if value else "False"
                self._data[key] = value
        return self.save()

    def save(self) -> bool:
        with self._lock:
            snapshot = dict(self._data)
        try:
            write_json(self.path, snapshot)
            return True
        except (OSError, TypeError, ValueError) as error:
            try:
                from .log import logger
                logger.write_log(f"[config] 寫入 settings.json 失敗: {error}")
            except Exception:
                print(f"寫入 settings.json 失敗: {error}")
            return False

    @property
    def download_folder(self) -> str:
        return self.get("download_folder") or DEFAULT_DOWNLOAD_FOLDER

    @property
    def video_format(self) -> str:
        return self.get("mp4")

    @property
    def quality_label(self) -> str:
        fmt = self.video_format
        for label, value in VIDEO_QUALITY_FORMATS.items():
            if value == fmt:
                return label
        return "最高畫質"
