'''主視窗：啟動畫面、側邊欄 + 頁面、拖曳網址、執行緒安全的介面更新。'''

import os
import queue
import re
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox

import customtkinter as ctk
from PIL import Image

from modules import config  # type: ignore
from modules.download_queue import DownloadQueue  # type: ignore
from modules.history import History  # type: ignore
from modules.log import logger  # type: ignore
from modules.renew import check_for_updates_async, check_tool_updates  # type: ignore
from ui import theme as t
from ui.pages.download import DownloadPage
from ui.pages.history import HistoryPage
from ui.pages.queue import QueuePage
from ui.pages.settings import SettingsPage
from ui.pages.tools import ToolsPage
from ui.sidebar import Sidebar

try:
    from tkinterdnd2 import DND_TEXT, TkinterDnD
    _DND_BASES = (TkinterDnD.DnDWrapper,)
except Exception:          # 沒有安裝 tkinterdnd2 時，只是不能拖曳
    TkinterDnD = None
    DND_TEXT = None
    _DND_BASES = ()

APP_TITLE = "Downloader"
DEFAULT_SIZE = (960, 620)
MIN_SIZE = (820, 540)
SPLASH_SIZE = (432, 102)
SPLASH_MIN_MS = 1500
UI_QUEUE_POLL_MS = 50

HELP_URL = "https://seanhsu324.github.io/Downloader/#showcase"
_URL_RE = re.compile(r"https?://[^\s<>\"'{}]+")
_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$")


def log(message):
    print(message)
    logger.write_log(message)


class App(ctk.CTk, *_DND_BASES):
    def __init__(self):
        super().__init__()
        self.withdraw()
        self._ui_queue = queue.Queue()
        self.dnd_enabled = False
        self.pages = {}

        self.ico_path = config.resource_path("picture/yt.ico")
        self.settings = config.Settings()
        self.theme = t.ThemeManager(self.settings)
        ctk.set_appearance_mode(self.settings.get("background_color"))

        self.title(APP_TITLE)
        self.minsize(*MIN_SIZE)
        self._restore_geometry()
        if os.path.exists(self.ico_path):
            self.iconbitmap(self.ico_path)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.splash = self._create_splash()
        log(f"安裝目錄: {config.INSTALL_DIR}")
        log(f"FFmpeg 路徑: {config.FFMPEG_PATH}")

        self.history = History()
        self.queue = DownloadQueue(
            self.call_in_ui,
            max_concurrent=lambda: int(self.settings.get("max_concurrent")),
            on_change=self._on_queue_change,
            on_finished=self._on_queue_item_finished,
        )

        # --- 版面：側邊欄 + 內容 ---
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.sidebar = Sidebar(
            self, self.theme,
            items=[
                ("download", t.Icon.DOWNLOAD, "下載"),
                ("queue", t.Icon.LIST, "下載清單"),
                ("history", t.Icon.HISTORY, "紀錄"),
                ("tools", t.Icon.TOOLS, "其他工具"),
                ("settings", t.Icon.SETTINGS, "設定"),
            ],
            on_select=self.show,
            footer_items=[(t.Icon.HELP, "使用教學", lambda: self.open_url(HELP_URL))],
        )
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.content = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew")

        self.current_page = None
        self._setup_drag_and_drop()
        for name, page_class in (("download", DownloadPage), ("queue", QueuePage), ("history", HistoryPage),
                                 ("tools", ToolsPage), ("settings", SettingsPage)):
            self.pages[name] = page_class(self)

        self.bind("<FocusIn>", self._on_focus_in)

        self.theme.apply()
        self.show("download")
        self.after(UI_QUEUE_POLL_MS, self._drain_ui_queue)
        self.after(0, self._start_background_checks)
        self.after(SPLASH_MIN_MS, self._close_splash)

    # --- 視窗大小 ---

    def _restore_geometry(self):
        """還原上次的大小與位置；位置超出螢幕時改為置中。"""
        width, height = DEFAULT_SIZE
        x = y = None
        match = _GEOMETRY_RE.match(self.settings.get("window_geometry") or "")
        if match:
            width = max(int(match.group(1)), MIN_SIZE[0])
            height = max(int(match.group(2)), MIN_SIZE[1])
            x, y = int(match.group(3)), int(match.group(4))
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        width, height = min(width, screen_w), min(height, screen_h)
        if x is None or not (0 <= x <= screen_w - 100 and 0 <= y <= screen_h - 100):
            x, y = (screen_w - width) // 2, (screen_h - height) // 3
        self.geometry(f"{width}x{height}+{x}+{y}")
        self._restore_zoomed = self.settings.get_bool("window_zoomed")

    def _save_geometry(self):
        try:
            zoomed = self.state() == "zoomed"
            if zoomed:
                self.state("normal")
            self.settings.update(window_geometry=self.geometry(), window_zoomed=zoomed)
        except tk.TclError:
            pass

    # --- 啟動畫面 ---

    def _create_splash(self):
        splash = ctk.CTkToplevel(self)
        splash.overrideredirect(True)
        splash.attributes("-topmost", True)
        width, height = SPLASH_SIZE
        x = (splash.winfo_screenwidth() - width) // 2
        y = (splash.winfo_screenheight() - height) // 2
        splash.geometry(f"{width}x{height}+{x}+{y}")
        try:
            image = Image.open(config.resource_path("picture/stary.png")).resize(SPLASH_SIZE)
            splash.image_ref = ctk.CTkImage(image, size=SPLASH_SIZE)
            ctk.CTkLabel(splash, image=splash.image_ref, text="").pack()
        except Exception as error:
            log(f"無法載入啟動畫面圖片: {error}")
        splash.update()
        return splash

    def _close_splash(self):
        if self.splash is not None and self.splash.winfo_exists():
            self.splash.destroy()
        self.splash = None
        self.deiconify()
        if self._restore_zoomed:
            self.state("zoomed")

    def _start_background_checks(self):
        check_tool_updates(config.INSTALL_DIR, self)
        if self.settings.get_bool("renew_check_button"):
            check_for_updates_async(self, manual=False)

    # --- 頁面 ---

    def show(self, name):
        page = self.pages[name]
        if self.current_page is not page:
            if self.current_page is not None:
                self.current_page.place_forget()
            page.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.current_page = page
            self.sidebar.set_active(name)
        page.on_show()

    # --- 拖曳網址 ---

    def _setup_drag_and_drop(self):
        if TkinterDnD is None:
            log("未安裝 tkinterdnd2，停用拖曳網址功能")
            return
        try:
            TkinterDnD._require(self)
            self.drop_target_register(DND_TEXT)
            self.dnd_bind("<<Drop>>", self._on_drop)
            self.dnd_enabled = True
        except Exception as error:
            log(f"拖曳功能初始化失敗: {error}")

    def _on_drop(self, event):
        match = _URL_RE.search(event.data or "")
        if match:
            self.show("download")
            self.pages["download"].set_url(match.group(0))
            self.bring_to_front()
        return event.action

    def bring_to_front(self):
        if self.state() == "iconic":
            self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self.after(200, lambda: self.attributes("-topmost", False))
        self.focus_force()

    # --- 下載佇列 ---

    def _on_queue_change(self, item):
        if not self.pages:
            return
        self.pages["queue"].on_queue_change(item)
        self.pages["download"].update_queue_summary()
        active = len(self.queue.active)
        self.sidebar.set_badge("queue", str(active) if active else "")

    def _on_queue_item_finished(self, item):
        # 只記錄有結果的下載（完成 / 部分完成 / 失敗），取消的不記錄
        if item.result is not None and item.state != "cancelled":
            self.history.add(item.result, item.title)
            self.pages["history"].mark_dirty()
        if not self.queue.active:
            self._notify_all_done()

    def _notify_all_done(self):
        """全部下載結束時，若視窗不在前景，讓工作列圖示閃爍提醒。"""
        try:
            if self.focus_displayof() is None:
                import ctypes
                ctypes.windll.user32.FlashWindow(int(self.wm_frame(), 16), True)
        except Exception:
            pass

    def _on_focus_in(self, event):
        if event.widget is self and self.current_page is self.pages.get("download"):
            self.pages["download"].check_clipboard()

    # --- 工具 ---

    def open_url(self, url):
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

    def call_in_ui(self, func, *args, **kwargs):
        """任何執行緒都可呼叫；func 會在 Tk 主執行緒執行。"""
        self._ui_queue.put((func, args, kwargs))

    def _drain_ui_queue(self):
        try:
            while True:
                func, args, kwargs = self._ui_queue.get_nowait()
                try:
                    func(*args, **kwargs)
                except Exception as error:
                    log(f"介面更新發生錯誤: {error}")
        except queue.Empty:
            pass
        self.after(UI_QUEUE_POLL_MS, self._drain_ui_queue)

    def on_close(self):
        tools = self.pages.get("tools")
        if tools is not None and tools.busy:
            if not messagebox.askyesno("轉換進行中", "其他工具還在轉換檔案，確定要關閉並取消嗎？"):
                return
            tools.cancel_all()
        if self.queue.active:
            if not messagebox.askyesno("下載進行中", f"還有 {len(self.queue.active)} 個下載尚未完成，確定要關閉並取消嗎？"):
                return
            self.queue.cancel_all()
        self._save_geometry()
        self.destroy()


def run():
    App().mainloop()
