'''影音轉換（不含介面）：擷取音訊、轉成相容性最高的 H.264 MP4。

使用 FFmpeg，支援進度回報、取消、批次轉換；輸出檔名重複時自動加上 (1)、(2)…，不會覆蓋任何檔案。
'''

import os
import re
import subprocess
import tempfile
import threading

try:
    from .log import logger
except ImportError:
    logger = None

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".wmv", ".m4v", ".ts", ".3gp")
AUDIO_EXTENSIONS = (".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".opus", ".wma")
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS + AUDIO_EXTENSIONS

# 名稱 → (副檔名, ffmpeg 音訊參數, 是否使用位元率)
AUDIO_FORMATS = {
    "MP3": ("mp3", ["-c:a", "libmp3lame"], True),
    "M4A": ("m4a", ["-c:a", "aac"], True),
    "WAV": ("wav", ["-c:a", "pcm_s16le"], False),
}
AUDIO_BITRATES = ("128k", "192k", "320k")

# 名稱 → 最大高度（None = 保持原尺寸）
VIDEO_SIZES = {"原尺寸": None, "1080p": 1080, "720p": 720}

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def media_set_logger(log_instance):
    global logger
    logger = log_instance


def log(message):
    message_text = f"[media] {message}"
    if logger:
        logger.write_log(message_text)
    else:
        print(message_text)


class ConvertCancelled(Exception):
    pass


def find_media_files(folder, extensions=MEDIA_EXTENSIONS):
    """資料夾（含子資料夾）中的影音檔，依路徑排序。"""
    files = []
    for root, _, names in os.walk(folder):
        for name in names:
            if os.path.splitext(name)[1].lower() in extensions:
                files.append(os.path.join(root, name))
    return sorted(files)


def unique_path(path):
    """檔案已存在時改名為「名稱 (1).ext」，絕不覆蓋。"""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    index = 1
    while os.path.exists(f"{base} ({index}){ext}"):
        index += 1
    return f"{base} ({index}){ext}"


class Converter:
    """一次批次轉換使用一個 Converter；cancel() 可從任何執行緒呼叫。"""

    def __init__(self, ffmpeg_path):
        if not os.path.isfile(ffmpeg_path):
            raise RuntimeError(f"找不到 FFmpeg：{ffmpeg_path}")
        self.ffmpeg_path = ffmpeg_path
        self._cancelled = threading.Event()
        self._process = None
        self._lock = threading.Lock()

    @property
    def cancelled(self):
        return self._cancelled.is_set()

    def cancel(self):
        self._cancelled.set()
        with self._lock:
            process = self._process
        if process and process.poll() is None:
            try:
                process.stdin.write(b"q")   # 讓 ffmpeg 正常結束
                process.stdin.flush()
            except OSError:
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()

    # --- 轉換 ---

    def extract_audio(self, source, fmt="MP3", bitrate="192k", on_progress=None):
        ext, codec_args, use_bitrate = AUDIO_FORMATS[fmt]
        output = unique_path(os.path.splitext(source)[0] + "." + ext)
        args = ["-vn", "-map", "0:a:0"] + codec_args
        if use_bitrate:
            args += ["-b:a", bitrate]
        self._run(source, output, args, on_progress)
        return output

    def to_h264(self, source, size="原尺寸", on_progress=None):
        """轉成 H.264 + AAC 的 MP4：Windows 內建播放器、手機、電視、舊電腦都能播放。"""
        output = unique_path(os.path.splitext(source)[0] + "_h264.mp4")
        args = ["-map", "0:v:0", "-map", "0:a:0?",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
        max_height = VIDEO_SIZES[size]
        if max_height:
            # 只縮小不放大；寬度自動且保持偶數
            args += ["-vf", f"scale=-2:'min({max_height},ih)'"]
        self._run(source, output, args, on_progress)
        return output

    def run_many(self, paths, convert, on_item=None, on_progress=None):
        """逐一轉換，回傳 (成功清單, 失敗清單[(路徑, 錯誤)])；取消時停止並略過剩下的檔案。

        convert(path, on_progress) 回傳輸出路徑。
        on_item(index, total, path) 在每個檔案開始前呼叫；on_progress(0~1) 為單一檔案進度。
        """
        succeeded, failed = [], []
        for index, path in enumerate(paths, start=1):
            if self.cancelled:
                break
            if on_item:
                on_item(index, len(paths), path)
            try:
                succeeded.append(convert(path, on_progress))
            except ConvertCancelled:
                break
            except Exception as error:
                log(f"轉換失敗 {path}: {error}")
                failed.append((path, str(error)))
        return succeeded, failed

    # --- FFmpeg ---

    def _duration(self, source):
        completed = subprocess.run(
            [self.ffmpeg_path, "-hide_banner", "-i", source], stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=_CREATE_NO_WINDOW)
        match = _DURATION_RE.search(completed.stderr or "")
        if not match:
            return 0.0
        hours, minutes, seconds = match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    def _run(self, source, output, args, on_progress):
        if self.cancelled:
            raise ConvertCancelled()
        duration = self._duration(source)
        command = [self.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
                   "-i", source] + args + ["-n", output]
        log(f"開始轉換: {source} → {output}")
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                                       creationflags=_CREATE_NO_WINDOW)
            with self._lock:
                self._process = process
            try:
                for raw in process.stdout:
                    line = raw.decode("utf-8", "replace").strip()
                    if on_progress and duration and line.startswith("out_time_us="):
                        try:
                            on_progress(min(1.0, int(line.split("=", 1)[1]) / 1_000_000 / duration))
                        except ValueError:
                            pass
                process.wait()
            finally:
                with self._lock:
                    self._process = None
            errors.seek(0)
            detail = errors.read().decode("utf-8", "replace").strip().splitlines()

        if self.cancelled:
            self._remove(output)
            log(f"已取消: {source}")
            raise ConvertCancelled()
        if process.returncode != 0:
            self._remove(output)
            message = detail[-1] if detail else f"FFmpeg 結束代碼 {process.returncode}"
            all_detail = "\n".join(detail)
            if "matches no streams" in all_detail or "does not contain any stream" in all_detail:
                message = "這個檔案沒有音訊" if "-vn" in args else "這個檔案沒有影像"
            raise RuntimeError(message)
        if on_progress:
            on_progress(1.0)
        log(f"轉換成功: {output}")

    @staticmethod
    def _remove(path):
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass
