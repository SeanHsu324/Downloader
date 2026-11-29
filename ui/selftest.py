'''打包後的自我檢查：Downloader.exe --selftest <報告.json> [測試用.pdf]

不開啟主視窗，檢查打包結果是否完整（模組、介面函式庫、拖曳、網路、PDF 轉 Word），
結果寫成 JSON。build.py 打包完成後會自動執行。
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
        from modules import (config, download, download_queue, history, info,  # noqa
                             media_convert, renew, word)
        return f"modules from {os.path.dirname(download.__file__)}"

    def ui_libs():
        import customtkinter, PIL.Image, requests  # noqa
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

    for name, func in (("modules", modules), ("ui_libs", ui_libs), ("drag_and_drop", drag_and_drop),
                       ("https", https), ("pdf_to_word", pdf_to_word)):
        _check(results, name, func)

    ok = all(r["ok"] for r in results)
    with open(report_path, "w", encoding="utf-8") as file:
        json.dump({"ok": ok, "frozen": bool(getattr(sys, "frozen", False)), "results": results},
                  file, ensure_ascii=False, indent=2)
    return 0 if ok else 1
