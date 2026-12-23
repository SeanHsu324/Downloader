'''音樂頁：左側歌單、右側歌曲列表。'''

import os
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import customtkinter as ctk

import webbrowser

from modules import download as engine  # type: ignore
from modules import music  # type: ignore
from ui import dialogs
from ui import theme as t
from ui.widgets import Page, ToolTip, icon_button, menu_button

VIEW_ALL = ("all", None)
VIEW_FAVORITES = ("favorites", None)
VIEW_STREAMS = ("streams", None)
ICON_GLOBE = "\uE774"
FAV_ON, FAV_OFF = "♥", "♡"      # 清單用一般字型，不能用圖示字型
LIST_COLORS = {  # (背景, 文字, 次要文字, 標題列背景, 選取列)：背景是透明色，透出毛玻璃
    "Dark": (t.GLASS_KEY[1], t.NAV_TEXT[1], t.MUTED_TEXT[1], t.GLASS_KEY[1], "#2A3239"),
    "Light": (t.GLASS_KEY[0], t.NAV_TEXT[0], t.MUTED_TEXT[0], t.GLASS_KEY[0], "#FFFFFF"),
}
LIST_FONT = (t.FONT_FAMILY, 12)
CELL_PADDING = 14                # 欄位文字右側保留的空白（像素）


class PlaylistItem(ctk.CTkFrame):
    """左側的一個清單項目。"""

    def __init__(self, master, page, view, icon, label):
        super().__init__(master, fg_color="transparent", corner_radius=t.PILL, height=36, cursor="hand2")
        self.page, self.view = page, view
        self.pack_propagate(False)
        self.icon_label = ctk.CTkLabel(self, text=icon, font=t.icon_font(14), width=24)
        self.icon_label.pack(side="left", padx=(10, 4))
        self.text_label = ctk.CTkLabel(self, text=label, font=t.FONT_BODY, anchor="w")
        self.text_label.pack(side="left", fill="x", expand=True, padx=(0, 16))   # 不蓋住右側圓角
        for widget in (self, self.icon_label, self.text_label):
            widget.bind("<Button-1>", lambda _e: page.select_view(view))
            widget.bind("<Enter>", lambda _e: self._hover(True))
            widget.bind("<Leave>", lambda _e: self._hover(False))
            if view[0] == "playlist":
                widget.bind("<Button-3>", lambda e: page.playlist_menu(e, view[1]))
        self.hovered = False

    def _hover(self, value):
        self.hovered = value
        self.refresh()

    def refresh(self):
        fg, _, _ = self.page.theme.colors
        active = self.page.view == self.view
        self.configure(fg_color=t.NAV_ACTIVE if active else (t.NAV_HOVER if self.hovered else "transparent"))
        self.icon_label.configure(text_color=fg if active else t.MUTED_TEXT)
        self.text_label.configure(text_color=t.NAV_TEXT)


class MusicPage(Page):
    title = "音樂"
    subtitle = "播放下載資料夾中的音樂與影片（MP4 只播放聲音）、直接播放網址，也可以建立自己的歌單"

    def __init__(self, app):
        super().__init__(app)
        self.controller = app.music
        self.library = app.music.library
        self.view = VIEW_ALL
        self.rows = {}            # 列 id → 路徑
        self._scanned = False
        self._scanning = False
        self._drag = None

        menu_button(self.actions, self.theme, [("重新掃描", self.rescan),
                                               ("音樂資料夾…", self.manage_folders)]).pack(side="right")

        self.body.grid_columnconfigure(1, weight=1)
        self.body.grid_rowconfigure(0, weight=1)

        # --- 左：清單 ---
        self.side = ctk.CTkFrame(self.body, fg_color=t.GLASS_CARD, border_width=1, border_color=t.GLASS_BORDER, corner_radius=t.CARD_RADIUS, width=220)
        self.side.grid(row=0, column=0, sticky="nsw", padx=(0, 14))
        self.side.grid_propagate(False)
        self.side_list = ctk.CTkScrollableFrame(self.side, fg_color="transparent", width=184)
        self.side_list.pack(fill="both", expand=True, padx=6, pady=10)

        # --- 右：歌曲 ---
        right = ctk.CTkFrame(self.body, fg_color=t.GLASS_CARD, border_width=1, border_color=t.GLASS_BORDER, corner_radius=t.CARD_RADIUS)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(right, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 8))
        self.view_title = ctk.CTkLabel(header, text="", font=t.FONT_H2, anchor="w")
        self.view_title.pack(side="left")
        self.count_label = ctk.CTkLabel(header, text="", font=t.FONT_SMALL, text_color=t.MUTED_TEXT)
        self.count_label.pack(side="left", padx=10)
        # 不用 textvariable：CTkEntry 綁定變數時不會顯示提示文字
        self.search = ctk.CTkEntry(header, placeholder_text="搜尋", width=160, height=32)
        self.search.bind("<KeyRelease>", lambda _e: self.fill_list())
        self.search.pack(side="right")
        icon_button(header, self.theme, t.Icon.SHUFFLE, lambda: self.play_view(shuffle=True), "隨機播放",
                    size=34, accent=False).pack(side="right", padx=(6, 10))
        play_all = icon_button(header, self.theme, None, lambda: self.play_view(), text=f"播放", size=34)
        play_all.configure(width=84)
        play_all.pack(side="right")

        # 直接播放：貼上網址（只在「直接播放」顯示）
        self.url_row = ctk.CTkFrame(right, fg_color="transparent")
        self.url_row.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 10))
        self.url_row.grid_columnconfigure(0, weight=1)
        self.url_entry = ctk.CTkEntry(self.url_row, height=34,
                                      placeholder_text="貼上影片或播放清單網址，YouTube 或其他網站都可以（只播放聲音）")
        self.url_entry.grid(row=0, column=0, sticky="ew")
        self.url_entry.bind("<Return>", lambda _e: self.add_url(play=True))
        self.url_entry.bind("<KeyRelease>", lambda _e: self._update_url_buttons(), add="+")
        self.url_entry.bind("<Button-3>", lambda _e: self.paste_url())
        ToolTip(self.url_entry, "按 Enter 加入並播放；右鍵貼上")
        self.url_add = icon_button(self.url_row, self.theme, t.Icon.ADD, lambda: self.add_url(play=False),
                                   "只加入清單", size=34, accent=False)
        self.url_add.grid(row=0, column=2, padx=(8, 0))
        self.url_play = icon_button(self.url_row, self.theme, None, lambda: self.add_url(play=True),
                                    text="加入並播放", size=34)
        self.url_play.configure(width=110)
        self.url_play.grid(row=0, column=3, padx=(6, 0))
        self.url_status = ctk.CTkLabel(self.url_row, text="", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w")
        self.url_status.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        self.url_row.grid_remove()
        self._resolving = False

        list_frame = ctk.CTkFrame(right, fg_color="transparent")
        list_frame.grid(row=2, column=0, sticky="nsew", padx=(10, 4), pady=(0, 10))
        list_frame.grid_columnconfigure(0, weight=1)
        list_frame.grid_rowconfigure(0, weight=1)
        self.style = ttk.Style(self)
        self.tree = ttk.Treeview(list_frame, columns=("fav", "title", "artist", "type", "length"), show="headings",
                                 style="Music.Treeview", selectmode="extended")
        for column, text, width, anchor, stretch in (
                ("fav", "", 34, "center", False), ("title", "標題", 280, "w", True),
                ("artist", "演出者", 140, "w", True), ("type", "格式", 56, "center", False),
                ("length", "長度", 64, "e", False)):
            self.tree.heading(column, text=text, anchor=anchor)
            self.tree.column(column, width=width, minwidth=width if not stretch else 80, anchor=anchor,
                             stretch=stretch)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ctk.CTkScrollbar(list_frame, command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.empty_label = ctk.CTkLabel(list_frame, text="", font=t.FONT_BODY, text_color=t.MUTED_TEXT,
                                        justify="center")

        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Return>", lambda _e: self.play_selected())
        self.tree.bind("<Button-1>", self._on_click, add="+")
        self.tree.bind("<B1-Motion>", self._on_drag)
        self.tree.bind("<Configure>", lambda _e: self.after_idle(self._refit), add="+")
        self._list_font = None
        self._full_text = {}
        self.tree.bind("<ButtonRelease-1>", self._on_drop)
        self.tree.bind("<ButtonRelease-1>", lambda _e: self.after_idle(self._refit), add="+")   # 拖曳欄寬後
        self.tree.bind("<Button-3>", self._on_right_click)
        self.tree.bind("<space>", lambda _e: (self.controller.toggle_pause(), "break")[1])

        self.menu = self.theme.menu(tk.Menu(self, tearoff=0))
        self.add_menu = self.theme.menu(tk.Menu(self.menu, tearoff=0))

        self.controller.add_listener(self._on_player_change)
        self.theme.on_apply(self._apply_theme)
        self._playing_path = None
        self.build_side()

    # --- 外觀 ---

    def _apply_theme(self):
        mode = ctk.get_appearance_mode()
        bg, fg, muted, head, selected = LIST_COLORS.get(mode, LIST_COLORS["Dark"])
        accent, accent_text, _ = self.theme.colors
        self.style.theme_use("clam") if self.style.theme_use() != "clam" else None
        self.style.configure("Music.Treeview", background=bg, fieldbackground=bg, foreground=fg, rowheight=36,
                             borderwidth=0, font=LIST_FONT)
        self.style.configure("Music.Treeview.Heading", background=head, foreground=muted, relief="flat",
                             borderwidth=0, font=(t.FONT_FAMILY, 11))
        self.style.map("Music.Treeview.Heading", background=[("active", head)])
        self.style.map("Music.Treeview", background=[("selected", selected)], foreground=[("selected", fg)])
        self.style.layout("Music.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        self.tree.tag_configure("playing", foreground=accent)
        self.tree.tag_configure("missing", foreground=muted)
        if hasattr(self, "items"):
            for item in self.items:
                item.refresh()

    # --- 左側清單 ---

    def build_side(self):
        for child in self.side_list.winfo_children():
            child.destroy()
        self.items = [
            PlaylistItem(self.side_list, self, VIEW_ALL, t.Icon.MUSIC, "全部歌曲"),
            PlaylistItem(self.side_list, self, VIEW_FAVORITES, t.Icon.HEART, "最愛"),
            PlaylistItem(self.side_list, self, VIEW_STREAMS, ICON_GLOBE, "直接播放"),
        ]
        for item in self.items:
            item.pack(fill="x", pady=1)
        ctk.CTkLabel(self.side_list, text="我的歌單", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w").pack(
            fill="x", padx=12, pady=(12, 2))
        for playlist in self.library.playlists:
            item = PlaylistItem(self.side_list, self, ("playlist", playlist["name"]), t.Icon.LIST, playlist["name"])
            item.pack(fill="x", pady=1)
            self.items.append(item)
        new = ctk.CTkLabel(self.side_list, text="＋ 新增歌單", font=t.FONT_BODY, anchor="w", cursor="hand2",
                           text_color=t.MUTED_TEXT)
        new.pack(fill="x", padx=14, pady=(6, 0))
        new.bind("<Button-1>", lambda _e: self.new_playlist())
        for item in self.items:
            item.refresh()

    def select_view(self, view):
        self.view = view
        if self.search.get():
            self.search.delete(0, "end")
            self.focus_set()            # 讓提示文字重新出現
        for item in self.items:
            item.refresh()
        if view == VIEW_STREAMS:
            self.url_row.grid()
            self._update_url_buttons()
        else:
            self.url_row.grid_remove()
        self.fill_list()

    # --- 直接播放 ---

    def _url_ok(self):
        return engine.is_web_url(self.url_entry.get())

    def _update_url_buttons(self):
        enabled = self._url_ok() and not self._resolving
        self.theme.set_enabled(self.url_play, enabled)
        self.url_add.configure(state="normal" if enabled else "disabled")

    def paste_url(self):
        try:
            text = self.clipboard_get().strip()
        except tk.TclError:
            return
        self.url_entry.delete(0, "end")
        self.url_entry.insert(0, text)
        self._update_url_buttons()

    def add_url(self, play):
        if not self._url_ok() or self._resolving:
            if not self._url_ok():
                self.url_status.configure(text="請貼上影片或播放清單的網址")
            return
        self._resolving = True
        self._update_url_buttons()
        self.url_status.configure(text="正在讀取網址資訊…")

        def done(added, error):
            self._resolving = False
            if error:
                self.url_status.configure(text=f"無法加入：{error}")
                self._update_url_buttons()
                return
            self.url_entry.delete(0, "end")
            self._update_url_buttons()
            self.url_status.configure(text=f"已加入 {len(added)} 首" if len(added) > 1 else "已加入")
            if self.view == VIEW_STREAMS:
                self.fill_list()
            if play and added:
                streams = self.library.streams
                self.controller.play_list(list(streams), streams.index(added[0]), "直接播放")
        self.controller.add_urls(self.url_entry.get().strip(), done)

    def remove_streams(self, urls):
        self.library.remove_streams(urls)
        self.fill_list()

    def new_playlist(self, then_add=None):
        name = dialogs.ask_string(self, "新增歌單", "歌單名稱", self.library.unique_name())
        if not name:
            return None
        playlist = self.library.create_playlist(name)
        if playlist is None:
            dialogs.info(self, "新增歌單", "已經有同名的歌單了。")
            return None
        if then_add:
            self.library.add_to_playlist(playlist["name"], then_add)
        self.build_side()
        if not then_add:
            self.select_view(("playlist", playlist["name"]))
        return playlist

    def playlist_menu(self, event, name):
        menu = self.theme.menu(tk.Menu(self, tearoff=0))
        menu.add_command(label="播放", command=lambda: (self.select_view(("playlist", name)), self.play_view()))
        menu.add_command(label="重新命名", command=lambda: self.rename_playlist(name))
        menu.add_separator()
        menu.add_command(label="刪除歌單", command=lambda: self.delete_playlist(name))
        menu.tk_popup(event.x_root, event.y_root)

    def rename_playlist(self, name):
        new = dialogs.ask_string(self, "重新命名歌單", "新的名稱", name)
        if not new or new == name:
            return
        if not self.library.rename_playlist(name, new):
            dialogs.info(self, "重新命名", "名稱不能空白，也不能和其他歌單相同。")
            return
        if self.view == ("playlist", name):
            self.view = ("playlist", new.strip())
        self.build_side()
        self.fill_list()

    def delete_playlist(self, name):
        if dialogs.confirm(self, "刪除歌單", f"確定要刪除「{name}」嗎？\n歌曲檔案不會被刪除。", "刪除", danger=True):
            self.library.delete_playlist(name)
            if self.view == ("playlist", name):
                self.view = VIEW_ALL
            self.build_side()
            self.fill_list()

    # --- 歌曲列表 ---

    def view_paths(self):
        kind, name = self.view
        if kind == "favorites":
            return list(self.library.favorites)
        if kind == "playlist":
            playlist = self.library.playlist(name)
            return list(playlist["items"]) if playlist else []
        if kind == "streams":
            return list(self.library.streams)
        return [track.path for track in self.library.tracks]

    def view_name(self):
        kind, name = self.view
        return {"all": "全部歌曲", "favorites": "最愛", "streams": "直接播放"}.get(kind, name)

    def _fit(self, text, column):
        """依欄寬截斷文字並加上「…」，右側保留空白（Treeview 本身只會直接切掉）。"""
        if self._list_font is None:
            import tkinter.font as tkfont
            self._list_font = tkfont.Font(self, font=LIST_FONT)
        limit = int(self.tree.column(column, "width")) - CELL_PADDING
        font = self._list_font
        if not text or font.measure(text) <= limit:
            return text
        while text and font.measure(text + "…") > limit:
            text = text[:-1]
        return text + "…"

    def _refit(self, _event=None):
        """欄寬改變（視窗縮放、拖曳欄位分隔線）時重新截斷。"""
        for row, (title, artist) in self._full_text.items():
            if self.tree.exists(row):
                self.tree.set(row, "title", self._fit(title, "title"))
                self.tree.set(row, "artist", self._fit(artist, "artist"))

    def fill_list(self):
        self.tree.delete(*self.tree.get_children())
        self.rows = {}
        self._full_text = {}
        query = self.search.get().strip().lower()
        paths = self.view_paths()
        shown = 0
        for path in paths:
            track = self.library.track(path)
            if query and query not in f"{track.title} {track.artist}".lower():
                continue
            tags = []
            url = music.is_url(path)
            if not url and not os.path.isfile(path):
                tags.append("missing")
            elif self._playing_path and os.path.normcase(path) == os.path.normcase(self._playing_path):
                tags.append("playing")
            title = ("▶  " if "playing" in tags else "") + track.title
            row = self.tree.insert("", "end", values=(
                FAV_ON if self.library.is_favorite(path) else FAV_OFF,
                self._fit(title, "title"), self._fit(track.artist, "artist"), self._kind_text(path, track),
                music.format_time(track.duration) if track.duration else "",
            ), tags=tags)
            self.rows[row] = path
            self._full_text[row] = (title, track.artist)
            shown += 1
        self.view_title.configure(text=self.view_name())
        count = f"{len(paths)} 首" if not query else f"{shown} / {len(paths)} 首"
        self.count_label.configure(text=count)
        self._show_empty(len(paths) == 0)

    def _kind_text(self, path, track):
        """格式欄：網址顯示緩存狀態。"""
        if not music.is_url(path):
            return track.ext
        if self.controller.loading == path:
            return "緩衝中"
        if self.controller.cache.is_fetching(path):
            return "緩存中"
        return "已緩存" if self.controller.cache.is_cached(path) else "網路"

    def _show_empty(self, empty):
        if not empty:
            self.empty_label.place_forget()
            return
        kind = self.view[0]
        if kind == "all":
            text = ("正在掃描音樂…" if self._scanning else
                    "下載資料夾中還沒有音樂或影片。\n用「下載」頁下載 MP3 / MP4，或按右上角「音樂資料夾」加入其他資料夾。")
        elif kind == "favorites":
            text = "還沒有最愛的歌曲。\n點歌曲左邊的空白處，或按右鍵「加入最愛」。"
        elif kind == "streams":
            text = ("在上方貼上影片網址，不用下載就能播放聲音。\n"
                    "播放時會暫存在電腦裡，重複播放不用再連線；關閉程式時自動清除。")
        else:
            text = "這個歌單還是空的。\n在「全部歌曲」中選取歌曲，按右鍵「加入歌單」。"
        self.empty_label.configure(text=text)
        self.empty_label.place(relx=0.5, rely=0.4, anchor="center")

    def selected_paths(self):
        return [self.rows[row] for row in self.tree.selection() if row in self.rows]

    # --- 播放 ---

    def play_view(self, shuffle=False, index=0):
        rows = self.tree.get_children()
        paths = [self.rows[row] for row in rows]
        if not paths:
            return
        if shuffle != self.controller.queue.shuffle:
            self.controller.queue.set_shuffle(shuffle)
            self.library.prefs["shuffle"] = shuffle
        if shuffle:
            index = __import__("random").randrange(len(paths))
        self.controller.play_list(paths, index, self.view_name())

    def play_selected(self):
        selection = self.tree.selection()
        if selection:
            rows = list(self.tree.get_children())
            self.controller.play_list([self.rows[row] for row in rows], rows.index(selection[0]), self.view_name())

    def _on_double_click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell":
            self.play_selected()

    def _on_player_change(self):
        track = self.controller.current
        path = track.path if track else None
        state = (path, self.controller.loading, len(self.controller.cache._pending))
        if state != getattr(self, "_player_state", None):
            self._player_state = state
            self._playing_path = path
            if self.app.current_page is self:
                self.fill_list()

    # --- 點擊、拖曳排序、右鍵 ---

    def _on_click(self, event):
        row = self.tree.identify_row(event.y)
        self._drag = None
        if not row:
            return
        if self.tree.identify_column(event.x) == "#1":
            path = self.rows[row]
            self.library.toggle_favorite(path)
            self.tree.set(row, "fav", FAV_ON if self.library.is_favorite(path) else FAV_OFF)
            if self.view == VIEW_FAVORITES:
                self.fill_list()
            return "break"
        if self.view[0] == "playlist" and not self.search.get().strip():
            self._drag = {"row": row, "moved": False}

    def _on_drag(self, event):
        if not self._drag:
            return
        target = self.tree.identify_row(event.y)
        if target and target != self._drag["row"]:
            self.tree.move(self._drag["row"], "", self.tree.index(target))
            self._drag["moved"] = True

    def _on_drop(self, _event):
        if self._drag and self._drag["moved"]:
            playlist = self.library.playlist(self.view[1])
            if playlist:
                playlist["items"] = [self.rows[row] for row in self.tree.get_children()]
                self.library.save()
        self._drag = None

    def _on_right_click(self, event):
        row = self.tree.identify_row(event.y)
        if not row:
            return
        if row not in self.tree.selection():
            self.tree.selection_set(row)
        paths = self.selected_paths()
        self.menu.delete(0, "end")
        self.add_menu.delete(0, "end")
        self.menu.add_command(label="播放", command=self.play_selected)
        for playlist in self.library.playlists:
            self.add_menu.add_command(label=playlist["name"], command=lambda n=playlist["name"]: self.add_to(n, paths))
        if self.library.playlists:
            self.add_menu.add_separator()
        self.add_menu.add_command(label="＋ 新增歌單…", command=lambda: self.new_playlist(then_add=paths))
        self.menu.add_cascade(label="加入歌單", menu=self.add_menu)
        if self.view[0] == "playlist":
            self.menu.add_command(label="從這個歌單移除", command=lambda: self.remove_from_playlist(paths))
        elif self.view == VIEW_STREAMS:
            self.menu.add_command(label="從直接播放移除", command=lambda: self.remove_streams(paths))
        favorite = all(self.library.is_favorite(p) for p in paths)
        self.menu.add_command(label="移除最愛" if favorite else "加入最愛",
                              command=lambda: self.set_favorite(paths, not favorite))
        self.menu.add_separator()
        if music.is_url(paths[0]):
            self.menu.add_command(label="複製網址", command=lambda: (self.clipboard_clear(),
                                                                  self.clipboard_append(paths[0])))
            self.menu.add_command(label="在瀏覽器開啟", command=lambda: webbrowser.open(paths[0]))
        else:
            self.menu.add_command(label="開啟檔案位置", command=lambda: self.reveal(paths[0]))
        self.menu.tk_popup(event.x_root, event.y_root)

    def add_to(self, name, paths):
        added = self.library.add_to_playlist(name, paths)
        if added == 0:
            dialogs.info(self, "加入歌單", f"選取的歌曲已經在「{name}」裡了。")

    def remove_from_playlist(self, paths):
        self.library.remove_from_playlist(self.view[1], paths)
        self.fill_list()

    def set_favorite(self, paths, value):
        for path in paths:
            if self.library.is_favorite(path) != value:
                self.library.toggle_favorite(path)
        self.fill_list()

    @staticmethod
    def reveal(path):
        if os.path.isfile(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    # --- 掃描與資料夾 ---

    def on_show(self):
        if not self._scanned:
            self.rescan()
        else:
            self.fill_list()

    def mark_dirty(self):
        """下載完成時呼叫：下次顯示時重新掃描。"""
        self._scanned = False
        if self.app.current_page is self:
            self.rescan()

    def rescan(self):
        if self._scanning:
            return
        self._scanning = True
        self.fill_list()
        folder = self.settings.download_folder

        def worker():
            try:
                tracks, meta = self.library.scan(folder)
            except Exception as error:
                self.app.call_in_ui(self._scan_failed, error)
                return
            self.app.call_in_ui(self._scan_done, tracks, meta)
        threading.Thread(target=worker, name="MusicScan", daemon=True).start()

    def _scan_done(self, tracks, meta):
        self.library.apply_scan(tracks, meta)
        self._scanning = False
        self._scanned = True
        self.fill_list()

    def _scan_failed(self, error):
        self._scanning = False
        self.fill_list()
        dialogs.info(self, "掃描失敗", str(error))

    def manage_folders(self):
        menu = self.theme.menu(tk.Menu(self, tearoff=0))
        menu.add_command(label=f"下載資料夾：{self.settings.download_folder}", state="disabled")
        for folder in self.library.folders:
            menu.add_command(label=f"移除：{folder}", command=lambda f=folder: self._remove_folder(f))
        menu.add_separator()
        menu.add_command(label="＋ 加入資料夾…", command=self._add_folder)
        menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    def _add_folder(self):
        folder = filedialog.askdirectory(title="選擇音樂資料夾", parent=self)
        if folder:
            self.library.add_folder(folder)
            self.rescan()

    def _remove_folder(self, folder):
        self.library.remove_folder(folder)
        self.rescan()
