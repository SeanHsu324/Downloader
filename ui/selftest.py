'''打包後的自我檢查：Downloader.exe --selftest <報告.json> [測試用.pdf]

不開啟主視窗，檢查打包結果是否完整（模組、介面函式庫、拖曳、網路、PDF 轉 Word、音樂播放），
結果寫成 JSON。build.py 打包完成後會自動執行。

音樂播放需要 libmpv；沒有安裝時略過。測試時可用環境變數 DOWNLOADER_SELFTEST_MPV 指定 libmpv-2.dll 所在資料夾。
'''

import json
import os
import sys
import tempfile
import traceback


def _check(results, name, func):
    try:
        detail = func()
        results.append({"name": name, "ok": True, "detail": detail or ""})
    except Exception as error:
        results.append({"name": name, "ok": False, "detail": f"{type(error).__name__}: {error}",
                        "trace": traceback.format_exc(limit=3)})


def run(report_path, pdf_path=None) -> int:
    results = []

    def modules():
        from modules import (agents, cinema, config, desk, download, download_queue, history, info, music, page_scan, player,  # noqa
                             media_convert, media_sessions, renew, stream_cache, word)
        return f"modules from {os.path.dirname(download.__file__)}"

    def ui_libs():
        import customtkinter, PIL.Image, requests, mutagen, mutagen.mp3, mutagen.mp4  # noqa
        import ui.app  # noqa: 匯入全部頁面
        return f"customtkinter {customtkinter.__version__}"

    def drag_and_drop():
        from tkinterdnd2 import TkinterDnD
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        try:
            return f"tkdnd {TkinterDnD._require(root)}"
        finally:
            root.destroy()

    def https():
        import requests
        return f"HTTP {requests.head('https://api.github.com', timeout=15).status_code}"

    def pdf_to_word():
        if not pdf_path:
            return "skipped (no pdf given)"
        from modules import word
        out_dir = tempfile.mkdtemp(prefix="downloader_selftest_")
        source = os.path.join(out_dir, os.path.basename(pdf_path))
        with open(pdf_path, "rb") as src, open(source, "wb") as dst:
            dst.write(src.read())
        output = word.convert_file(source)
        return f"{os.path.getsize(output)} bytes"

    def media_controls():
        """靈動島偵測其他程式的播放：winrt 套件要被打包進去。"""
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager  # noqa
        import winrt.windows.foundation, winrt.windows.foundation.collections  # noqa
        import winrt.windows.storage.streams  # noqa
        return "Windows 媒體控制可用"

    def music_playback():
        import threading
        import time
        import wave
        from modules import music, player
        override = os.environ.get("DOWNLOADER_SELFTEST_MPV")
        if override:
            player.MPV_DIR, player.MPV_DLL = override, os.path.join(override, "libmpv-2.dll")
        if not player.is_installed():
            return "skipped (libmpv not installed)"
        path = os.path.join(tempfile.mkdtemp(prefix="downloader_selftest_"), "tone.wav")
        with wave.open(path, "wb") as file:      # 1 秒靜音
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(8000)
            file.writeframes(bytes(2 * 8000))
        title, _artist, duration = music.read_tags(path)
        ended = threading.Event()
        instance = player.Player(on_end=lambda _path, reason: ended.set() if reason == "eof" else None)
        try:
            instance._mpv["ao"] = "null"         # 不發出聲音
            instance.play(path)
            if not ended.wait(10):
                raise RuntimeError("播放沒有結束")
        finally:
            instance.close()
        return f"played {title} ({duration:.1f}s)"

    def dcbot_core():
        """DC 機器人擴充（不打包、需要時下載）：下載和載入需要的東西要在主程式裡。"""
        from modules import dcbot_core as core
        from packaging.requirements import Requirement  # noqa
        from packaging.tags import sys_tags
        import audioop, http.cookies, ctypes.util, email.parser  # noqa: 擴充用到、主程式本身沒用的標準函式庫
        if not core.app_version("idna"):
            raise RuntimeError("讀不到 idna 的版本（spec 要 copy_metadata('idna')）")
        if not any(True for _ in sys_tags()):
            raise RuntimeError("無法判斷可用的 wheel 標籤")
        if getattr(sys, "frozen", False) and not os.path.isfile(os.path.join(sys._MEIPASS, "python3.dll")):
            raise RuntimeError("缺少 python3.dll（擴充的 abi3 套件需要）")
        if getattr(sys, "frozen", False):
            try:
                import discord  # noqa
            except ImportError:
                pass
            else:
                raise RuntimeError("discord.py 被打包進去了（應該是另外下載的擴充）")
        return "擴充所需元件齊全"

    for name, func in (("modules", modules), ("ui_libs", ui_libs), ("drag_and_drop", drag_and_drop),
                       ("https", https), ("pdf_to_word", pdf_to_word), ("music_playback", music_playback),
                       ("media_controls", media_controls), ("dcbot_core", dcbot_core)):
        _check(results, name, func)

    ok = all(r["ok"] for r in results)
    with open(report_path, "w", encoding="utf-8") as file:
        json.dump({"ok": ok, "frozen": bool(getattr(sys, "frozen", False)), "results": results},
                  file, ensure_ascii=False, indent=2)
    return 0 if ok else 1
