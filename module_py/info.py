'''下載前預覽：用 yt-dlp -J 取得標題、頻道、長度、縮圖與可用畫質。'''

import json
import os
import subprocess
from dataclasses import dataclass, field

from . import config
from .download import KIND_CHANNEL, KIND_PLAYLIST, KIND_VIDEO, CookieCopy, classify_url, js_runtime_args, log

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INFO_TIMEOUT = 60   # 秒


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


def fetch_info(url: str) -> VideoInfo:
    """同步執行（請在背景執行緒呼叫）。失敗時拋出 InfoError。"""
    kind, url = classify_url(url)
    if not os.path.isfile(config.YT_DLP_PATH):
        raise InfoError("下載工具尚未安裝完成")

    command = [config.YT_DLP_PATH, "--encoding", "utf-8", "-J", "--no-warnings"] + js_runtime_args()
    if kind == KIND_VIDEO:
        command.append("--no-playlist")
    elif kind == KIND_PLAYLIST:
        command.append("--flat-playlist")
    else:
        # 頻道影片可能上千部，只取頻道資訊
        command += ["--flat-playlist", "--playlist-items", "0"]
    command.append(url)

    try:
        with CookieCopy() as cookies:
            completed = subprocess.run(
                command[:1] + cookies.args + command[1:],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=INFO_TIMEOUT, creationflags=_CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            )
    except subprocess.TimeoutExpired:
        raise InfoError("讀取影片資訊逾時")
    except OSError as error:
        raise InfoError(str(error))

    if completed.returncode != 0 or not completed.stdout.strip():
        lines = [l for l in (completed.stderr or "").splitlines() if l.startswith("ERROR:")]
        message = lines[-1][len("ERROR:"):].strip() if lines else "無法讀取影片資訊"
        log(f"預覽失敗：{message}")
        raise InfoError(message)

    try:
        data = json.loads(completed.stdout)
    except ValueError:
        raise InfoError("影片資訊格式錯誤")

    info = VideoInfo(
        url=url,
        kind=kind,
        title=data.get("title") or "",
        uploader=data.get("uploader") or data.get("channel") or "",
        duration=data.get("duration") if kind == KIND_VIDEO else None,
        thumbnail=_best_thumbnail(data),
    )
    if kind == KIND_VIDEO:
        info.heights = sorted({f["height"] for f in data.get("formats") or []
                               if f.get("height") and f.get("vcodec") not in (None, "none")})
    else:
        info.entry_count = data.get("playlist_count") or (
            len(data["entries"]) if kind == KIND_PLAYLIST and data.get("entries") else None)
    return info


def format_duration(seconds) -> str:
    try:
        seconds = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
