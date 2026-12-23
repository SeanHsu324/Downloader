'''下載引擎：把網址分類、組出 yt-dlp 指令、在背景執行並回報進度。

這個模組不碰任何介面元件（沒有 tkinter）。介面層建立 DownloadJob、
提供 on_progress / on_done 回呼，並自行把更新交回 Tk 主執行緒。
'''

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

from . import config

try:
    from .log import logger
except ImportError:
    logger = None


def download_set_logger(log_instance):
    global logger
    logger = log_instance


def log(message):
    message_text = f"[download] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# --- JavaScript 執行環境（解 YouTube 的 JS 驗證）---
# yt-dlp 預設只啟用 Deno；沒有 Deno 的電腦會「n challenge solving failed」，
# 結果是缺少高畫質格式，年齡限制影片甚至完全無法下載。
# 所以一律明確指定 Node.js（優先使用內建的 bin/nodejs，版本由更新程式維護）。

def _find_node():
    bundled = os.path.join(config.NODE_DIR, "node.exe")
    if os.path.isfile(bundled):
        return bundled
    return shutil.which("node")


NODE_PATH = _find_node()
if NODE_PATH:
    log(f"使用 Node.js: {NODE_PATH}")
else:
    log("警告: 找不到 Node.js，高畫質與年齡限制影片可能無法下載")


def js_runtime_args() -> list:
    """傳給 yt-dlp 的 JS 執行環境參數（Deno 若存在仍會一併使用）。"""
    return ["--js-runtimes", f"node:{NODE_PATH}"] if NODE_PATH else []


# --- 網址分類 ---

KIND_VIDEO = "video"
KIND_PLAYLIST = "playlist"
KIND_CHANNEL = "channel"


# 複製這些網站的影片網址時自動帶入 / 提示下載：{網域: 路徑要符合的樣式}。
# 只影響「自動」的行為；手動貼上時任何網址都會嘗試（yt-dlp 支援上千個網站）。
_VIDEO_SITES = {
    "bilibili.com": r"/(video|bangumi/play|list|festival)/", "b23.tv": r"/\w", "bilibili.tv": r"/video/",
    "tiktok.com": r"/(@[^/]+/video/|t/)", "vm.tiktok.com": r"/\w", "vt.tiktok.com": r"/\w", "douyin.com": r"/video/",
    "v.douyin.com": r"/\w", "x.com": r"/[^/]+/status/", "twitter.com": r"/[^/]+/status/",
    "instagram.com": r"/([^/]+/)?(p|reels?|tv)/", "facebook.com": r"/(watch|reel|share/[vr]/|[^/]+/videos/)",
    "fb.watch": r"/\w", "threads.net": r"/@[^/]+/post/", "threads.com": r"/@[^/]+/post/",
    "vimeo.com": r"/(\d|channels/|showcase/)", "dailymotion.com": r"/(video|playlist)/", "dai.ly": r"/\w",
    "twitch.tv": r"/(videos/|[^/]+/clip/)", "clips.twitch.tv": r"/\w", "soundcloud.com": r"/[^/]+/[^/]+",
    "nicovideo.jp": r"/watch/", "nico.ms": r"/\w", "reddit.com": r"/r/[^/]+/comments/", "v.redd.it": r"/\w",
    "weibo.com": r"/tv/", "streamable.com": r"/\w", "ted.com": r"/talks/", "rumble.com": r"/v",
    "bandcamp.com": r"/(track|album)/", "youku.com": r"/v", "iqiyi.com": r"/v_", "v.qq.com": r"/x/",
    "ixigua.com": r"/\d", "acfun.cn": r"/(v|bangumi)/", "xiaohongshu.com": r"/(explore|discovery)/", "xhslink.com": r"/\w",
    "kuaishou.com": r"/(short-video|f)/", "tver.jp": r"/episodes/", "abema.tv": r"/video/", "openrec.tv": r"/live/",
    "naver.com": r"/(v|video)/", "sooplive.co.kr": r"/player/", "bsky.app": r"/profile/[^/]+/post/",
    "pinterest.com": r"/pin/", "tumblr.com": r"/[^/]+/\d", "linkedin.com": r"/posts/", "imgur.com": r"/\w",
    "odysee.com": r"/@", "archive.org": r"/details/", "kick.com": r"/([^/]+/)?(video|clips)", "mixcloud.com": r"/[^/]+/[^/]+",
    "vk.com": r"/(video|clip)", "ok.ru": r"/video/", "9gag.com": r"/gag/", "news.tvbs.com.tw": r"/.+/\d",
    "bbc.com": r"/.*(video|av/)", "cnn.com": r"/video", "loom.com": r"/share/", "medal.tv": r"/.*clips/",
}


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def is_web_url(text: str) -> bool:
    """像是一個完整的網址（http / https）。"""
    text = (text or "").strip()
    if not re.match(r"https?://\S+$", text, re.I):
        return False
    host = _host(text)
    return "." in host.strip(".") or host == "localhost"


def is_youtube_url(url: str) -> bool:
    host = _host((url or "").strip())
    return host == "youtu.be" or host == "youtube.com" or host.endswith((".youtube.com", ".youtube-nocookie.com"))


def is_video_page_url(text: str) -> bool:
    """看網址就知道是影片：YouTube、常見的影音網站、或直接是影音檔（自動帶入剪貼簿時用）。"""
    text = (text or "").strip()
    if not is_web_url(text):
        return False
    path = urlsplit(text).path
    if is_youtube_url(text):
        return len(path) > 1
    if path.lower().endswith((".m3u8", ".mpd", ".mp4", ".webm", ".mp3", ".m4a")):
        return True
    host = _host(text)
    return any((host == site or host.endswith("." + site)) and re.match(pattern, path, re.I)
               for site, pattern in _VIDEO_SITES.items())


def is_single_video_url(url: str) -> bool:
    """有 v= 參數，或是 /shorts/、/embed/ 路徑。"""
    try:
        parsed = urlsplit(url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        path = parsed.path.lower()
        return bool(query.get("v")) or path.startswith("/shorts/") or path.startswith("/embed/")
    except (TypeError, ValueError):
        return False


def remove_playlist_parameters(url: str) -> str:
    """保留影片 ID，移除 list/index 等播放清單參數。"""
    try:
        parsed = urlsplit(url)
        query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
                 if key.lower() not in {"list", "index", "start_radio"}]
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))
    except (TypeError, ValueError):
        return url.split("&list=", 1)[0]


def is_playlist_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        return "playlist" in parsed.path.lower() or bool(query.get("list"))
    except (TypeError, ValueError):
        return "playlist?" in url or "list=" in url


def is_youtube_channel_url(url: str) -> bool:
    """/@handle、/user/、/channel/、/c/ 開頭的 youtube.com 網址。"""
    try:
        parsed_url = urlparse(url)
        if "youtube.com" not in parsed_url.netloc:
            return False
        segments = [s for s in parsed_url.path.split("/") if s]
        if not segments:
            return False
        return segments[0].startswith("@") or segments[0].lower() in {"user", "channel", "c"}
    except Exception:
        return False


def classify_url(url: str) -> tuple:
    """回傳 (類型, 要交給 yt-dlp 的網址)。

    順序很重要：watch?v=...&list=... 仍視為單一影片，只下載指定那部。
    其他網站無法從網址判斷是影片還是清單：先當成影片，讀取資訊後再決定（info.fetch_info）。
    """
    url = url.strip()
    if not is_youtube_url(url):
        return KIND_VIDEO, url
    if is_youtube_channel_url(url):
        return KIND_CHANNEL, url
    if is_single_video_url(url):
        return KIND_VIDEO, remove_playlist_parameters(url)
    if is_playlist_url(url):
        return KIND_PLAYLIST, url
    return KIND_VIDEO, url


# --- 下載工作 ---

STATUS_SUCCESS = "success"
STATUS_PARTIAL = "partial"      # 清單/頻道中有部分影片失敗
STATUS_CANCELLED = "cancelled"
STATUS_PAUSED = "paused"        # 暫停：保留 .part，之後可從中斷處繼續
STATUS_FAILED = "failed"

SITE_FRAGMENTS = 8              # YouTube 以外的網站：同時下載幾個片段

SUBTITLE_LANGS = "zh-Hant,zh-TW,zh-HK,zh-Hans,zh-CN,zh,en"


@dataclass
class DownloadRequest:
    url: str
    media: str                      # "mp4" 或 "mp3"
    folder: str
    video_format: str = config.VIDEO_QUALITY_FORMATS["最高畫質"]
    ffmpeg_path: str = config.FFMPEG_PATH
    use_oauth: bool = False
    subtitles: bool = False         # 下載中文/英文字幕（僅 mp4）
    title: str = ""                 # 預覽取得的標題，顯示用
    kind: str = ""                  # 空字串 = 自動判斷
    # --- YouTube 以外的網站（讀取資訊後才知道，見 info.fetch_info）---
    resolved: bool = False          # 已經知道是影片還是清單
    media_url: str = ""             # 從網頁原始碼找到的影音網址；空字串 = 直接把 url 交給 yt-dlp
    referer: str = ""               # 下載 media_url 時要帶的來源網頁

    def __post_init__(self):
        if not self.kind:
            self.kind, self.url = classify_url(self.url)

    @property
    def is_youtube(self) -> bool:
        return is_youtube_url(self.url)

    def apply_info(self, info):
        """套用 info.fetch_info 的結果。"""
        self.kind, self.media_url, self.referer = info.kind, info.media_url, info.referer
        self.title = self.title or info.title
        self.resolved = True


@dataclass
class Progress:
    percent: float = 0.0
    filename: str = ""
    eta: object = None              # 秒數，未知時為 None
    speed: object = None            # bytes/s，未知時為 None
    item_index: int = 0             # 清單/頻道：目前第幾部（從 1 開始）
    item_count: int = 0             # 清單/頻道：總共幾部
    stage: str = "解析中"           # 解析中 / 下載中 / 合併中 / 轉檔中


@dataclass
class DownloadResult:
    status: str
    request: DownloadRequest
    errors: list = field(default_factory=list)
    completed: int = 0              # 成功完成的檔案數
    skipped: int = 0                # 已下載過而略過的數量
    files: list = field(default_factory=list)   # 實際產生（或已存在）的檔案
    warnings: list = field(default_factory=list)

    @property
    def message(self) -> str:
        return self.errors[-1] if self.errors else ""


class DownloadCancelled(Exception):
    """使用者取消下載。"""


def _safe_name(title: str, max_bytes: int = 120) -> str:
    """標題 → 可以當檔名的文字（用在輸出樣板裡，所以 % 要寫成 %%）。"""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title)
    name = name.encode("utf-8")[:max_bytes].decode("utf-8", "ignore").strip(" .")
    return name.replace("%", "%%")


def _site_output(request: DownloadRequest) -> str:
    """其他網站的檔名：標題常常重複或很長（例如貼文），所以限制長度並加上影片 ID。"""
    if request.media_url:
        # 從網頁找到的影音網址，yt-dlp 只知道檔名（index、master…），改用網頁標題
        name = _safe_name(request.title) or "%(title).120B"
        digest = hashlib.sha1(request.url.encode("utf-8")).hexdigest()[:8]
        return os.path.join(request.folder, f"{name} [{digest}].%(ext)s")
    name = "%(title,id).120B [%(id).60B].%(ext)s"
    if request.kind == KIND_PLAYLIST:
        return os.path.join(request.folder, "%(playlist_title,playlist_id,playlist|清單).100B", name)
    return os.path.join(request.folder, name)


def build_command(request: DownloadRequest) -> list:
    """依下載請求組出 yt-dlp 指令（不含網址）。"""
    command = [
        config.YT_DLP_PATH,
        # 輸出改為 UTF-8；否則中文 Windows 會用 Big5 輸出，中文檔名讀進來變亂碼
        "--encoding", "utf-8",
        "--newline",
        "--progress",
        "--progress-template", "download:%(progress)j",
        "--ffmpeg-location", request.ffmpeg_path,
    ] + js_runtime_args()

    if not request.is_youtube:
        output = _site_output(request)
        command += ["--concurrent-fragments", str(SITE_FRAGMENTS)]      # m3u8 切成很多小片段，一次抓多個才快
        if request.kind == KIND_VIDEO:
            command.append("--no-playlist")
        if request.referer:
            command += ["--referer", request.referer]
    elif request.kind == KIND_PLAYLIST:
        output = os.path.join(request.folder, "%(playlist)s", "%(title)s.%(ext)s")
    elif request.kind == KIND_CHANNEL:
        output = os.path.join(request.folder, "%(uploader)s", "%(title)s.%(ext)s")
        command += ["--download-archive", os.path.join(request.folder, "downloaded_archive.txt")]
    else:
        output = os.path.join(request.folder, "%(title)s.%(ext)s")
    command += ["--output", output]

    # 清單/頻道遇到單部失敗（私人、已刪除）時繼續下載其他影片
    if request.kind in (KIND_PLAYLIST, KIND_CHANNEL):
        command.append("--ignore-errors")

    if request.media == "mp3":
        command += [
            "--format", config.AUDIO_FORMAT,
            "--extract-audio", "--audio-format", "mp3", "--audio-quality", "192",
        ]
    else:
        command += [
            "--format", request.video_format, "--merge-output-format", "mp4",
            # 同畫質、同幀率時優先 H.264 + AAC：Windows 內建播放器、舊電腦與手機都能播。
            # 1440p 以上 YouTube 只提供 VP9/AV1，仍會選最高畫質。
            "--format-sort", "res,fps,vcodec:h264,acodec:aac",
        ]
        if request.subtitles:
            command += ["--write-subs", "--sub-langs", SUBTITLE_LANGS,
                        "--convert-subs", "srt", "--embed-subs"]

    return command


class CookieCopy:
    """有效的 cookie.txt → 複製一份暫存檔給 yt-dlp 使用（年齡限制、會員影片）。

    yt-dlp 結束時會把 cookie 寫回檔案；同時有多個下載或預覽時，
    直接共用 cookie.txt 可能互相覆蓋而損毀，所以每個 yt-dlp 各用一份副本，
    原本的 cookie.txt 永遠不會被修改。用完自動刪除。
    """

    def __enter__(self):
        self.path = None
        source = config.cookie_file()
        if source:
            handle, self.path = tempfile.mkstemp(prefix="downloader_cookie_", suffix=".txt")
            os.close(handle)
            shutil.copyfile(source, self.path)
        return self

    @property
    def args(self) -> list:
        return ["--cookies", self.path] if self.path else []

    def __exit__(self, *exc):
        if self.path:
            try:
                os.remove(self.path)
            except OSError:
                pass
        return False


_ITEM_RE = re.compile(r"Downloading (?:item|video) (\d+) of (\d+)")
_DESTINATION_RE = re.compile(r"\[download\] Destination: (.+)$")
_MERGE_RE = re.compile(r'\[Merger\] Merging formats into "(.+)"')
_AUDIO_RE = re.compile(r"\[ExtractAudio\] Destination: (.+)$")
_ALREADY_RE = re.compile(r"has already been (?:downloaded|recorded in the archive)")
_ALREADY_PATH_RE = re.compile(r"\[download\] (.+) has already been downloaded")
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)%")
# 中間檔的格式代號：YouTube 是 .f137；其他網站像 .fhls-1080p，只有接在「[影片ID]」後面才算（標題本身可能有 .f…）
_FORMAT_ID_RE = re.compile(r"(?:\.f\d+|(?<=\])\.f[^\\/\]]+?)(?=\.[^.]+$)")


class DownloadJob:
    """一個下載工作。start() 在背景執行緒執行，cancel() 可隨時中止。

    on_progress(Progress) 與 on_done(DownloadResult) 都在背景執行緒被呼叫，
    介面層需自行用 root.after 交回主執行緒。
    """

    UI_UPDATE_INTERVAL = 0.15   # 秒；避免每一行輸出都刷新介面

    def __init__(self, request: DownloadRequest, on_progress=None, on_done=None):
        self.request = request
        self.on_progress = on_progress or (lambda progress: None)
        self.on_done = on_done or (lambda result: None)
        self.progress = Progress()
        self._cancel_event = threading.Event()
        self._process = None
        self._thread = None
        self._last_ui_update = 0.0
        self._last_logged_percent = -25.0
        self._finished_stems = set()
        self._partial_files = set()     # 下載中的 .part 檔，取消時刪除
        self._output_paths = []         # 可能的成品路徑，結束時只留下實際存在的
        self._pause_requested = False

    # --- 對外介面 ---

    def start(self):
        self._thread = threading.Thread(target=self._run, name="DownloadJob", daemon=True)
        self._thread.start()

    def cancel(self):
        if self._cancel_event.is_set():
            return
        log("使用者取消下載")
        self._cancel_event.set()
        self._kill_process()

    def pause(self):
        """停止下載但保留 .part 檔；之後用同一個 request 建立新工作即可續傳。"""
        if self._cancel_event.is_set():
            return
        log("使用者暫停下載")
        self._pause_requested = True
        self._cancel_event.set()
        self._kill_process()

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def raise_if_cancelled(self):
        if self.cancelled:
            raise DownloadCancelled()

    def report(self, force=False, **changes):
        """更新進度並（節流後）通知介面。OAuth 模式也透過這裡回報。"""
        for key, value in changes.items():
            setattr(self.progress, key, value)
        now = time.monotonic()
        if force or now - self._last_ui_update >= self.UI_UPDATE_INTERVAL:
            self._last_ui_update = now
            snapshot = Progress(**vars(self.progress))
            try:
                self.on_progress(snapshot)
            except Exception as error:
                log(f"進度回呼發生錯誤: {error}")

    # --- 內部流程 ---

    def _run(self):
        request = self.request
        log(f"開始下載：類型={request.kind}，格式={request.media}，"
            f"模式={'OAuth2' if request.use_oauth else 'yt-dlp'}，網址={request.url}")
        try:
            os.makedirs(request.folder, exist_ok=True)
            self._resolve_site(request)
            if request.use_oauth and request.is_youtube:
                from . import oauth
                result = oauth.run_job(self)
            else:
                result = self._run_yt_dlp()
        except DownloadCancelled:
            result = DownloadResult(STATUS_CANCELLED, request)
        except Exception as error:
            log(f"下載失敗: {error}")
            result = DownloadResult(STATUS_FAILED, request, errors=[str(error)])

        if self._pause_requested:
            result.status = STATUS_PAUSED
        elif self.cancelled:
            result.status = STATUS_CANCELLED
        if result.status == STATUS_FAILED and not request.is_youtube:
            request.resolved, request.media_url = False, ""      # 影音網址可能過期了：重試時重新找
        log(f"下載結束：狀態={result.status}，完成={result.completed}，略過={result.skipped}，錯誤={len(result.errors)}")
        try:
            self.on_done(result)
        except Exception as error:
            log(f"完成回呼發生錯誤: {error}")

    def _resolve_site(self, request):
        """其他網站：還沒讀過資訊（預覽完成前就按下載、從紀錄重新下載）時，先讀取再下載。"""
        if request.resolved or request.is_youtube:
            return
        from . import info
        self.raise_if_cancelled()
        self.report(force=True, stage="解析中")

        def register(process):
            self._process = process
            if self.cancelled:
                self._kill_process()
        try:
            request.apply_info(info.fetch_info(request.url, on_process=register))
        except info.InfoError:
            self.raise_if_cancelled()
            raise
        finally:
            self._process = None
        self.raise_if_cancelled()

    def _run_yt_dlp(self) -> DownloadResult:
        request = self.request
        if not os.path.isfile(config.YT_DLP_PATH):
            raise FileNotFoundError(f"找不到 yt-dlp.exe：{config.YT_DLP_PATH}")
        if not os.path.isfile(request.ffmpeg_path):
            raise FileNotFoundError(f"找不到 FFmpeg：{request.ffmpeg_path}")

        result = self._run_yt_dlp_once(request)
        # 字幕下載常被 YouTube 限制（HTTP 429）；字幕失敗時改成不下載字幕再試一次
        if (result.status == STATUS_FAILED and request.subtitles and not self.cancelled
                and any("subtitle" in error.lower() for error in result.errors)):
            log("字幕下載失敗，改為不下載字幕重新嘗試")
            from dataclasses import replace
            retry = self._run_yt_dlp_once(replace(request, subtitles=False))
            retry.request = request
            retry.warnings.append("字幕下載失敗，已改為只下載影片")
            result = retry
        return result

    def _run_yt_dlp_once(self, request) -> DownloadResult:
        with CookieCopy() as cookies:
            return self._run_command(request, build_command(request) + cookies.args + [request.media_url or request.url])

    def _run_command(self, request, command) -> DownloadResult:
        log(f"yt-dlp 指令：{' '.join(command[1:])}")  # 只含 cookie 檔路徑，不含內容
        env = dict(os.environ, PYTHONIOENCODING="utf-8")

        self.raise_if_cancelled()
        self._process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace",
            creationflags=_CREATE_NO_WINDOW, env=env,
        )
        # 啟動與取消可能同時發生：程序已建立但 cancel() 當時還拿不到它
        if self.cancelled:
            self._kill_process()

        result = DownloadResult(STATUS_SUCCESS, request)
        self.report(force=True, stage="解析中")
        for line in self._process.stdout:
            self._handle_line(line.rstrip("\r\n"), result)
        return_code = self._process.wait()
        self._process = None

        result.files = self._existing_outputs()
        if self._pause_requested:
            result.status = STATUS_PAUSED
        elif self.cancelled:
            result.status = STATUS_CANCELLED
            self._remove_partial_files()
        elif return_code == 0:
            result.status = STATUS_SUCCESS
        elif result.errors and (result.completed or result.skipped):
            result.status = STATUS_PARTIAL
        else:
            result.status = STATUS_FAILED
            if not result.errors:
                result.errors.append(f"yt-dlp 結束代碼 {return_code}")
        return result

    def _handle_line(self, line: str, result: DownloadResult):
        if not line:
            return

        payload = line[len("download:"):] if line.startswith("download:") else line
        if payload.startswith("{"):
            try:
                data = json.loads(payload)
            except ValueError:
                data = None
            if isinstance(data, dict):
                self._handle_progress_json(data, result)
                return

        if line.startswith("ERROR:"):
            message = line[len("ERROR:"):].strip()
            result.errors.append(message)
            log(f"yt-dlp 錯誤：{message}")
            return
        if line.startswith("WARNING:"):
            log(f"yt-dlp 警告：{line[len('WARNING:'):].strip()}")
            return

        match = _ITEM_RE.search(line)
        if match:
            self.report(force=True, item_index=int(match.group(1)), item_count=int(match.group(2)),
                        percent=0.0, eta=None, speed=None, stage="解析中")
            return
        match = _DESTINATION_RE.search(line)
        if match:
            self._output_paths.append(match.group(1))
            self._last_logged_percent = -25.0
            self.report(force=True, filename=os.path.basename(match.group(1)), stage="下載中")
            return
        match = _MERGE_RE.search(line)
        if match:
            self._output_paths.append(match.group(1))
            self._mark_finished(match.group(1), result)
            self.report(force=True, percent=100.0, filename=os.path.basename(match.group(1)), stage="合併中")
            return
        match = _AUDIO_RE.search(line)
        if match:
            self._output_paths.append(match.group(1))
            self._mark_finished(match.group(1), result)
            self.report(force=True, percent=100.0, filename=os.path.basename(match.group(1)), stage="轉檔中")
            return
        if _ALREADY_RE.search(line):
            result.skipped += 1
            match = _ALREADY_PATH_RE.search(line)
            if match:
                self._output_paths.append(match.group(1))
            return

    def _existing_outputs(self) -> list:
        """實際存在的成品檔案（排除 .part 與 .f137 之類的中間檔）。"""
        files = []
        for path in self._output_paths:
            if path.endswith((".part", ".ytdl")) or _FORMAT_ID_RE.search(os.path.basename(path)):
                continue
            if os.path.isfile(path) and path not in files:
                files.append(path)
        return files

    def _mark_finished(self, path: str, result: DownloadResult):
        """影片與音訊分開下載時會各完成一次；以去掉 .f137 等格式代號的檔名計數。"""
        stem = os.path.splitext(_FORMAT_ID_RE.sub("", os.path.basename(str(path))))[0]
        self._finished_stems.add(stem)
        result.completed = len(self._finished_stems)

    def _handle_progress_json(self, data: dict, result: DownloadResult):
        status = data.get("status")
        tmpfilename = data.get("tmpfilename")
        if tmpfilename and status == "downloading":
            self._partial_files.add(str(tmpfilename))
        filename = data.get("filename") or tmpfilename or ""
        if filename:
            filename = os.path.basename(str(filename))

        if status == "finished":
            if filename:
                self._mark_finished(filename, result)
            self.report(force=True, percent=100.0, eta=0, filename=filename or self.progress.filename)
            return
        if status != "downloading":
            return

        downloaded = data.get("downloaded_bytes") or 0
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        if total:
            percent = downloaded * 100.0 / total
        else:
            match = _PERCENT_RE.search(str(data.get("_percent_str", "")))
            percent = float(match.group(1)) if match else 0.0
        percent = max(0.0, min(percent, 100.0))

        if percent >= self._last_logged_percent + 25:
            self._last_logged_percent = percent
            log(f"進度 {percent:.0f}%：{filename or self.progress.filename}")

        self.report(percent=percent, eta=data.get("eta"), speed=data.get("speed"),
                    filename=filename or self.progress.filename, stage="下載中")

    def discard_partial_files(self):
        """暫停後又取消時，由佇列呼叫以刪除 .part。"""
        self._remove_partial_files()

    def _remove_partial_files(self):
        for attempt in range(10):
            locked = []
            for path in self._partial_files:
                # .part-Frag12：多片段同時下載時的暫存；.ytdl 的檔名不含 .part
                for candidate in {path, path + ".ytdl", path.removesuffix(".part") + ".ytdl",
                                  *glob.glob(glob.escape(path) + "-Frag*")}:
                    if not candidate.endswith((".part", ".ytdl")) and ".part-Frag" not in candidate:
                        continue
                    if os.path.exists(candidate):
                        try:
                            os.remove(candidate)
                            if ".part-Frag" not in candidate:
                                log(f"已刪除未完成的檔案：{os.path.basename(candidate)}")
                        except OSError as error:
                            locked.append((candidate, error))
            if not locked:
                return
            time.sleep(0.2)         # 剛結束的 yt-dlp 可能還佔用檔案，稍等再刪
        for candidate, error in locked:
            log(f"無法刪除未完成的檔案 {candidate}: {error}")

    def _kill_process(self):
        process = self._process
        if process is None or process.poll() is not None:
            return
        # yt-dlp 會再啟動 ffmpeg，必須連同子程序一起結束
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True, creationflags=_CREATE_NO_WINDOW, timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            try:
                process.kill()
            except OSError:
                pass


# --- 顯示用的格式化工具 ---

def format_eta(eta_seconds) -> str:
    if eta_seconds is None:
        return "計算中…"
    try:
        eta_seconds = max(0, int(float(eta_seconds)))
    except (TypeError, ValueError):
        return "計算中…"
    hours, remainder = divmod(eta_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}小時{minutes}分{seconds}秒"
    if minutes:
        return f"{minutes}分{seconds}秒"
    return f"{seconds}秒"


def format_speed(speed) -> str:
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        return ""
    for unit in ("B/s", "KB/s", "MB/s", "GB/s"):
        if speed < 1024 or unit == "GB/s":
            return f"{speed:.1f} {unit}" if unit != "B/s" else f"{speed:.0f} {unit}"
        speed /= 1024
    return ""
