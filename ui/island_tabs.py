'''靈動島面板的分頁內容：進行中、剪貼簿、檔案架、小工具、提醒事項。

每個分頁是一個 Frame，顏色取自 island.c（目前的靈動島主題）。
update() 由靈動島定時呼叫；分頁只在內容改變時重建列表，避免每次都重畫。
'''

import io
import os
import subprocess
import time
import tkinter as tk

import customtkinter as ctk

from PIL import Image, ImageDraw
from modules import desk, music  # type: ignore
from ui import theme as t

try:
    from tkinterdnd2 import DND_FILES, COPY
except Exception:
    DND_FILES = COPY = None

# Segoe 圖示字型（Windows 10 MDL2 / Windows 11 Fluent 都有）
ICON_PIN = ""
ICON_PINNED = ""
ICON_COPY = ""
ICON_CLOSE = ""
ICON_FILE = ""
ICON_FOLDER = ""
ICON_OPEN = ""
ICON_CLOCK = ""
ICON_CLIPBOARD = ""
ICON_SHELF = ""
ICON_WIDGETS = ""
ICON_BELL = ""
ICON_ACTIVITY = ""
ICON_HOME = ""
ICON_POWER = ""
ICON_ROBOT = "\uE99A"

LIST_WIDTH = 380            # 列表文字可用寬度上限（邏輯像素）


def cover_image(data, size, radius):
    """其他程式提供的縮圖 → 置中裁成正方形、圓角的 CTkImage；圖片壞掉時回傳 None。"""
    try:
        picture = Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        return None
    side = min(picture.size)
    left, top = (picture.width - side) // 2, (picture.height - side) // 2
    pixels = size * 3                                   # 高解析度螢幕也清楚
    picture = picture.crop((left, top, left + side, top + side)).resize((pixels, pixels), Image.LANCZOS)
    mask = Image.new("L", (pixels * 2, pixels * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, pixels * 2 - 1, pixels * 2 - 1), radius * 6, fill=255)
    picture.putalpha(mask.resize((pixels, pixels), Image.LANCZOS))
    return ctk.CTkImage(picture, size=(size, size))


def _ellipsize(island, text, size, width, bold=False):
    return island.fit(text.replace("\n", " ").replace("\r", " "), size, width, bold)


class IslandTab(ctk.CTkFrame):
    name = ""
    icon = ""

    def __init__(self, master, island):
        super().__init__(master, fg_color=island.c["bg"], corner_radius=0, bg_color=island.c["bg"])
        self.island = island
        self.app = island.app
        self.c = island.c

    # --- 共用元件 ---

    def label(self, master, text="", size=12, muted=False, bold=False, **kwargs):
        return ctk.CTkLabel(master, text=text, font=(t.FONT_FAMILY, size, "bold" if bold else "normal"),
                            text_color=self.c["muted"] if muted else self.c["text"], **kwargs)

    def icon_button(self, master, icon, command, size=26, active=False):
        button = ctk.CTkButton(master, text=icon, font=t.icon_font(12 if size < 30 else 15), width=size, height=size,
                               corner_radius=size // 2, command=command,
                               fg_color=self.c["button"] if active else "transparent", hover_color=self.c["hover"],
                               text_color=self.island.accent if active else self.c["text"])
        return button

    def text_button(self, master, text, command, primary=False, width=72):
        if primary:
            fg, text_color, hover = self.island.accent, self.island.accent_text, self.island.accent_hover
        else:
            fg, text_color, hover = self.c["button"], self.c["text"], self.c["hover"]
        return ctk.CTkButton(master, text=text, font=(t.FONT_FAMILY, 12), width=width, height=26, corner_radius=13,
                             fg_color=fg, hover_color=hover, text_color=text_color, command=command)

    def row_frame(self, master):
        return ctk.CTkFrame(master, fg_color=self.c["row"], corner_radius=10)

    def section_header(self, title, action_text=None, action=None):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=4, pady=(0, 6))
        self.label(header, title, 12, muted=True).pack(side="left")
        if action_text:
            link = self.label(header, action_text, 11, muted=True, cursor="hand2")
            link.pack(side="right")
            link.bind("<Button-1>", lambda _e: action())
        return header

    def update(self):
        """定時呼叫：更新內容。"""


# ---------------------------------------------------------------------------
# 進行中
# ---------------------------------------------------------------------------

class NowTab(IslandTab):
    name = "進行中"
    icon = ICON_ACTIVITY

    def __init__(self, master, island):
        super().__init__(master, island)
        c = self.c
        # 標題列：先放右邊的按鈕，標題才不會把按鈕擠出去
        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.pack(fill="x")
        self.controls = ctk.CTkFrame(self.header, fg_color="transparent")
        for icon, command, size in ((t.Icon.PREVIOUS, lambda: self._control("previous"), 30),
                                    (t.Icon.PLAY, lambda: self._control("toggle"), 34),
                                    (t.Icon.NEXT, lambda: self._control("next"), 30)):
            button = self.icon_button(self.controls, icon, command, size=size)
            button.configure(font=t.icon_font(15 if size < 34 else 17))
            button.pack(side="left", padx=2)
            if icon == t.Icon.PLAY:
                self.play_button = button
        # 關閉播放：只有本程式的歌才有（其他程式的播放不歸我們關）
        self.stop_button = self.icon_button(self.controls, t.Icon.CLOSE, self._stop_playback, size=30)
        self.stop_button.configure(font=t.icon_font(13), text_color=c["muted"])
        self.big_icon = self.label(self.header, t.Icon.MUSIC, width=36, height=36, fg_color=c["button"],
                                   corner_radius=8)
        self.big_icon.configure(font=t.icon_font(18))
        self.big_icon.pack(side="left", padx=(0, 10))
        self._cover = (None, None)               # (其他程式那首歌的 key, CTkImage)
        titles = ctk.CTkFrame(self.header, fg_color="transparent")
        titles.pack(side="left", fill="x", expand=True)
        self.title_label = self.label(titles, "", 14, bold=True, anchor="w")
        self.title_label.pack(fill="x")
        self.sub_label = self.label(titles, "", 11, muted=True, anchor="w")
        self.sub_label.pack(fill="x")

        self.music_row = ctk.CTkFrame(self, fg_color="transparent")
        self.time_label = self.label(self.music_row, "", 10, muted=True, width=38)
        self.time_label.pack(side="left")
        self.music_bar = ctk.CTkProgressBar(self.music_row, height=4, corner_radius=2, fg_color=c["track"])
        self.music_bar.pack(side="left", fill="x", expand=True, padx=6)
        self.music_bar.bind("<Button-1>", self._seek_click)
        self.length_label = self.label(self.music_row, "", 10, muted=True, width=38)
        self.length_label.pack(side="left")

        self.download_row, self.download_text, self.download_bar = self._progress_row(t.Icon.DOWNLOAD)
        self.download_button = self.text_button(self.download_row, "全部暫停", self._toggle_downloads)
        self.download_button.grid(row=0, column=2, rowspan=2, padx=(6, 8))
        self.tool_row, self.tool_text, self.tool_bar = self._progress_row(t.Icon.TOOLS)

        self.clip_row = self.row_frame(self)
        glyph = self.label(self.clip_row, t.Icon.PASTE, width=20)
        glyph.configure(font=t.icon_font(13))
        glyph.pack(side="left", padx=(10, 4), pady=4)
        self.label(self.clip_row, "偵測到 YouTube 網址", 12, anchor="w").pack(side="left", fill="x", expand=True)
        self.text_button(self.clip_row, "下載", self.island.download_clipboard, primary=True, width=56).pack(
            side="right", padx=6, pady=4)

        self.sections = [self.music_row, self.download_row, self.tool_row, self.clip_row]
        for bar in (self.music_bar, self.download_bar, self.tool_bar):
            bar.configure(progress_color=self.island.accent)
            bar.set(0)

    def _set_icon(self, glyph, external=None):
        """左邊的大圖示：其他程式有提供縮圖就顯示縮圖，否則顯示圖示。"""
        image = None
        if external is not None and external.get("thumbnail"):
            if self._cover[0] != external["key"]:
                self._cover = (external["key"], cover_image(external["thumbnail"], 36, 8))
            image = self._cover[1]
        if image is not None:
            if self.big_icon.cget("image") is not image:
                self.big_icon.configure(image=image, text="", fg_color="transparent")
        elif self.big_icon.cget("image") is not None or self.big_icon.cget("text") != glyph:
            self.big_icon.configure(image=None, text=glyph, fg_color=self.c["button"])

    def _stop_playback(self):
        """關閉本程式的播放：停止並清掉正在播放的歌，面板回到時間（或其他程式的播放）。"""
        self.app.music.stop()
        self.island.refresh()

    def _control(self, action):
        """播放控制：面板顯示的是其他程式（Spotify、瀏覽器…）就控制它，否則控制本程式。"""
        if self.app.video.summary() is None and self.island.external(paused=True) is not None:
            getattr(self.app.media_sessions, action)()
            return
        {"previous": self.app.music.previous, "next": self.app.music.next,
         "toggle": self.app.music.toggle_pause}[action]()

    def _progress_row(self, icon):
        row = self.row_frame(self)
        row.grid_columnconfigure(1, weight=1)
        glyph = self.label(row, icon, width=20)
        glyph.configure(font=t.icon_font(13))
        glyph.grid(row=0, column=0, rowspan=2, padx=(10, 6), pady=6)
        text = self.label(row, "", 12, anchor="w", height=18)
        text.grid(row=0, column=1, sticky="ew", pady=(6, 0))
        bar = ctk.CTkProgressBar(row, height=4, corner_radius=2, fg_color=self.c["track"])
        bar.grid(row=1, column=1, sticky="ew", pady=(4, 8), padx=(0, 10))
        return row, text, bar

    def _toggle_downloads(self):
        page = self.app.pages["queue"]
        info = self.island.downloads()
        if info and info[2]:
            page._resume_all()
        else:
            page._pause_all()

    def _seek_click(self, event):
        _, duration = self.app.music.position()
        width = self.music_bar.winfo_width()
        if duration and width:
            self.app.music.seek(max(0.0, min(1.0, event.x / width)) * duration)

    def update(self):
        island, controller = self.island, self.app.music
        track, video, downloads, tools, clip = (controller.current, self.app.video.summary(), island.downloads(),
                                                island.tools(), island.clip())
        external = island.external(paused=True) if video is None else None    # 本程式在播放時是 None
        show_music = video is None and (track is not None or external is not None)
        local = show_music and external is None
        narrow = (150 if local else 185) if show_music else 330
        if local and not self.stop_button.winfo_manager():
            self.stop_button.pack(side="left", padx=(6, 0))
        elif not local and self.stop_button.winfo_manager():
            self.stop_button.pack_forget()
        if video is not None:
            self._set_icon(t.Icon.MOVIE)
            self.title_label.configure(text=_ellipsize(island, video[0], 14, narrow, True))
            self.sub_label.configure(text=_ellipsize(island, f"正在觀看：{video[1]}", 11, narrow))
        elif external is not None:
            self._set_icon(t.Icon.MUSIC, external)
            self.title_label.configure(text=_ellipsize(island, external["title"], 14, narrow, True))
            self.sub_label.configure(text=_ellipsize(
                island, " · ".join(x for x in (external["artist"], external["app"]) if x), 11, narrow))
            self.play_button.configure(text=t.Icon.PAUSE if external["playing"] else t.Icon.PLAY)
        elif track is not None:
            self._set_icon(t.Icon.MUSIC)
            self.title_label.configure(text=_ellipsize(island, track.title, 14, narrow, True))
            self.sub_label.configure(text=_ellipsize(
                island, " · ".join(x for x in (track.artist, controller.queue.source) if x), 11, narrow))
            self.play_button.configure(text=t.Icon.PAUSE if controller.playing else t.Icon.PLAY)
            position, duration = controller.position()
            self.music_bar.set(position / duration if duration else 0)
            self.time_label.configure(text=music.format_time(position))
            self.length_label.configure(text=music.format_time(duration))
        else:
            self._set_icon(ICON_CLOCK)
            self.title_label.configure(text=time.strftime("%H:%M"))
            self.sub_label.configure(text=island.date_text() + ("　·　目前沒有進行中的工作"
                                                               if not (downloads or tools or clip) else ""))
        if downloads:
            self.download_text.configure(text=_ellipsize(island, downloads[0], 12, 250))
            self.download_bar.set(downloads[1])
            self.download_button.configure(text="全部繼續" if downloads[2] else "全部暫停")
        if tools:
            name, status, fraction = tools
            self.tool_text.configure(text=_ellipsize(island, f"{name}　{status}", 12, 330))
            self.tool_bar.set(fraction)

        if show_music and not self.controls.winfo_manager():
            self.controls.pack(side="right", before=self.big_icon)
        elif not show_music and self.controls.winfo_manager():
            self.controls.pack_forget()
        wanted = {self.music_row: show_music and external is None, self.download_row: bool(downloads),
                  self.tool_row: bool(tools),
                  self.clip_row: bool(clip)}
        if [s for s in self.sections if s.winfo_manager()] != [s for s in self.sections if wanted[s]]:
            for section in self.sections:
                section.pack_forget()
            for section in self.sections:
                if wanted[section]:
                    section.pack(fill="x", padx=6 if section is self.music_row else 0,
                                 pady=(8, 0) if section is self.music_row else (6, 0))


# ---------------------------------------------------------------------------
# 剪貼簿
# ---------------------------------------------------------------------------

class ClipboardTab(IslandTab):
    name = "剪貼簿"
    icon = ICON_CLIPBOARD
    VISIBLE_ROWS = 7

    def __init__(self, master, island):
        super().__init__(master, island)
        self.history = self.app.clipboard_history
        self.section_header("剪貼簿紀錄（只保存在記憶體；釘選的才會記住）", "清除", self._clear)
        self.list = ctk.CTkFrame(self, fg_color="transparent")
        self.list.pack(fill="x")
        self.empty = self.label(self, "複製文字或網址後會出現在這裡", 12, muted=True)
        self._shown = None

    def _clear(self):
        self.history.clear()
        self.update()

    def _copy(self, text):
        self.app.clipboard_clear()
        self.app.clipboard_append(text)
        self.island.flash("已複製")

    def update(self):
        entries = self.history.entries()[:self.VISIBLE_ROWS]
        if entries == self._shown:
            return
        self._shown = list(entries)
        for child in self.list.winfo_children():
            child.destroy()
        if not entries:
            self.empty.pack(pady=(8, 10))
            return
        self.empty.pack_forget()
        for text, pinned in entries:
            row = self.row_frame(self.list)
            row.pack(fill="x", pady=(0, 4))
            buttons = ctk.CTkFrame(row, fg_color="transparent")
            buttons.pack(side="right", padx=(4, 6))
            from ui.pages.download import looks_like_youtube_url
            if looks_like_youtube_url(text):
                self.text_button(buttons, "播放", lambda x=text: self.app.music.play_stream(x), width=48).pack(
                    side="left", padx=2)
                self.text_button(buttons, "下載", lambda x=text: self.island.download_url(x), primary=True,
                                 width=48).pack(side="left", padx=2)
            self.icon_button(buttons, ICON_PINNED if pinned else ICON_PIN,
                             lambda x=text, p=pinned: (self.history.unpin(x) if p else self.history.pin(x),
                                                       self.update()), active=pinned).pack(side="left")
            self.icon_button(buttons, ICON_CLOSE, lambda x=text: (self.history.remove(x), self.update())).pack(
                side="left")
            label = self.label(row, _ellipsize(self.island, text, 12, 250), 12, anchor="w", cursor="hand2")
            label.pack(side="left", fill="x", expand=True, padx=(10, 4), pady=6)
            label.bind("<Button-1>", lambda _e, x=text: self._copy(x))


# ---------------------------------------------------------------------------
# 檔案架
# ---------------------------------------------------------------------------

class ShelfTab(IslandTab):
    name = "檔案架"
    icon = ICON_SHELF
    VISIBLE_ROWS = 6

    def __init__(self, master, island):
        super().__init__(master, island)
        self.shelf = self.app.file_shelf
        self.section_header("檔案架（把檔案拖到靈動島放著，之後可以拖出去）", "清空", self._clear)
        self.list = ctk.CTkFrame(self, fg_color="transparent")
        self.list.pack(fill="x")
        self.empty = self.label(self, "把檔案或資料夾拖到這裡", 12, muted=True, height=64,
                                fg_color=self.c["row"], corner_radius=10)
        self._shown = None
        self.menu = tk.Menu(self, tearoff=0)

    def _clear(self):
        self.shelf.clear()
        self.update()

    def _convert_menu(self, path, widget):
        tools = self.app.pages["tools"]
        ext = os.path.splitext(path)[1].lower()
        self.menu.delete(0, "end")
        cards = []
        if ext in tools.audio_card.extensions or os.path.isdir(path):
            cards.append(("擷取音訊", tools.audio_card))
        if ext in tools.video_card.extensions or os.path.isdir(path):
            cards.append(("轉成相容格式（H.264）", tools.video_card))
        if ext in tools.word_card.extensions or os.path.isdir(path):
            cards.append(("Word ⇄ PDF", tools.word_card))
        for label, card in cards:
            self.menu.add_command(label=label, command=lambda c=card: self._send_to(c, path))
        if not cards:
            self.menu.add_command(label="沒有可用的轉換", state="disabled")
        self.menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def _send_to(self, card, path):
        card.add_files([path])
        self.app.show_main()
        self.app.show("tools")

    def _setup_drag_out(self, widget, path):
        """把檔案從靈動島拖到其他程式（檔案總管、聊天軟體…）。"""
        if DND_FILES is None or not self.app.dnd_enabled:
            return
        try:
            widget.drag_source_register(1, DND_FILES)
            widget.dnd_bind("<<DragInitCmd>>", lambda _e, p=path: (COPY, DND_FILES, (p,)))
        except Exception:
            pass

    def update(self):
        self.shelf.prune()
        files = self.shelf.files[:self.VISIBLE_ROWS]
        if files == self._shown:
            return
        self._shown = list(files)
        for child in self.list.winfo_children():
            child.destroy()
        if not files:
            self.empty.pack(fill="x", pady=(0, 6))
            return
        self.empty.pack_forget()
        for path in files:
            row = self.row_frame(self.list)
            row.pack(fill="x", pady=(0, 4))
            buttons = ctk.CTkFrame(row, fg_color="transparent")
            buttons.pack(side="right", padx=(4, 6))
            self.icon_button(buttons, ICON_OPEN, lambda p=path: os.startfile(p)).pack(side="left")
            self.icon_button(buttons, ICON_FOLDER,
                             lambda p=path: subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])).pack(
                side="left")
            convert = self.icon_button(buttons, t.Icon.TOOLS, None)
            convert.configure(command=lambda p=path, w=convert: self._convert_menu(p, w))
            convert.pack(side="left")
            self.icon_button(buttons, ICON_CLOSE, lambda p=path: (self.shelf.remove(p), self.update())).pack(
                side="left")
            glyph = self.label(row, ICON_FOLDER if os.path.isdir(path) else ICON_FILE, width=22)
            glyph.configure(font=t.icon_font(14))
            glyph.pack(side="left", padx=(10, 4), pady=6)
            name = self.label(row, _ellipsize(self.island, os.path.basename(path) or path, 12, 220), 12,
                              anchor="w", cursor="fleur")
            name.pack(side="left", fill="x", expand=True, padx=(0, 4))
            for widget in (glyph, name):
                self._setup_drag_out(widget, path)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

class WidgetsTab(IslandTab):
    name = "小工具"
    icon = ICON_WIDGETS

    def __init__(self, master, island):
        super().__init__(master, island)
        self.stats = desk.SystemStats()
        self.stats.cpu()
        self.stats.gpu()
        self._last_stats = 0.0
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="x")
        grid.grid_columnconfigure((0, 1, 2), weight=1, uniform="cards")

        clock = self._card(grid, 0)
        self.clock_label = self.label(clock, "", 26, bold=True)
        self.clock_label.pack(pady=(14, 0))
        self.date_label = self.label(clock, "", 11, muted=True)
        self.date_label.pack(pady=(0, 12))

        stats = self._card(grid, 1)
        self.cpu_label = self.label(stats, "CPU", 11, muted=True, anchor="w")
        self.cpu_label.pack(fill="x", padx=12, pady=(10, 2))
        self.cpu_bar = ctk.CTkProgressBar(stats, height=5, corner_radius=3, fg_color=self.c["track"],
                                          progress_color=self.island.accent)
        self.cpu_bar.pack(fill="x", padx=12)
        self.gpu_label = self.label(stats, "GPU", 11, muted=True, anchor="w")
        self.gpu_label.pack(fill="x", padx=12, pady=(6, 2))
        self.gpu_bar = ctk.CTkProgressBar(stats, height=5, corner_radius=3, fg_color=self.c["track"],
                                          progress_color=self.island.accent)
        self.gpu_bar.pack(fill="x", padx=12)
        self.ram_label = self.label(stats, "記憶體", 11, muted=True, anchor="w")
        self.ram_label.pack(fill="x", padx=12, pady=(6, 2))
        self.ram_bar = ctk.CTkProgressBar(stats, height=5, corner_radius=3, fg_color=self.c["track"],
                                          progress_color=self.island.accent)
        self.ram_bar.pack(fill="x", padx=12, pady=(0, 10))

        focus = self._card(grid, 2)
        self.focus_phase = self.label(focus, "", 11, muted=True)
        self.focus_phase.pack(pady=(10, 0))
        self.focus_time = self.label(focus, "", 22, bold=True)
        self.focus_time.pack()
        buttons = ctk.CTkFrame(focus, fg_color="transparent")
        buttons.pack(pady=(2, 10))
        self.focus_button = self.icon_button(buttons, t.Icon.PLAY, self._toggle_focus, size=28, active=True)
        self.focus_button.pack(side="left", padx=2)
        self.icon_button(buttons, t.Icon.RETRY, self._reset_focus, size=28).pack(side="left", padx=2)

    def _card(self, master, column):
        card = self.row_frame(master)
        card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 3, 0 if column == 2 else 3))
        return card

    def _toggle_focus(self):
        timer = self.app.focus_timer
        timer.pause() if timer.running else timer.start()
        self.update()

    def _reset_focus(self):
        self.app.focus_timer.reset()
        self.update()

    def update(self):
        self.clock_label.configure(text=time.strftime("%H:%M"))
        self.date_label.configure(text=self.island.date_text())
        now = time.monotonic()
        if now - self._last_stats > 1.0:
            self._last_stats = now
            cpu = self.stats.cpu()
            mem, used, total = self.stats.memory()
            self.cpu_label.configure(text=f"CPU　{cpu:.0f}%")
            self.cpu_bar.set(cpu / 100)
            gpu = self.stats.gpu()
            self.gpu_label.configure(text=f"GPU　{gpu:.0f}%" if gpu is not None else "GPU　無法讀取")
            self.gpu_bar.set((gpu or 0) / 100)
            self.ram_label.configure(text=f"記憶體　{used:.1f} / {total:.0f} GB")
            self.ram_bar.set(mem / 100)
        timer = self.app.focus_timer
        minutes, seconds = divmod(int(round(timer.remaining)), 60)
        self.focus_time.configure(text=f"{minutes:02d}:{seconds:02d}")
        phase = "專注" if timer.phase == timer.FOCUS else "休息"
        self.focus_phase.configure(text=f"{phase}{'中' if timer.running else '（已暫停）' if timer.fraction else ''}")
        self.focus_button.configure(text=t.Icon.PAUSE if timer.running else t.Icon.PLAY)


# ---------------------------------------------------------------------------
# 提醒事項
# ---------------------------------------------------------------------------

class RemindersTab(IslandTab):
    name = "提醒"
    icon = ICON_BELL
    VISIBLE_ROWS = 5

    def __init__(self, master, island):
        super().__init__(master, island)
        self.reminders = self.app.reminders
        form = ctk.CTkFrame(self, fg_color="transparent")
        form.pack(fill="x")
        entry_style = dict(height=30, font=(t.FONT_FAMILY, 12), fg_color=self.c["row"], border_width=0,
                           text_color=self.c["text"], placeholder_text_color=self.c["muted"])
        self.text_entry = ctk.CTkEntry(form, placeholder_text="要提醒什麼？", **entry_style)
        self.text_entry.pack(side="left", fill="x", expand=True)
        self.time_entry = ctk.CTkEntry(form, placeholder_text="10 或 14:30", width=96, **entry_style)
        self.time_entry.pack(side="left", padx=6)
        self.text_button(form, "新增", self._add, primary=True, width=56).pack(side="left")
        for entry in (self.text_entry, self.time_entry):
            entry.bind("<Return>", lambda _e: self._add())

        chips = ctk.CTkFrame(self, fg_color="transparent")
        chips.pack(fill="x", pady=(6, 6))
        for label, minutes in (("5 分", 5), ("15 分", 15), ("30 分", 30), ("1 小時", 60)):
            self.text_button(chips, label, lambda m=minutes: self._set_minutes(m), width=58).pack(side="left",
                                                                                                padx=(0, 4))
        self.error = self.label(chips, "", 11, muted=True)
        self.error.pack(side="left", padx=6)

        self.list = ctk.CTkFrame(self, fg_color="transparent")
        self.list.pack(fill="x")
        self.empty = self.label(self, "還沒有提醒。數字＝幾分鐘後，14:30＝今天的時刻", 11, muted=True)
        self._shown = None

    def _set_minutes(self, minutes):
        self.time_entry.delete(0, "end")
        self.time_entry.insert(0, str(minutes))

    def _add(self):
        due = desk.parse_time(self.time_entry.get())
        if due is None:
            self.error.configure(text="時間格式：10 或 14:30")
            return
        self.reminders.add(self.text_entry.get(), due)
        self.text_entry.delete(0, "end")
        self.time_entry.delete(0, "end")
        self.error.configure(text="")
        self.island.focus_set()
        self.update()

    def update(self):
        items = self.reminders.upcoming()[:self.VISIBLE_ROWS]
        minute = int(time.time() // 30)
        key = [(r["id"], r["due"]) for r in items] + [minute]
        if key == self._shown:
            return
        self._shown = key
        for child in self.list.winfo_children():
            child.destroy()
        if not items:
            self.empty.pack(pady=(2, 6))
            return
        self.empty.pack_forget()
        for item in items:
            row = self.row_frame(self.list)
            row.pack(fill="x", pady=(0, 4))
            self.icon_button(row, ICON_CLOSE, lambda i=item["id"]: (self.reminders.remove(i), self.update())).pack(
                side="right", padx=(4, 6))
            left = max(0, int((item["due"] - time.time()) // 60))
            when = time.strftime("%H:%M", time.localtime(item["due"]))
            self.label(row, f"{when}　{left} 分後" if left < 600 else when, 11, muted=True).pack(side="right")
            self.label(row, _ellipsize(self.island, item["text"], 12, 220), 12, anchor="w").pack(
                side="left", fill="x", expand=True, padx=10, pady=6)


# ---------------------------------------------------------------------------
# AI 助手
# ---------------------------------------------------------------------------

class AgentsTab(IslandTab):
    name = "AI 助手"
    icon = ICON_ROBOT

    def __init__(self, master, island):
        super().__init__(master, island)
        self.section_header("AI 助手（Claude Code、Codex；只讀取狀態，不讀對話內容）")
        self.list = ctk.CTkFrame(self, fg_color="transparent")
        self.list.pack(fill="x")
        self.empty = self.label(self, "最近 15 分鐘沒有偵測到 AI 助手在工作", 12, muted=True)
        self._shown = None

    def update(self):
        from modules import agents
        sessions = self.app.agent_sessions
        key = [(s["key"], s["status"], int(s["age"] // 60)) for s in sessions]
        if key == self._shown:
            return
        self._shown = key
        for child in self.list.winfo_children():
            child.destroy()
        if not sessions:
            self.empty.pack(pady=(4, 8))
            return
        self.empty.pack_forget()
        for session in sessions:
            busy = session["status"] in agents.BUSY
            row = self.row_frame(self.list)
            row.pack(fill="x", pady=(0, 4))
            dot = self.label(row, "●", 12, width=18)
            dot.configure(text_color=self.island.accent if busy else
                          ("#E8B04B" if session["status"] == agents.APPROVAL else self.c["muted"]))
            dot.pack(side="left", padx=(10, 2), pady=8)
            texts = ctk.CTkFrame(row, fg_color="transparent")
            texts.pack(side="left", fill="x", expand=True)
            self.label(texts, _ellipsize(self.island, session["project"], 13, 220), 13, bold=True,
                       anchor="w").pack(fill="x", pady=(6, 0))
            self.label(texts, session["agent"], 11, muted=True, anchor="w").pack(fill="x", pady=(0, 6))
            right = ctk.CTkFrame(row, fg_color="transparent")
            right.pack(side="right", padx=10)
            self.label(right, session["text"], 12, anchor="e").pack(anchor="e")
            self.label(right, agents.age_text(session["age"]), 10, muted=True, anchor="e").pack(anchor="e")


TABS = [NowTab, ClipboardTab, ShelfTab, WidgetsTab, RemindersTab, AgentsTab]
