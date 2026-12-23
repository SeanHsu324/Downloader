'''下載前預覽：用 yt-dlp -J 取得標題、頻道、長度、縮圖與可用畫質；yt-dlp 不認得的網頁改為掃描原始碼。'''

import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from . import config
from .download import KIND_PLAYLIST, KIND_VIDEO, CookieCopy, classify_url, is_youtube_url, js_runtime_args, log

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INFO_TIMEOUT = 60   # 秒
SITE_PLAYLIST_PREVIEW = 100     # 其他網站的清單預覽最多讀幾部（使用者頁面可能上千部）
SCAN_TRIES = 4                  # 掃描網頁找到的影音網址最多試幾個
SCAN_TIMEOUT = 30
SCAN_TOTAL = 60                 # 整個掃描過程最多花多久（秒）


@dataclass
class VideoInfo:
    url: str
    kind: str
    title: str = ""
    uploader: str = ""
    duration: object = None          # 秒；清單/頻道為 None
    thumbnail: str = ""              # 縮圖網址
    entry_count: object = None       # 清單/頻道的影片數
    heights: list = field(default_factory=list)   # 可用的畫質高度（由低到高）
    site: str = ""                   # 網站名稱（YouTube 以外）
    is_live: bool = False
    media_url: str = ""              # 從網頁原始碼找到的影音網址
    referer: str = ""                # 下載 media_url 時要帶的來源網頁


class InfoError(Exception):
    pass


def _best_thumbnail(data: dict) -> str:
    thumbnails = [t for t in (data.get("thumbnails") or []) if t.get("url")]
    # 選寬度 300~700 之間最大的一張，太大的圖下載慢、太小的模糊
    sized = [t for t in thumbnails if t.get("width") and t["width"] <= 700]
    if sized:
        return max(sized, key=lambda t: t["width"])["url"]
    if data.get("thumbnail"):
        return data["thumbnail"]
    if thumbnails:
        return thumbnails[-1]["url"]
    entries = data.get("entries") or []
    for entry in entries:
        if isinstance(entry, dict):
            url = _best_thumbnail(entry)
            if url:
                return url
    return ""


def _run_json(arguments: list, timeout=INFO_TIMEOUT, on_process=None) -> dict:
    """執行 yt-dlp -J 並回傳解析好的 JSON；失敗時拋出 InfoError。

    on_process(process)：啟動後呼叫，讓下載工作可以在讀取途中取消。
    """
    if not os.path.isfile(config.YT_DLP_PATH):
        raise InfoError("下載工具尚未安裝完成")
    command = [config.YT_DLP_PATH]
    options = ["--encoding", "utf-8", "-J", "--no-warnings"] + js_runtime_args()
    try:
        with CookieCopy() as cookies:
            process = subprocess.Popen(
                command + cookies.args + options + arguments,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", creationflags=_CREATE_NO_WINDOW,
                env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            )
            if on_process:
                on_process(process)
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise InfoError("讀取影片資訊逾時")
    except OSError as error:
        raise InfoError(str(error))

    if process.returncode != 0 or not stdout.strip():
        lines = [l for l in (stderr or "").splitlines() if l.startswith("ERROR:")]
        message = lines[-1][len("ERROR:"):].strip() if lines else "無法讀取影片資訊"
        raise InfoError(message)
    try:
        data = json.loads(stdout)
    except ValueError:
        raise InfoError("影片資訊格式錯誤")
    if not isinstance(data, dict):
        raise InfoError("無法讀取影片資訊")
    return data


def _heights(data: dict) -> list:
    return sorted({f["height"] for f in data.get("formats") or [] if f.get("height") and f.get("vcodec") != "none"})


def fetch_info(url: str, on_process=None) -> VideoInfo:
    """同步執行（請在背景執行緒呼叫）。失敗時拋出 InfoError。"""
    try:
        if is_youtube_url(url):
            return _fetch_youtube(url, on_process)
        return _fetch_site(url.strip(), on_process)
    except InfoError as error:
        log(f"讀取影片資訊失敗：{error}")
        raise


def _fetch_youtube(url: str, on_process=None) -> VideoInfo:
    kind, url = classify_url(url)
    if kind == KIND_VIDEO:
        arguments = ["--no-playlist"]
    elif kind == KIND_PLAYLIST:
        arguments = ["--flat-playlist"]
    else:
        # 頻道影片可能上千部，只取頻道資訊
        arguments = ["--flat-playlist", "--playlist-items", "0"]
    data = _run_json(arguments + [url], on_process=on_process)

    info = VideoInfo(
        url=url,
        kind=kind,
        title=data.get("title") or "",
        uploader=data.get("uploader") or data.get("channel") or "",
        duration=data.get("duration") if kind == KIND_VIDEO else None,
        thumbnail=_best_thumbnail(data),
    )
    if kind == KIND_VIDEO:
        info.heights = _heights(data)
    else:
        info.entry_count = data.get("playlist_count") or (
            len(data["entries"]) if kind == KIND_PLAYLIST and data.get("entries") else None)
    return info


# --- YouTube 以外的網站 ---

# 失敗原因是這些時，換別的方式讀取也不會有結果：保留原本的說明
_FINAL_ERRORS = ("log in", "logged-in", "logged in", "login", "--cookies", "authentication", "registered users",
                 "sign in", "private", "drm protect", "members only", "subscribers", "removed", "deleted",
                 "geo-restricted", "geo restricted", "not available in your", "逾時", "尚未安裝")


def _is_final(message: str) -> bool:
    lower = message.lower()
    if "[generic]" in lower or "unsupported url" in lower:      # yt-dlp 沒有這個網站的專用解析
        return False
    return any(reason in lower for reason in _FINAL_ERRORS)


def _fetch_site(url: str, on_process=None) -> VideoInfo:
    """先交給 yt-dlp（支援上千個網站）；它不認得或讀不到的網頁，再從原始碼找影音網址。"""
    try:
        data = _run_json(["--flat-playlist", "--no-playlist", "--playlist-end", str(SITE_PLAYLIST_PREVIEW), url],
                         on_process=on_process)
        if data.get("_type") != "playlist" or data.get("entries"):
            return _site_info(url, data)
        error = InfoError("這個網頁裡找不到影片")
    except InfoError as failure:
        if _is_final(str(failure)):
            raise
        error = failure

    info = _scan_site(url, on_process)
    if info is None:
        raise error
    return info


def _site_info(url: str, data: dict) -> VideoInfo:
    entries = [e for e in data.get("entries") or [] if isinstance(e, dict)]
    is_playlist = data.get("_type") == "playlist"
    if is_playlist and len(entries) == 1 and (data.get("playlist_count") or 1) == 1:
        # 網頁裡只有一部影片（新聞網站常見）：當成單一影片，不另外建立清單資料夾
        is_playlist = False
        data = {**entries[0], **{key: value for key, value in data.items() if value and key != "entries"}}
    info = VideoInfo(
        url=url,
        kind=KIND_PLAYLIST if is_playlist else KIND_VIDEO,
        title=data.get("title") or "",
        uploader=data.get("uploader") or data.get("channel") or data.get("artist") or "",
        thumbnail=_best_thumbnail(data),
        site=(urlsplit(url).hostname or "").removeprefix("www."),
        is_live=bool(data.get("is_live")),
    )
    if is_playlist:
        count = data.get("playlist_count") or len(entries)
        info.entry_count = count if count < SITE_PLAYLIST_PREVIEW or data.get("playlist_count") else None
    else:
        info.duration = data.get("duration")
        info.heights = _heights(data)
    return info


def _scan_site(url: str, on_process=None):
    """掃描網頁原始碼，再掃描嵌入的播放器（iframe）；第一個 yt-dlp 讀得到的就是結果，都不行時回傳 None。"""
    from . import page_scan
    try:
        page = page_scan.scan_page(url)
    except Exception as error:
        log(f"掃描網頁失敗：{error}")
        return None
    log(f"掃描網頁：找到 {len(page.media)} 個影音網址、{len(page.frames)} 個嵌入的播放器")

    tried = set()
    deadline = time.monotonic() + SCAN_TOTAL

    def attempt(media, referer):
        """嘗試一個影音網址或播放器網頁；可以用時回傳 VideoInfo。"""
        if (media, referer) in tried or time.monotonic() > deadline:
            return None
        tried.add((media, referer))
        try:
            data = _run_json(["--no-playlist", "--flat-playlist"] + (["--referer", referer] if referer else [])
                             + [media], SCAN_TIMEOUT, on_process)
        except InfoError as error:
            log(f"影音網址無法使用：{error}")
            return None
        if data.get("_type") == "playlist":
            return None
        info = _site_info(url, data)
        info.title = page.title or info.title
        info.thumbnail = page.thumbnail or info.thumbnail
        info.media_url, info.referer = media, referer
        return info

    for media in page.media[:SCAN_TRIES]:
        info = attempt(media, page.url)
        if info:
            return info
    for frame in page.frames:
        try:
            player = page_scan.scan_page(frame, referer=page.url)
        except Exception as error:
            log(f"掃描嵌入的播放器失敗：{error}")
            player = None
        # 播放器網頁裡有影音網址就用它；沒有時整個播放器網址交給 yt-dlp（可能是它認得的網站），
        # 帶來源網頁讀不到時，再像直接打開播放器那樣試一次
        for media, referer in ([(m, player.url) for m in player.media[:SCAN_TRIES]] if player else []) \
                + [(frame, page.url), (frame, "")]:
            info = attempt(media, referer)
            if info:
                return info
    return None


def format_duration(seconds) -> str:
    try:
        seconds = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
