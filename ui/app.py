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
from modules import agents, desk  # type: ignore
from modules import download as engine  # type: ignore
from modules.media_sessions import MediaSessions  # type: ignore
from modules.cinema import Cinema  # type: ignore
from modules.history import History  # type: ignore
from modules.log import logger  # type: ignore
from modules.renew import check_for_updates_async, check_tool_updates  # type: ignore
from ui import theme as t
from ui.pages.cinema import CinemaPage
from ui.pages.dcbot import DcBotPage
from ui.dcbot import BotService
from ui.pages.download import DownloadPage
from ui import motion, shell_icons, single_instance
from ui.island import Island
from ui.music_player import MusicController, PlayerBar
from ui.pages.music import MusicPage
from ui.video import VideoController
from ui.pages.queue import QueuePage
from ui.pages.settings import SettingsPage
from ui.pages.island_settings import IslandPage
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
WINDOW_FADE_IN_S = 0.24
WINDOW_FADE_OUT_S = 0.16
WINDOW_RISE_PX = 18             # 主視窗出現時由下往上浮起的距離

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
        self._closing = False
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
        from ui.glass import Backdrop, GlassPanel, MARGIN
        self.backdrop = Backdrop(self)
        self.theme.on_apply(self.backdrop.apply_mode)
        self.sidebar = Sidebar(
            self, self.theme,
            items=[
                ("download", t.Icon.DOWNLOAD, "下載"),
                ("queue", t.Icon.LIST, "下載清單"),
                ("-", None, "媒體庫"),
                ("music", t.Icon.MUSIC, "音樂"),
                ("cinema", t.Icon.MOVIE, "影院"),
                ("-", None, ""),
                ("tools", t.Icon.TOOLS, "其他工具"),
                ("island", IslandPage.icon, "靈動島"),
                ("dcbot", DcBotPage.icon, "DC 音樂機器人"),
                ("settings", t.Icon.SETTINGS, "設定"),
            ],
            on_select=self.show,
            backdrop=self.backdrop,
        )
        # 側邊欄、內容區、播放列都是浮在流動漸層上的玻璃面板，彼此相隔 MARGIN
        self.sidebar.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(MARGIN, 0), pady=MARGIN)
        self.content = GlassPanel(self, self.backdrop)
        self.content.grid(row=0, column=1, sticky="nsew", padx=MARGIN, pady=MARGIN)
        self.music = MusicController(self)
        self.cinema = Cinema()
        self.video = VideoController(self, self.cinema)
        self.player_bar = PlayerBar(self)
        from ui.widgets import PAGE_PADDING
        self.player_bar.grid(row=1, column=1, sticky="ew", padx=MARGIN, pady=(0, MARGIN))
        self.player_bar.grid_remove()       # 只在音樂頁、而且有歌曲時顯示

        self.current_page = None
        self.dcbot = BotService(self.settings)          # DC 音樂機器人（背景執行緒）
        self.dcbot.library = self.music.library         # 機器人也能播媒體庫的歌
        self._setup_drag_and_drop()
        for name, page_class in (("download", DownloadPage), ("queue", QueuePage),
                                 ("music", MusicPage), ("cinema", CinemaPage), ("tools", ToolsPage),
                                 ("island", IslandPage), ("dcbot", DcBotPage), ("settings", SettingsPage)):
            self.pages[name] = page_class(self)
            self._park(self.pages[name])     # 先排版好放在畫面外，第一次切換也不用等
        self.content.lift_rim()          # 玻璃光邊蓋在頁面上面

        self.bind("<FocusIn>", self._on_focus_in)
        # 靈動島的小功能：主程式開著就一直在背景運作（剪貼簿紀錄、提醒、專注計時）
        self.clipboard_history = desk.ClipboardHistory()
        self.file_shelf = desk.FileShelf()
        self.reminders = desk.Reminders()
        self.focus_timer = desk.FocusTimer(self._setting_int("focus_minutes", 25),
                                           self._setting_int("break_minutes", 5))
        self._clipboard_seq = desk.clipboard_sequence()   # 啟動前就在剪貼簿裡的內容不算
        self._pending_alerts = []
        self.media_sessions = MediaSessions()             # 其他程式的播放（Spotify、瀏覽器…）
        self.agent_sessions = []                          # AI 助手（Claude Code、Codex）的狀態
        self._agent_status = {}
        self._agent_tick = 0
        self.island = Island(self)
        self.after(1000, self._desk_tick)
        single_instance.listen_for_activation(lambda: self.call_in_ui(self.show_main))

        self.theme.apply()
        self.show("download")
        self.after(50, self.backdrop.start)
        self.after(UI_QUEUE_POLL_MS, self._drain_ui_queue)
        self.after(0, self._start_background_checks)
        if self.settings.get_bool("dcbot_autostart") and self.dcbot.extension_installed():
            self.after(3000, self.dcbot.start)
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
        if self.animations:
            self.attributes("-alpha", 0.0)
        self.deiconify()
        if self._restore_zoomed:
            self.state("zoomed")
        self._fade_in()

    def _start_background_checks(self):
        # 有安裝 DC 音樂機器人擴充時，連擴充（discord.py 等）一起檢查更新
        check_tool_updates(config.INSTALL_DIR, self, dcbot_core=self.dcbot.extension_installed())
        if self.settings.get_bool("renew_check_button"):
            check_for_updates_async(self, manual=False)
        shell_icons.refresh_if_updated(self.settings)      # 剛更新完：讓桌面捷徑換成新圖示

    # --- 頁面 ---

    @property
    def animations(self):
        return self.settings.get_bool("animations")

    def show(self, name):
        page = self.pages[name]
        if self.current_page is not page:
            previous = self.current_page
            # 換頁時先停止內容區的重繪，排版完成後一次畫出來：
            # 不會看到新舊頁面混在一起、玻璃滑塊比頁面先出現的閃爍
            frozen = previous is not None and self.winfo_viewable() and self._freeze_content(True)
            try:
                page.place(relx=0, rely=0, relwidth=1, relheight=1, x=0)
                if previous is not None:
                    self._park(previous)
                self.current_page = page
                if frozen:
                    self.update_idletasks()
                    for chip in list(self.backdrop.chips):     # 玻璃滑塊照排版好的位置先放好
                        chip.update()
            finally:
                if frozen:
                    self._freeze_content(False)
            self.sidebar.set_active(name, animate=self.animations and previous is not None)
            self.player_bar.refresh()
        page.on_show()

    def _freeze_content(self, freeze):
        """暫停 / 恢復內容區（與背景視窗）的重繪（WM_SETREDRAW）。成功時回傳 True。

        恢復時先把內容區整個塗成透明色（看到的是乾淨的毛玻璃），再讓新頁面畫上去：
        Tk 是一個元件一個元件畫的，不先清掉的話，舊頁面的殘影會和新頁面疊在一起閃一下。"""
        try:
            import ctypes
            from ctypes import wintypes
            user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
            user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
            user32.GetDCEx.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.DWORD]
            user32.GetDCEx.restype = wintypes.HDC
            user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
            gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
            user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH]
            gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
            content = self.content.winfo_id()
            hwnds = [content]
            back = getattr(self.backdrop, "window", None)
            if back is not None and back.winfo_exists():
                hwnds.append(back.winfo_id())
            if freeze:
                for hwnd in hwnds:
                    user32.SendMessageW(hwnd, 0x000B, 0, 0)          # WM_SETREDRAW off
                return True
            for hwnd in hwnds:
                user32.SendMessageW(hwnd, 0x000B, 1, 0)
            # 內容區先清成透明色
            r, g, b = (v >> 8 for v in self.winfo_rgb(self.content._apply_appearance_mode(t.GLASS_KEY)))
            brush = gdi32.CreateSolidBrush(r | (g << 8) | (b << 16))
            rect = wintypes.RECT(0, 0, self.content.winfo_width(), self.content.winfo_height())
            hdc = user32.GetDCEx(content, None, 0x0002)           # DCX_CACHE：不避開子視窗，整塊塗掉
            user32.FillRect(hdc, ctypes.byref(rect), brush)
            user32.ReleaseDC(content, hdc)
            gdi32.DeleteObject(brush)
            for hwnd in reversed(hwnds):                          # 背景先畫，再畫內容
                # RDW_INVALIDATE | RDW_ALLCHILDREN | RDW_UPDATENOW
                user32.RedrawWindow(hwnd, None, None, 0x0001 | 0x0080 | 0x0100)
            self.update()
            return True
        except Exception:
            return False

    @staticmethod
    def _park(page):
        """不顯示的頁面移到內容區左邊外面（不 place_forget）：切換頁面時只移動位置，
        不必讓上百個圓角元件重新排版、重畫，切換就不會卡。"""
        page.place(relx=-1, rely=0, relwidth=1, relheight=1, x=-40)

    # --- 視窗出現 / 消失的動畫 ---

    def _fade_in(self):
        """淡入並由下往上浮起一點（最大化時只淡入）。"""
        if not self.animations:
            self.attributes("-alpha", 1.0)
            return
        self.attributes("-alpha", 0.0)
        self.update_idletasks()
        rise = self.state() != "zoomed"
        x, y = self.winfo_x(), self.winfo_y()
        offset = round(WINDOW_RISE_PX * self._get_window_scaling())

        def frame(p):
            self.attributes("-alpha", p)
            if rise:
                self.geometry(f"+{x}+{y + round(offset * (1 - p))}")
        if rise:
            self.geometry(f"+{x}+{y + offset}")
        # 先讓視窗完成第一次繪製（可能比整段動畫還久），再開始計時，否則動畫一出現就已經結束
        self.update()
        motion.Tween(self, WINDOW_FADE_IN_S, frame, key="window")

    def _fade_out(self, on_done):
        if not self.animations:
            on_done()
            return

        def done():
            on_done()
            self.attributes("-alpha", 1.0)
        motion.Tween(self, WINDOW_FADE_OUT_S, lambda p: self.attributes("-alpha", 1 - p), done,
                     easing=motion.ease_in_cubic, key="window")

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
            self.backdrop.enable_drop(DND_TEXT, self._on_drop)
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
            self.pages["queue"].history.mark_dirty()
            if item.result.files:
                self.pages["music"].mark_dirty()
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

    # --- 靈動島的背景工作 ---

    def _desk_tick(self):
        try:
            self._check_clipboard_history()
            for item in self.reminders.due():
                self._queue_alert("提醒", item["text"], [
                    ("延後 5 分", lambda i=item["id"]: self.reminders.snooze(i, 5), False),
                    ("完成", lambda i=item["id"]: self.reminders.remove(i), True)])
            finished = self.focus_timer.tick()
            if finished:
                title = "專注時間結束，休息一下" if finished == self.focus_timer.FOCUS else "休息結束"
                self._queue_alert(title, "要開始下一段嗎？", [
                    ("稍後", lambda: None, False), ("開始", self.focus_timer.start, True)])
            self._agent_tick += 1
            if self._agent_tick % 850 == 0:                 # 約每 10 分鐘清掉太久沒播放的直接播放緩存
                self.music.cleanup_cache()
            if self._agent_tick % 6 == 1:                   # 約每 4 秒檢查一次 AI 助手
                self._check_agents()
            if self._pending_alerts and self.island._alert is None:
                self.island.alert(*self._pending_alerts.pop(0))
        except Exception as error:
            log(f"靈動島背景工作發生錯誤: {error}")
        self.after(700, self._desk_tick)

    def _setting_int(self, key, default):
        try:
            return max(1, int(self.settings.get(key)))
        except (TypeError, ValueError):
            return default

    def apply_focus_lengths(self):
        """設定頁改了專注 / 休息長度：計時沒在跑時立即套用。"""
        timer = self.focus_timer
        timer.lengths = {timer.FOCUS: self._setting_int("focus_minutes", 25) * 60,
                         timer.BREAK: self._setting_int("break_minutes", 5) * 60}
        if not timer.running:
            timer.remaining = timer.lengths[timer.phase]

    def _check_agents(self):
        """更新 AI 助手狀態；完成或需要確認時，靈動島短暫顯示通知。"""
        if not self.settings.get_bool("agent_detect"):
            self.agent_sessions, self._agent_status = [], {}
            return
        self.agent_sessions = agents.scan()
        for session in self.agent_sessions:
            previous = self._agent_status.get(session["key"])
            status = session["status"]
            self._agent_status[session["key"]] = status
            if previous in agents.BUSY and status in (agents.DONE, agents.APPROVAL) \
                    and self.settings.get_bool("agent_notify"):
                verb = "完成了" if status == agents.DONE else "等待你確認"
                self.island.notify_event(f"{session['agent']} {verb}　·　{session['project']}",
                                         "\uE73E" if status == agents.DONE else "\uE7BA")

    def _queue_alert(self, title, text, buttons):
        self._pending_alerts.append((title, text, buttons))

    def _check_clipboard_history(self):
        """剪貼簿內容改變時加入紀錄；新的影片網址交給靈動島提示下載。"""
        sequence = desk.clipboard_sequence()
        if sequence is None or sequence == self._clipboard_seq:
            return
        self._clipboard_seq = sequence
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return
        if self.settings.get_bool("clipboard_history"):
            is_new = self.clipboard_history.add(text)
        else:
            is_new = text != getattr(self, "_last_clip_text", None)
        self._last_clip_text = text
        if (is_new and engine.is_video_page_url(text) and self.island.visible
                and self.island.shows("clipboard")):
            self.island.notify_clip(text.strip())

    def on_close(self):
        """按下視窗的關閉鈕：預設縮到靈動島，程式繼續在背景執行。"""
        if self.settings.get_bool("close_to_island"):
            if self._closing:
                return
            self._closing = True
            self._save_geometry()

            def hide():
                self.withdraw()
                self._closing = False
                self.island.show()
            self._fade_out(hide)
            return
        self.quit_app()

    def show_main(self):
        """從靈動島（或第二次啟動）回到主視窗。"""
        if self.splash is not None:
            return
        self.island.hide()
        if self.winfo_viewable():
            self.bring_to_front()
            return
        if self.animations:
            self.attributes("-alpha", 0.0)
        self.deiconify()
        if self.settings.get_bool("window_zoomed"):
            self.state("zoomed")
        self.bring_to_front()
        self._fade_in()

    def quit_app(self):
        """真正結束程式（有進行中的工作時先確認）。"""
        tools = self.pages.get("tools")
        if ((tools is not None and tools.busy) or self.queue.active) and not self.winfo_viewable():
            self.show_main()                # 確認視窗要有主視窗才看得到
        if tools is not None and tools.busy:
            if not messagebox.askyesno("轉換進行中", "其他工具還在轉換檔案，確定要關閉並取消嗎？"):
                return
            tools.cancel_all()
        if self.queue.active:
            if not messagebox.askyesno("下載進行中", f"還有 {len(self.queue.active)} 個下載尚未完成，確定要關閉並取消嗎？"):
                return
            self.queue.cancel_all()
        if self.winfo_viewable():
            self._save_geometry()
        self.island.hide()
        self.dcbot.shutdown()
        self.video.close()
        self.media_sessions.stop()
        self.music.close()
        self.destroy()


def run():
    App().mainloop()
