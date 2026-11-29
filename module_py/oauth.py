'''OAuth2 裝置驗證下載（pytubefix）。

此功能尚未完成，config 目前強制關閉 oauth_check_button；
程式碼自 download.py 搬出並改接新的 DownloadJob 進度介面。
'''

import contextlib
import io
import json
import os
import re
import subprocess
import time
import webbrowser
from threading import Event

import customtkinter as ctk
import requests

from . import config
from .download import DownloadResult, STATUS_SUCCESS, KIND_PLAYLIST, KIND_CHANNEL, log

try:
    from pytubefix import YouTube, Playlist, Channel
except ImportError:
    YouTube = Playlist = Channel = None


TOKEN_DIR = os.path.join(os.path.dirname(config.SETTINGS_PATH), "config")
CUSTOM_TOKEN_PATH = os.path.join(TOKEN_DIR, "tokens.json")
OAUTH_STATE_PATH = os.path.join(TOKEN_DIR, "oauth2_state.json")

_root = None
oauth_window = None
oauth_cancel_event = Event()
oauth_complete_event = Event()


def set_root(root):
    global _root
    _root = root


def _ui(func):
    if _root is not None:
        _root.after(0, func)


# --- Token 狀態 ---

def is_oauth_linked():
    if not os.path.isfile(CUSTOM_TOKEN_PATH) or os.path.getsize(CUSTOM_TOKEN_PATH) == 0:
        return False
    token_data = config.read_json(CUSTOM_TOKEN_PATH)
    return bool(token_data.get("refresh_token") or token_data.get("access_token"))


def mark_oauth_linked():
    try:
        config.write_json(OAUTH_STATE_PATH, {"linked": True})
        log("OAuth2 授權狀態已保存")
    except OSError as error:
        log(f"OAuth2 授權狀態保存失敗：{error}")


def clear_oauth_linked():
    try:
        for path in (OAUTH_STATE_PATH, CUSTOM_TOKEN_PATH):
            if os.path.exists(path):
                os.remove(path)
        log("OAuth2 授權狀態與 Token 已清除")
    except OSError as error:
        log(f"OAuth2 授權狀態清除失敗：{error}")


def force_revoke_oauth():
    """撤銷 Google OAuth2 授權並刪除本機 Token。"""
    token_data = config.read_json(CUSTOM_TOKEN_PATH)
    token = token_data.get("refresh_token") or token_data.get("access_token")
    if not token:
        clear_oauth_linked()
        return False
    try:
        response = requests.post(
            "https://oauth2.googleapis.com/revoke",
            params={"token": token},
            headers={"content-type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        if response.status_code != 200:
            log(f"Google OAuth2 撤銷回應狀態碼：{response.status_code}")
            return False
        clear_oauth_linked()
        return True
    except requests.RequestException as error:
        log(f"OAuth2 撤銷失敗：{error}")
        return False


# --- 裝置驗證視窗 ---

class OAuthDeviceWindow(ctk.CTkToplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("YouTube OAuth2 裝置驗證")
        self.geometry("500x340")
        self.resizable(False, False)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        frame = ctk.CTkFrame(self, corner_radius=12)
        frame.pack(fill="both", expand=True, padx=18, pady=18)
        ctk.CTkLabel(frame, text="OAuth2 裝置驗證", font=("Arial", 22, "bold")).pack(pady=(12, 4))
        ctk.CTkLabel(frame, text="請使用瀏覽器開啟下列網址，輸入驗證碼完成授權。", wraplength=430).pack(pady=4)
        self.url_label = ctk.CTkLabel(frame, text="驗證網址：等待取得…", text_color="#65b7ff",
                                      cursor="hand2", wraplength=430)
        self.url_label.pack(pady=(10, 3))
        self.device_url = None
        self.url_label.bind("<Button-1>", self.open_device_url)
        self.code_label = ctk.CTkLabel(frame, text="驗證碼：等待取得…", font=("Consolas", 20, "bold"))
        self.code_label.pack(pady=(4, 2))
        self.copy_code_button = ctk.CTkButton(frame, text="複製驗證碼", command=self.copy_verification_code,
                                              width=140, height=30)
        self.copy_code_button.pack(pady=(0, 4))
        ctk.CTkLabel(
            frame,
            text="此為 OAuth2 裝置驗證，本程式不會要求帳號密碼。\n請避免大量下載，以免觸發 YouTube 限制；建議使用非主要帳號。",
            wraplength=430, justify="left",
        ).pack(pady=(12, 8))
        self.complete_button = ctk.CTkButton(frame, text="已完成授權", command=self.confirm_authorization,
                                             width=180, height=36)
        self.complete_button.pack(pady=(0, 8))
        self.withdraw()

    def on_close(self):
        oauth_cancel_event.set()
        self.withdraw()

    def copy_verification_code(self):
        code_text = self.code_label.cget("text").replace("驗證碼：", "").strip()
        if not code_text or code_text == "等待取得…":
            return
        self.clipboard_clear()
        self.clipboard_append(code_text)
        self.copy_code_button.configure(text="已複製")
        self.after(1200, lambda: self.copy_code_button.configure(text="複製驗證碼") if self.winfo_exists() else None)

    def confirm_authorization(self):
        if oauth_cancel_event.is_set():
            return
        oauth_complete_event.set()
        self.complete_button.configure(state="disabled", text="正在確認授權…")

    def open_device_url(self, _event=None):
        if self.device_url:
            webbrowser.open(self.device_url)

    def set_device_info(self, url=None, code=None):
        if url:
            self.device_url = url
            self.url_label.configure(text=f"驗證網址：{url}")
        if code:
            self.code_label.configure(text=f"驗證碼：{code}")
        self.deiconify()
        self.lift()


def prepare(parent):
    """下載前呼叫（主執行緒）：尚未連結時顯示裝置驗證視窗。"""
    global oauth_window
    oauth_cancel_event.clear()
    oauth_complete_event.clear()
    if is_oauth_linked():
        return
    if oauth_window is None or not oauth_window.winfo_exists():
        oauth_window = OAuthDeviceWindow(parent)
    else:
        oauth_window.deiconify()
    oauth_window.lift()


class OAuthUserCancelled(Exception):
    """使用者關閉 OAuth2 裝置驗證視窗。"""


def _oauth_verifier(verification_url, user_code):
    """pytubefix 的 verifier：顯示資料並等待 GUI 按鈕。"""
    oauth_complete_event.clear()
    if oauth_window is not None:
        _ui(lambda: oauth_window.set_device_info(verification_url, user_code))
    while not oauth_cancel_event.is_set() and not oauth_complete_event.is_set():
        time.sleep(0.2)
    if oauth_cancel_event.is_set():
        raise OAuthUserCancelled("使用者取消 OAuth2 裝置驗證")


class _OAuthOutput(io.StringIO):
    """擷取 pytubefix 印出的裝置網址與驗證碼。"""

    def __init__(self):
        super().__init__()
        self.pending = ""

    def write(self, value):
        result = super().write(value)
        if oauth_window is None or not value:
            return result
        self.pending = (self.pending + value)[-4096:]
        text = self.pending
        url = "https://www.google.com/device" if re.search(
            r"https?://(?:www\.)?google\.com/device\b", text, re.I) else None
        code = None
        code_match = re.search(
            r"(?:input\s+code|verification\s+code|authorization\s+code)\s*[:：]?\s*"
            r"([A-Z0-9]{3,5}(?:[- ]+[A-Z0-9]{3,5}){2})(?![A-Za-z0-9])",
            text, re.I,
        )
        if code_match:
            candidate = re.sub(r"[- ]+", "-", code_match.group(1)).upper()
            if candidate.replace("-", "").lower() not in {"pressenter", "pleaseopen", "andinputcode"}:
                code = candidate
        if url or code:
            _ui(lambda: oauth_window.set_device_info(url, code))
        return result


# --- 下載 ---

def _sanitize_filename(filename):
    return re.sub(r'[\\/:*?"<>|]', "", filename)


def _select_streams(yt):
    video_stream = yt.streams.filter(adaptive=True, only_video=True).order_by("resolution").desc().first()
    audio_stream = yt.streams.filter(adaptive=True, only_audio=True).order_by("abr").desc().first()
    if not video_stream or not audio_stream:
        progressive = yt.streams.filter(progressive=True).order_by("resolution").desc().first()
        if not progressive:
            raise RuntimeError("OAuth2 模式找不到可下載的影片串流")
        return progressive, None
    return video_stream, audio_stream


def _run_ffmpeg(args, error_text):
    result = subprocess.run(args, capture_output=True, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or error_text)


def _download_video(job, url):
    request = job.request
    started = {"time": time.monotonic()}

    def on_progress(stream, _chunk, bytes_remaining):
        job.raise_if_cancelled()
        total = getattr(stream, "filesize", None) or getattr(stream, "filesize_approx", None)
        if not total:
            return
        downloaded = max(0, total - bytes_remaining)
        elapsed = max(time.monotonic() - started["time"], 0.001)
        speed = downloaded / elapsed
        eta = int((total - downloaded) / speed) if speed > 0 else None
        job.report(percent=downloaded * 100 / total, eta=eta, speed=speed,
                   filename=getattr(stream, "default_filename", "") or "", stage="下載中")

    output_capture = _OAuthOutput()
    with contextlib.redirect_stdout(output_capture), contextlib.redirect_stderr(output_capture):
        yt = YouTube(url, use_oauth=True, allow_oauth_cache=True, token_file=CUSTOM_TOKEN_PATH,
                     oauth_verifier=_oauth_verifier, on_progress_callback=on_progress)
        video_stream, audio_stream = _select_streams(yt)
        if not is_oauth_linked():
            raise RuntimeError("OAuth2 尚未完成授權，請完成瀏覽器驗證後再試")
        if oauth_window is not None:
            _ui(oauth_window.withdraw)

        folder = request.folder
        title = _sanitize_filename(yt.title).strip()[:120] or "youtube_video"
        if request.media == "mp3":
            if audio_stream is None:
                raise RuntimeError("OAuth2 模式找不到音訊串流")
            audio_file = os.path.join(folder, f".{title}.oauth-audio.mp4")
            started["time"] = time.monotonic()
            audio_stream.download(output_path=folder, filename=os.path.basename(audio_file), skip_existing=False)
            job.report(force=True, stage="轉檔中", percent=100.0)
            _run_ffmpeg([request.ffmpeg_path, "-y", "-i", audio_file, "-vn", "-codec:a", "libmp3lame",
                         "-b:a", "192k", os.path.join(folder, f"{title}.mp3")], "FFmpeg 轉換音訊失敗")
            temporary_files = [audio_file]
        elif audio_stream is None:
            started["time"] = time.monotonic()
            video_stream.download(output_path=folder, filename=f"{title}.mp4", skip_existing=False)
            temporary_files = []
        else:
            video_file = os.path.join(folder, f".{title}.oauth-video.mp4")
            audio_file = os.path.join(folder, f".{title}.oauth-audio.mp4")
            started["time"] = time.monotonic()
            video_stream.download(output_path=folder, filename=os.path.basename(video_file), skip_existing=False)
            started["time"] = time.monotonic()
            audio_stream.download(output_path=folder, filename=os.path.basename(audio_file), skip_existing=False)
            job.report(force=True, stage="合併中", percent=100.0)
            _run_ffmpeg([request.ffmpeg_path, "-y", "-i", video_file, "-i", audio_file, "-c", "copy",
                         os.path.join(folder, f"{title}.mp4")], "FFmpeg 合併影片失敗")
            temporary_files = [video_file, audio_file]

        for path in temporary_files:
            if os.path.exists(path):
                os.remove(path)
    mark_oauth_linked()


def run_job(job) -> DownloadResult:
    """由 DownloadJob 在背景執行緒呼叫。"""
    if YouTube is None:
        raise ImportError("OAuth2 模式需要先安裝 pytubefix：pip install pytubefix")
    request = job.request
    result = DownloadResult(STATUS_SUCCESS, request)
    try:
        if request.kind in (KIND_PLAYLIST, KIND_CHANNEL):
            collection = Playlist(request.url) if request.kind == KIND_PLAYLIST else Channel(request.url)
            urls = [getattr(item, "watch_url", None) or getattr(item, "url", None) for item in collection.videos]
            urls = [u for u in urls if u]
            for index, video_url in enumerate(urls, start=1):
                job.raise_if_cancelled()
                job.report(force=True, item_index=index, item_count=len(urls), percent=0.0, stage="解析中")
                _download_video(job, video_url)
                result.completed += 1
        else:
            _download_video(job, request.url)
            result.completed = 1
    except Exception as error:
        if any(p in str(error).lower() for p in ("oauth", "login required", "sign in", "authentication")):
            clear_oauth_linked()
        raise
    return result
