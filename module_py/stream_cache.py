'''直接播放（網址）的聲音緩存（不含介面）。

播放網址時用 yt-dlp 把聲音存到緩存資料夾，存到一小段就開始播放（邊存邊播）；下一首也是網址時預先存好。
同一首在緩存期間重複播放（例如開啟循環）不會再向網站要資料，避免存取太頻繁被擋。
緩存放在暫存資料夾，關閉程式時清除；開著程式時，太久沒播放的檔案也會清掉。
    %TEMP%/Downloader/stream_cache/<編號>.<副檔名>
    %TEMP%/Downloader/stream_cache/index.json   {網址: {"file", "used"}}
'''

import glob
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit

from . import config

try:
    from .log import logger
except ImportError:
    logger = None

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CACHE_DIR = os.path.join(tempfile.gettempdir(), "Downloader", "stream_cache")
MAX_IDLE_S = 2 * 60 * 60        # 超過 2 小時沒播放的緩存刪除
FETCH_TIMEOUT = 600
AUDIO_FORMAT = "bestaudio[abr<=170]/bestaudio/best"      # 約 128~160 kbps，檔案小、存得快
PARTIAL_BYTES = 256 * 1024                                # 存到這麼多就可以開始播放
_RUNNING = set()                                          # 執行中的 yt-dlp（關閉程式時結束）
_RUNNING_LOCK = threading.Lock()
INFO_TIMEOUT = 60
MAX_PLAYLIST_ITEMS = 200


def stream_cache_set_logger(log_instance):
    global logger
    logger = log_instance


def log(message):
    message_text = f"[stream] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


def is_url(path):
    return isinstance(path, str) and path.startswith(("http://", "https://"))


def _yt_dlp_base():
    command = [config.YT_DLP_PATH, "--encoding", "utf-8", "--no-warnings"]
    try:
        from . import download
        command += download.js_runtime_args()
    except Exception:
        pass
    return command


def _run(command, timeout):
    """執行 yt-dlp（使用 cookie 副本）；回傳 stdout，失敗時丟出 RuntimeError。"""
    cookie_copy = None
    source = config.cookie_file()
    if source:
        handle, cookie_copy = tempfile.mkstemp(prefix="downloader_cookie_", suffix=".txt")
        os.close(handle)
        shutil.copyfile(source, cookie_copy)
        command = command[:1] + ["--cookies", cookie_copy] + command[1:]
    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
        creationflags=_CREATE_NO_WINDOW, stdin=subprocess.DEVNULL, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    with _RUNNING_LOCK:
        _RUNNING.add(process)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise RuntimeError("連線逾時")
    finally:
        with _RUNNING_LOCK:
            _RUNNING.discard(process)
        if cookie_copy:
            try:
                os.remove(cookie_copy)
            except OSError:
                pass
    if process.returncode != 0:
        errors = [line for line in (stderr or "").splitlines() if line.startswith("ERROR:")]
        raise RuntimeError(errors[-1][6:].strip() if errors else "無法取得聲音")
    return stdout


def stop_all():
    """結束所有執行中的 yt-dlp（關閉程式時）。"""
    with _RUNNING_LOCK:
        running = list(_RUNNING)
    for process in running:
        try:
            process.kill()
            process.wait(timeout=5)
        except Exception:
            pass


def _title_from_url(url):
    """有些網站的清單不附標題：用網址最後一段代替（world-on-fire → world on fire）。"""
    parts = urlsplit(url)
    if "youtube" in parts.netloc or "youtu.be" in parts.netloc:
        return ""
    return unquote(parts.path.rstrip("/").rpartition("/")[2]).replace("-", " ").replace("_", " ").strip()


def resolve(url):
    """讀取網址的資訊（不下載）：[{"url", "title", "artist", "duration"}]。播放清單會展開成多首。"""
    from . import download
    kind, clean = download.classify_url(url)
    command = _yt_dlp_base() + ["-J"]
    if not download.is_youtube_url(clean):          # 其他網站：從網址看不出是不是清單
        command += ["--no-playlist", "--flat-playlist", "--playlist-end", str(MAX_PLAYLIST_ITEMS)]
    else:
        command += ["--flat-playlist", "--playlist-end", str(MAX_PLAYLIST_ITEMS)] if kind != download.KIND_VIDEO \
            else ["--no-playlist"]
    data = json.loads(_run(command + [clean], INFO_TIMEOUT))
    entries = data.get("entries")
    if entries is None:
        entries, base = [data], clean
    else:
        base = None
    result = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        item_url = base or entry.get("webpage_url") or entry.get("url") or ""
        if entry.get("id") and "youtube" in (entry.get("ie_key") or entry.get("extractor") or "youtube").lower():
            item_url = item_url if item_url.startswith("http") else f"https://www.youtube.com/watch?v={entry['id']}"
        if not is_url(item_url):
            continue
        result.append({"url": item_url, "title": entry.get("title") or _title_from_url(item_url),
                       "artist": entry.get("uploader") or entry.get("channel") or "",
                       "duration": float(entry.get("duration") or 0.0)})
    return result


def audio_url(url):
    """單一影片的音訊串流網址（給 FFmpeg 直接播放，例如 DC 音樂機器人）。"""
    stdout = _run(_yt_dlp_base() + ["-f", "bestaudio/best", "-g", "--no-playlist", url], INFO_TIMEOUT)
    lines = [line.strip() for line in stdout.splitlines() if line.strip().startswith("http")]
    if not lines:
        raise RuntimeError("無法取得聲音")
    return lines[0]


def open_audio(url):
    """讓 yt-dlp 下載音訊並從 stdout 輸出（給 FFmpeg 從管線讀取，例如 DC 音樂機器人）。

    不能只用 -g 取得網址再交給 FFmpeg：YouTube 有些串流要 yt-dlp 的標頭與驗證，FFmpeg 直接讀會 403。
    回傳 (process, errors, cleanup)：errors 是 yt-dlp 最後幾行錯誤訊息，cleanup() 結束程序並刪除 cookie 副本。
    """
    import collections
    command = _yt_dlp_base() + ["-f", "bestaudio/best", "--no-playlist", "--no-progress", "--no-part",
                                "--ffmpeg-location", os.path.dirname(config.FFMPEG_PATH), "-o", "-", url]
    cookie_copy = None
    source = config.cookie_file()
    if source:
        handle, cookie_copy = tempfile.mkstemp(prefix="downloader_cookie_", suffix=".txt")
        os.close(handle)
        shutil.copyfile(source, cookie_copy)
        command = command[:1] + ["--cookies", cookie_copy] + command[1:]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                               creationflags=_CREATE_NO_WINDOW, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    with _RUNNING_LOCK:
        _RUNNING.add(process)
    errors = collections.deque(maxlen=5)

    def read_errors():
        for raw in process.stderr:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("ERROR:"):
                errors.append(line[6:].strip())
    threading.Thread(target=read_errors, daemon=True).start()

    def cleanup():
        try:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
        except Exception:
            pass
        with _RUNNING_LOCK:
            _RUNNING.discard(process)
        if cookie_copy:
            try:
                os.remove(cookie_copy)
            except OSError:
                pass
    return process, errors, cleanup


def search(query, count=1):
    """用關鍵字搜尋 YouTube：[{"url", "title", "artist", "duration"}]。"""
    command = _yt_dlp_base() + ["-J", "--flat-playlist", f"ytsearch{count}:{query}"]
    data = json.loads(_run(command, INFO_TIMEOUT))
    result = []
    for entry in data.get("entries") or []:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        result.append({"url": f"https://www.youtube.com/watch?v={entry['id']}", "title": entry.get("title") or "",
                       "artist": entry.get("uploader") or entry.get("channel") or "",
                       "duration": float(entry.get("duration") or 0.0)})
    return result


class StreamCache:
    """網址 → 本機緩存檔。fetch / prefetch 在背景執行緒下載，同一網址同時只會下載一次。"""

    def __init__(self, folder=CACHE_DIR):
        self.folder = folder
        self.index_path = os.path.join(folder, "index.json")
        os.makedirs(folder, exist_ok=True)
        self._lock = threading.Lock()
        self._pending = {}          # 網址 → [完成時的回呼]
        self._names = {}            # 下載中的網址 → 檔名（不含副檔名）
        self._closed = False
        try:
            with open(self.index_path, encoding="utf-8") as file:
                data = json.load(file)
            self._index = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self._index = {}
        self.cleanup()

    def _save(self):
        try:
            with open(self.index_path, "w", encoding="utf-8") as file:
                json.dump(self._index, file, ensure_ascii=False)
        except OSError as error:
            log(f"寫入緩存索引失敗: {error}")

    def get(self, url):
        """已緩存的檔案路徑（並更新最後使用時間）；沒有時回傳 None。"""
        with self._lock:
            entry = self._index.get(url)
            if entry and os.path.isfile(entry.get("file", "")):
                entry["used"] = time.time()
                self._save()
                return entry["file"]
            return None

    def is_cached(self, url):
        entry = self._index.get(url)
        return bool(entry and os.path.isfile(entry.get("file", "")))

    def is_fetching(self, url):
        return url in self._pending

    @staticmethod
    def _name(url):
        return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]

    def partial(self, url):
        """下載中、已經存了一小段的檔案（可以邊存邊播）；還不能播時回傳 None。"""
        name = self._names.get(url)
        if not name:
            return None
        for path in glob.glob(os.path.join(self.folder, name + ".*")):
            if path.endswith((".ytdl", ".part", ".json")):
                continue
            try:
                if os.path.getsize(path) >= PARTIAL_BYTES:
                    return path
            except OSError:
                pass
        return None

    def fetch(self, url, on_done=None):
        """背景下載到緩存；完成時在背景執行緒呼叫 on_done(檔案路徑或 None, 錯誤訊息)。"""
        cached = self.get(url)
        if cached:
            if on_done:
                on_done(cached, None)
            return
        with self._lock:
            waiting = self._pending.get(url)
            if waiting is not None:
                if on_done:
                    waiting.append(on_done)
                return
            self._pending[url] = [on_done] if on_done else []
        threading.Thread(target=self._worker, args=(url,), name="StreamCache", daemon=True).start()

    def prefetch(self, url):
        if is_url(url) and not self.is_cached(url):
            log(f"預先緩存下一首：{url}")
            self.fetch(url)

    def _worker(self, url):
        name = self._name(url)
        self._names[url] = name
        path, error = None, None
        try:
            command = _yt_dlp_base() + [
                "-f", AUDIO_FORMAT, "--no-playlist", "--no-part", "--no-mtime", "--force-overwrites",
                "--http-chunk-size", "2M",
                "-o", os.path.join(self.folder, name + ".%(ext)s"),
                "--print", "after_move:filepath", url]
            output = [line.strip() for line in _run(command, FETCH_TIMEOUT).splitlines() if line.strip()]
            path = output[-1] if output and os.path.isfile(output[-1]) else None
            if path is None:
                raise RuntimeError("找不到下載的檔案")
            if self._closed:
                raise RuntimeError("程式已關閉")
            with self._lock:
                self._index[url] = {"file": path, "used": time.time()}
                self._save()
            log(f"已緩存：{url} → {os.path.basename(path)}")
        except Exception as error_:
            error = str(error_)
            log(f"緩存失敗 {url}: {error}")
        with self._lock:
            callbacks = self._pending.pop(url, [])
            self._names.pop(url, None)
        if self._closed:
            return
        for callback in callbacks:
            try:
                callback(path, error)
            except Exception as callback_error:
                log(f"緩存回呼失敗: {callback_error}")

    def cleanup(self, max_idle=MAX_IDLE_S, keep=()):
        """刪除太久沒播放的緩存與索引裡沒有的殘留檔案（keep：正在播放、不能刪的網址）。"""
        now = time.time()
        with self._lock:
            for url, entry in list(self._index.items()):
                if url in keep:
                    continue
                if now - entry.get("used", 0) > max_idle or not os.path.isfile(entry.get("file", "")):
                    self._remove(entry.get("file"))
                    del self._index[url]
            known = {os.path.normcase(e.get("file", "")) for e in self._index.values()}
            for name in os.listdir(self.folder):
                path = os.path.join(self.folder, name)
                if name != "index.json" and os.path.normcase(path) not in known and not self._pending:
                    self._remove(path)
            self._save()

    def clear(self):
        """關閉程式時：結束下載中的 yt-dlp，全部刪除。"""
        self._closed = True
        stop_all()
        with self._lock:
            self._index = {}
        for _ in range(10):
            shutil.rmtree(self.folder, ignore_errors=True)
            if not os.path.exists(self.folder):
                break
            time.sleep(0.2)

    @staticmethod
    def _remove(path):
        if path:
            try:
                os.remove(path)
            except OSError:
                pass
