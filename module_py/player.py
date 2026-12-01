'''播放引擎（不含介面）：libmpv 的安裝與播放控制。

libmpv（約 30MB 下載、解壓後約 120MB）不放進安裝檔，第一次使用音樂 / 影院時才下載到 bin/mpv/。
來源是 mpv 官方網站列出的 Windows 版本 shinchiro/mpv-winbuild-cmake；
壓縮檔是 .7z，先用 Windows 內建的 tar.exe 解壓，失敗時改用 7-Zip 官方的 7zr.exe。

Player 的所有方法都要在 Tk 主執行緒呼叫；結束播放等事件由 libmpv 的執行緒送出，
介面層要自己用 call_in_ui 轉回主執行緒。
'''

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.request

from . import config

try:
    from .log import logger
except ImportError:
    logger = None

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MPV_DIR = os.path.join(config.BIN_DIR, "mpv")
MPV_DLL = os.path.join(MPV_DIR, "libmpv-2.dll")
MPV_VERSION_FILE = os.path.join(MPV_DIR, "version.json")
MPV_RELEASE_API = "https://api.github.com/repos/shinchiro/mpv-winbuild-cmake/releases/latest"
# x86_64（非 v3）：舊 CPU 也能用
MPV_ASSET_RE = re.compile(r"^mpv-dev-x86_64-\d+-git-[0-9a-f]+\.7z$")
SEVEN_ZIP_URL = "https://www.7-zip.org/a/7zr.exe"
SYSTEM_TAR = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tar.exe")


def player_set_logger(log_instance):
    global logger
    logger = log_instance


def log(message):
    message_text = f"[player] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


# ---------------------------------------------------------------------------
# 安裝 libmpv
# ---------------------------------------------------------------------------

def is_installed() -> bool:
    return os.path.isfile(MPV_DLL)


def _http_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Downloader"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def _download(url, destination, on_progress):
    request = urllib.request.Request(url, headers={"User-Agent": "Downloader"})
    with urllib.request.urlopen(request, timeout=30) as response, open(destination, "wb") as output:
        total = int(response.headers.get("Content-Length", 0))
        received = 0
        while True:
            chunk = response.read(1024 * 256)
            if not chunk:
                break
            output.write(chunk)
            received += len(chunk)
            if total:
                on_progress(received / total)


def _extract_7z(archive, destination):
    """解壓 .7z；回傳是否成功。"""
    attempts = []
    if os.path.isfile(SYSTEM_TAR):
        attempts.append([SYSTEM_TAR, "-xf", archive, "-C", destination])
    seven_zip = os.path.join(destination, "7zr.exe")
    try:
        if attempts:
            result = subprocess.run(attempts[0], capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW)
            if result.returncode == 0 and _find_dll(destination):
                return True
            log(f"tar.exe 無法解壓 .7z（{(result.stderr or '').strip()[:200]}），改用 7zr.exe")
        _download(SEVEN_ZIP_URL, seven_zip, lambda _v: None)
        result = subprocess.run([seven_zip, "x", "-y", f"-o{destination}", archive],
                                capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW)
        return result.returncode == 0 and _find_dll(destination) is not None
    finally:
        if os.path.exists(seven_zip):
            try:
                os.remove(seven_zip)
            except OSError:
                pass


def _find_dll(folder):
    for root, _, names in os.walk(folder):
        for name in names:
            if name.lower() == "libmpv-2.dll":
                return os.path.join(root, name)
    return None


def install(on_status=lambda text: None, on_progress=lambda value: None):
    """下載並安裝 libmpv（在背景執行緒呼叫）。失敗時丟出例外，不留下半套檔案。"""
    on_status("正在取得播放元件資訊…")
    release = _http_json(MPV_RELEASE_API)
    asset = next((a for a in release.get("assets", []) if MPV_ASSET_RE.match(a.get("name", ""))), None)
    if asset is None:
        raise RuntimeError("找不到 Windows 版的播放元件")
    os.makedirs(MPV_DIR, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mpv_", dir=MPV_DIR) as work:
        archive = os.path.join(work, asset["name"])
        size_mb = asset.get("size", 0) / 1048576
        on_status(f"正在下載播放元件（{size_mb:.0f} MB）…")
        _download(asset["browser_download_url"], archive, on_progress)
        on_status("正在解壓縮…")
        extracted = os.path.join(work, "x")
        os.makedirs(extracted)
        if not _extract_7z(archive, extracted):
            raise RuntimeError("無法解壓縮播放元件")
        temporary = MPV_DLL + ".download"
        shutil.move(_find_dll(extracted), temporary)
        os.replace(temporary, MPV_DLL)
    config.write_json(MPV_VERSION_FILE, {"version": release.get("tag_name", ""), "asset": asset["name"]})
    log(f"播放元件已安裝：{asset['name']}")


def install_async(on_status, on_progress, on_done):
    """背景安裝；on_done(error_or_None) 在背景執行緒呼叫。"""
    def worker():
        try:
            install(on_status, on_progress)
            on_done(None)
        except Exception as error:
            log(f"播放元件安裝失敗: {error}")
            on_done(error)
    threading.Thread(target=worker, name="InstallMpv", daemon=True).start()


# ---------------------------------------------------------------------------
# 播放
# ---------------------------------------------------------------------------

_mpv_module = None


def _load_mpv():
    """匯入 python-mpv；它在匯入時就會載入 dll，所以要先把 bin/mpv 加進 PATH。"""
    global _mpv_module
    if _mpv_module is None:
        if not is_installed():
            raise RuntimeError("播放元件尚未安裝")
        os.environ["PATH"] = MPV_DIR + os.pathsep + os.environ.get("PATH", "")
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(MPV_DIR)
        import mpv
        _mpv_module = mpv
    return _mpv_module


def is_stream(path):
    return isinstance(path, str) and path.startswith(("http://", "https://"))


def _stream_options(video):
    """讓 libmpv 透過程式的 yt-dlp 直接串流網址（不下載）。找不到 yt-dlp 時不開啟。

    cookie 用暫存副本（yt-dlp 會改寫 cookie 檔），JS 執行環境沿用下載時的 Node.js。
    """
    if not os.path.isfile(config.YT_DLP_PATH):
        return {}
    raw = []
    cookie = config.cookie_file()
    if cookie:
        try:
            copy = os.path.join(tempfile.gettempdir(), "downloader_stream_cookies.txt")
            shutil.copyfile(cookie, copy)
            raw.append(f"cookies={copy}")
        except OSError:
            pass
    try:
        from . import download
        args = download.js_runtime_args()
        if len(args) == 2:
            raw.append(f"js-runtimes={args[1]}")
    except Exception:
        pass
    options = {
        "ytdl": "yes",
        "script_opts": f"ytdl_hook-ytdl_path={config.YT_DLP_PATH}",
        "ytdl_format": "bestvideo[height<=1080]+bestaudio/best" if video else "bestaudio/best",
    }
    if raw:
        options["ytdl_raw_options"] = ",".join(raw)
    return options


class Player:
    """包裝 libmpv。on_end(path, reason) 在 libmpv 執行緒呼叫，reason 為 'eof' 或 'error'。

    window=True：影片播放用，由 mpv 自己開視窗（內建進度條、全螢幕、字幕與快捷鍵）；
    使用者關閉視窗（或按 q）時在 libmpv 執行緒呼叫 on_closed()。
    """

    def __init__(self, on_end=None, video=False, wid=None, window=False, title=None, on_closed=None):
        mpv = _load_mpv()
        options = {
            "idle": "yes",
            "keep_open": "no",
            "ytdl": "no",
            **_stream_options(video=video or window),
            "input_default_bindings": False,
            "input_vo_keyboard": False,
            "osc": False,
            "audio_display": "no",          # 音樂檔的封面圖片不要開視窗
            "volume_max": 100,
        }
        if window:
            options.update(
                vid="auto", hwdec="auto-safe", force_window="yes", osc=True, input_default_bindings=True,
                input_vo_keyboard=True, keep_open="no", autofit_larger="90%x90%", geometry="1280x720",
                title=title or "${filename/no-ext}", sub_auto="fuzzy", slang="zh-TW,zh-Hant,zh,chi,en",
                screenshot_directory="~~desktop/",
            )
            options.pop("audio_display")
        elif video:
            options.update(vid="auto", hwdec="auto-safe")
            if wid is not None:
                options["wid"] = str(wid)
        else:
            options["vid"] = "no"
        self._mpv = mpv.MPV(**options)
        self._on_end = on_end
        self._on_closed = on_closed
        self.path = None
        self.closed = False
        self._mpv.event_callback("end-file")(self._handle_end)
        self._mpv.event_callback("shutdown")(self._handle_shutdown)
        if window:
            # 換集時記住目前的檔案
            self._mpv.observe_property("path", self._on_path)

    def _on_path(self, _name, value):
        if value:
            self.path = value

    def _handle_shutdown(self, _event):
        self.closed = True
        if self._on_closed:
            self._on_closed()

    def _handle_end(self, event):
        data = getattr(event, "data", None)
        reason = getattr(data, "reason", None)
        # libmpv 的 end-file reason：0 = eof、4 = error；1/2/3 = stop/quit/redirect（換歌時也會送）
        if reason in (0, 4) and self._on_end:
            self._on_end(self.path, "eof" if reason == 0 else "error")

    # --- 控制 ---

    def play(self, path, start=0.0):
        self.path = path
        if start:
            self._mpv.loadfile(path, start=str(start))
        else:
            self._mpv.loadfile(path)
        self._mpv.pause = False

    def play_playlist(self, paths, index=0, start=0.0):
        """播放清單（影院的集數）：從 index 開始，第一集從 start 秒開始，播完自動接下一集。"""
        for i, path in enumerate(paths):
            options = {"start": f"{start:.1f}"} if i == index and start else {}
            self._mpv.loadfile(path, "append", **options)
        self.path = paths[index]
        self._mpv.playlist_pos = index
        self._mpv.pause = False

    @property
    def playlist_pos(self):
        try:
            return self._mpv.playlist_pos
        except Exception:
            return None

    @property
    def playlist_count(self):
        try:
            return self._mpv.playlist_count or 0
        except Exception:
            return 0

    def stop(self):
        self.path = None
        self._mpv.command("stop")

    def toggle_pause(self):
        if self.path:
            self._mpv.pause = not self._mpv.pause

    def seek(self, seconds):
        if self.path:
            try:
                self._mpv.seek(max(0.0, seconds), "absolute")
            except Exception:
                pass

    # --- 狀態 ---

    @property
    def paused(self) -> bool:
        return bool(self._mpv.pause) or not self.path

    @property
    def position(self) -> float:
        try:
            return self._mpv.time_pos or 0.0
        except Exception:          # 視窗已關閉
            return 0.0

    @property
    def duration(self) -> float:
        try:
            return self._mpv.duration or 0.0
        except Exception:
            return 0.0

    @property
    def volume(self) -> float:
        return self._mpv.volume or 0.0

    @volume.setter
    def volume(self, value):
        self._mpv.volume = max(0, min(100, value))

    def close(self):
        try:
            self._mpv.terminate()
        except Exception:
            pass
