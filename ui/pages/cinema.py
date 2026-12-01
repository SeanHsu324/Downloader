'''影院頁：海報牆 → 作品詳細（集數列表）；編輯作品視窗。'''

import hashlib
import os
import random
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import customtkinter as ctk
from PIL import Image, ImageDraw

from modules import cinema as cinema_module  # type: ignore
from modules import music  # type: ignore
from ui import dialogs
from ui import theme as t
from ui.widgets import Page, icon_button

try:
    from tkinterdnd2 import DND_FILES
except Exception:
    DND_FILES = None

CARD_W = 172
COVER = (156, 234)               # 2:3
DETAIL_COVER = (200, 300)
GAP = 12
FAV_ON, FAV_OFF = "♥", "♡"
PLACEHOLDER_COLORS = ("#3b4a6b", "#5b3b6b", "#3b6b5a", "#6b553b", "#6b3b46", "#3b5f6b")


def _placeholder(show, size):
    """還沒有封面時：依作品產生固定顏色的底圖，寫上作品名稱的第一個字。"""
    digest = int(hashlib.md5(show["id"].encode()).hexdigest(), 16)
    image = Image.new("RGB", size, PLACEHOLDER_COLORS[digest % len(PLACEHOLDER_COLORS)])
    draw = ImageDraw.Draw(image)
    letter = (show.get("title") or "?")[:1]
    try:
        from PIL import ImageFont
        font = ImageFont.truetype("msjhbd.ttc", size[0] // 3)
    except Exception:
        font = None
    draw.text((size[0] / 2, size[1] / 2), letter, fill="#ffffff", anchor="mm", font=font)
    return image


class CoverCache:
    """封面 CTkImage 快取（以路徑 + 尺寸為 key）。"""

    def __init__(self):
        self._images = {}

    def get(self, cinema, show, size):
        path = cinema.cover_path(show)
        key = (path or f"placeholder:{show['id']}:{show.get('title')}", size)
        image = self._images.get(key)
        if image is None:
            try:
                pil = Image.open(path).convert("RGB") if path else _placeholder(show, size)
            except Exception:
                pil = _placeholder(show, size)
            image = ctk.CTkImage(pil, size=size)
            self._images[key] = image
        return image


def _cover_color(image, x, y):
    """封面在 (x, y) 附近的顏色：圓角小標籤的四角用它，看起來就像透明（Tk 無法真的透明）。"""
    try:
        pil = image._light_image
        sx, sy = pil.width / COVER[0], pil.height / COVER[1]
        r, g, b = pil.convert("RGB").getpixel((min(pil.width - 1, int(x * sx)), min(pil.height - 1, int(y * sy))))
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return "#1b1b1b"


class PosterCard(ctk.CTkFrame):
    def __init__(self, master, page, show):
        super().__init__(master, fg_color=t.CARD_BG, corner_radius=12, width=CARD_W)
        self.page, self.show = page, show
        cinema = page.cinema
        episodes = cinema.episodes(show)
        cover_image = page.covers.get(cinema, show, COVER)
        self.cover = ctk.CTkLabel(self, text="", image=cover_image, cursor="hand2", corner_radius=8)
        self.cover.pack(padx=8, pady=(8, 0))
        self.heart = ctk.CTkLabel(self.cover, text=FAV_ON if show.get("favorite") else FAV_OFF, width=30, height=30,
                                  font=(t.FONT_FAMILY, 17), text_color="#ff5c7a", fg_color="#1b1b1b",
                                  bg_color=_cover_color(cover_image, COVER[0] - 8, 8), corner_radius=15,
                                  cursor="hand2")
        self.heart.place(relx=1.0, x=-6, y=6, anchor="ne")
        self.heart.bind("<Button-1>", self._toggle_favorite)
        last = cinema.last_index(show, episodes)
        if last is not None:
            ctk.CTkLabel(self.cover, text=f"看到 第{last + 1}集", font=(t.FONT_FAMILY, 11), height=22,
                         fg_color="#1b1b1b", text_color="#eeeeee", corner_radius=6,
                         bg_color=_cover_color(cover_image, 8, COVER[1] - 8)).place(x=6, rely=1.0, y=-6,
                                                                                         anchor="sw")
        title = show.get("title", "")
        self.title = ctk.CTkLabel(self, text=title if len(title) <= 11 else title[:10] + "…", font=t.FONT_BODY,
                                  anchor="w", cursor="hand2")
        self.title.pack(fill="x", padx=12, pady=(6, 0))
        meta = ctk.CTkFrame(self, fg_color="transparent")
        meta.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkLabel(meta, text=show.get("year", ""), font=t.FONT_SMALL, text_color=t.MUTED_TEXT).pack(side="left")
        ctk.CTkLabel(meta, text=f"共{len(episodes)}集", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, height=20,
                     fg_color=t.ROW_BG, corner_radius=6).pack(side="right")
        for widget in (self, self.cover, self.title):
            widget.bind("<Button-1>", lambda _e: page.open_detail(show))
            widget.bind("<Button-3>", lambda e: page.show_menu(e, show))

    def _toggle_favorite(self, _event):
        favorite = self.page.cinema.toggle_favorite(self.show)
        self.heart.configure(text=FAV_ON if favorite else FAV_OFF)
        return "break"


class AddCard(ctk.CTkFrame):
    def __init__(self, master, page):
        # 大小在 CinemaPage.rebuild() 依實際的海報卡片設定，兩者完全一致
        super().__init__(master, fg_color="transparent", corner_radius=12, width=CARD_W + 15,
                         height=COVER[1] + 78, border_width=2, border_color=("#C9C9CE", "#3A3A3A"))
        self.pack_propagate(False)
        inner = ctk.CTkFrame(self, fg_color="transparent")
        inner.place(relx=0.5, rely=0.5, anchor="center")
        plus = ctk.CTkLabel(inner, text="＋", font=(t.FONT_FAMILY, 26), text_color=t.MUTED_TEXT, width=56, height=56,
                            fg_color=t.ROW_BG, corner_radius=28)
        plus.pack(pady=(0, 14))
        title = ctk.CTkLabel(inner, text="新增作品", font=t.FONT_BODY, text_color=t.NAV_TEXT)
        title.pack()
        text = ctk.CTkLabel(inner, text="或把資料夾拖進來", font=t.FONT_SMALL, text_color=t.MUTED_TEXT)
        text.pack(pady=(2, 0))
        for widget in (self, inner, plus, title, text):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _e: page.add_folder())


class CinemaPage(Page):
    title = "影院"
    subtitle = "把動畫、影集的資料夾加進來，一個資料夾就是一部作品，會記住每一集看到哪裡"

    def __init__(self, app):
        super().__init__(app)
        self.cinema = app.cinema
        self.video = app.video
        self.covers = CoverCache()
        self.current = None              # 詳細頁的作品
        self._columns = 0
        self._dirty = True

        icon_button(self.actions, self.theme, None, self.add_folder, text="＋ 新增作品", size=32).pack(side="right")
        self.sort_button = self.theme.segmented(ctk.CTkSegmentedButton(
            self.actions, values=list(cinema_module.SORT_LABELS.values()), font=t.FONT_BODY, height=32,
            command=self._on_sort))
        self.sort_button.set(cinema_module.SORT_LABELS[self.cinema.sort])
        self.sort_button.pack(side="right", padx=(0, 10))

        # --- 海報牆 ---
        self.wall = ctk.CTkScrollableFrame(self.body, fg_color="transparent")
        self.wall.bind("<Configure>", self._on_resize)
        # --- 詳細頁 ---
        self.detail = ctk.CTkFrame(self.body, fg_color="transparent")
        self._build_detail()
        self.wall.pack(fill="both", expand=True)

        self.menu = self.theme.menu(tk.Menu(self, tearoff=0))
        self.episode_menu = self.theme.menu(tk.Menu(self, tearoff=0))
        self.video.add_listener(self._on_video_change)
        self.theme.on_apply(lambda: self.tree.tag_configure("playing", foreground=self.theme.colors[0]))
        self.after(0, self._setup_drop)

    # --- 拖曳資料夾 ---

    def _setup_drop(self):
        if DND_FILES is None or not self.app.dnd_enabled:
            return
        for widget in (self.wall, self.wall._parent_canvas, self.detail):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

    def _on_drop(self, event):
        folders = []
        for path in self.tk.splitlist(event.data):
            folder = path if os.path.isdir(path) else os.path.dirname(path)
            if folder and folder not in folders:
                folders.append(folder)
        for folder in folders:
            self._add(folder)
        return event.action

    # --- 海報牆 ---

    def on_show(self):
        if self.current is None and self._dirty:
            self.rebuild()

    def _on_sort(self, label):
        self.cinema.sort = next(k for k, v in cinema_module.SORT_LABELS.items() if v == label)
        self.cinema.save()
        self.rebuild()

    def _on_resize(self, event):
        # event.width 是實際像素，卡片寬度要乘上 CTk 的縮放比例；再扣掉卷軸寬度
        try:
            scale = self._get_widget_scaling()
        except Exception:
            scale = 1.0
        columns = max(1, int((event.width / scale - 20 + GAP) // (CARD_W + 16 + GAP)))
        if columns != self._columns:
            self._columns = columns
            self._layout()

    def rebuild(self):
        for child in self.wall.winfo_children():
            child.destroy()
        self.cards = [PosterCard(self.wall, self, show) for show in self.cinema.sorted_shows()]
        add = AddCard(self.wall, self)
        if len(self.cards):
            # 新增卡片與海報卡片同樣大小（依實際排版後的尺寸）
            self.cards[0].update_idletasks()
            try:
                scale = self._get_widget_scaling()
            except Exception:
                scale = 1.0
            add.configure(width=round(self.cards[0].winfo_reqwidth() / scale),
                          height=round(self.cards[0].winfo_reqheight() / scale))
        self.cards.append(add)
        self._dirty = False
        self._layout()

    def _layout(self):
        columns = self._columns or 4
        for index, card in enumerate(getattr(self, "cards", [])):
            card.grid(row=index // columns, column=index % columns, padx=(0, GAP), pady=(0, GAP), sticky="n")

    def mark_dirty(self):
        self._dirty = True
        if self.app.current_page is self and self.current is None:
            self.rebuild()

    # --- 新增 / 編輯 / 移除 ---

    def add_folder(self):
        folder = filedialog.askdirectory(title="選擇作品的資料夾（裡面放每一集的影片）", parent=self)
        if folder:
            self._add(os.path.normpath(folder))

    def _add(self, folder):
        episodes = cinema_module.list_episodes(folder)
        if not episodes:
            dialogs.info(self, "新增作品", f"這個資料夾裡沒有影片：\n{folder}")
            return
        existing = self.cinema.find_by_folder(folder)
        show = self.cinema.add_show(folder)
        if existing:
            self.open_detail(show)
            return
        self.mark_dirty()

        def worker():
            try:
                self.cinema.make_cover(show)
            except Exception:
                pass
            self.app.call_in_ui(self._cover_ready, show)
        threading.Thread(target=worker, name="CinemaCover", daemon=True).start()

    def _cover_ready(self, show):
        if self.current is show:
            self._fill_detail()
        else:
            self.mark_dirty()

    def show_menu(self, event, show):
        self.menu.delete(0, "end")
        self.menu.add_command(label="繼續觀看", command=lambda: self.video.play(show))
        self.menu.add_command(label="編輯", command=lambda: self.edit(show))
        self.menu.add_command(label="開啟資料夾", command=lambda: self._open_folder(show["folder"]))
        self.menu.add_separator()
        self.menu.add_command(label="從影院移除", command=lambda: self.remove(show))
        self.menu.tk_popup(event.x_root, event.y_root)

    def edit(self, show):
        if EditDialog(self, show).run():
            self.mark_dirty()
            if self.current is show:
                self._fill_detail()

    def remove(self, show):
        if dialogs.confirm(self, "從影院移除", f"確定要把「{show['title']}」從影院移除嗎？\n影片檔案不會被刪除。",
                           "移除", danger=True):
            self.cinema.remove_show(show)
            if self.current is show:
                self.close_detail()
            self.mark_dirty()

    @staticmethod
    def _open_folder(folder):
        if os.path.isdir(folder):
            os.startfile(folder)

    # --- 詳細頁 ---

    def _build_detail(self):
        detail = self.detail
        detail.grid_columnconfigure(1, weight=1)
        detail.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(detail, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        icon_button(top, self.theme, None, self.close_detail, text="← 返回", size=30, accent=False).pack(side="left")

        left = ctk.CTkFrame(detail, fg_color="transparent")
        left.grid(row=1, column=0, sticky="n", padx=(0, 18))
        self.detail_cover = ctk.CTkLabel(left, text="", corner_radius=10)
        self.detail_cover.pack()
        self.resume_button = icon_button(left, self.theme, None, self._resume, text="繼續觀看", size=38)
        self.resume_button.pack(fill="x", pady=(12, 6))
        row = ctk.CTkFrame(left, fg_color="transparent")
        row.pack(fill="x")
        icon_button(row, self.theme, None, lambda: self.edit(self.current), text="編輯", size=32,
                    accent=False).pack(side="left", fill="x", expand=True, padx=(0, 3))
        icon_button(row, self.theme, None, lambda: self.remove(self.current), text="移除", size=32,
                    accent=False).pack(side="left", fill="x", expand=True, padx=(3, 0))

        right = ctk.CTkFrame(detail, fg_color=t.CARD_BG, corner_radius=12)
        right.grid(row=1, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        self.detail_title = ctk.CTkLabel(right, text="", font=t.FONT_H1, anchor="w")
        self.detail_title.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 0))
        meta = ctk.CTkFrame(right, fg_color="transparent")
        meta.grid(row=1, column=0, sticky="ew", padx=18, pady=(2, 8))
        self.detail_meta = ctk.CTkLabel(meta, text="", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w")
        self.detail_meta.pack(side="left")
        folder_link = ctk.CTkLabel(meta, text="開啟資料夾", font=t.FONT_SMALL, text_color=t.MUTED_TEXT,
                                   cursor="hand2")
        folder_link.pack(side="right")
        folder_link.bind("<Button-1>", lambda _e: self._open_folder(self.current["folder"]) if self.current else None)

        frame = ctk.CTkFrame(right, fg_color="transparent")
        frame.grid(row=2, column=0, sticky="nsew", padx=(10, 4), pady=(0, 10))
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(0, weight=1)
        # 與音樂頁共用 Music.Treeview 樣式（音樂頁負責依主題設定顏色）
        self.tree = ttk.Treeview(frame, columns=("no", "name", "state"), show="headings", style="Music.Treeview",
                                 selectmode="browse")
        for column, text, width, anchor, stretch in (("no", "集", 56, "center", False),
                                                     ("name", "名稱", 300, "w", True),
                                                     ("state", "進度", 130, "e", False)):
            self.tree.heading(column, text=text, anchor=anchor)
            self.tree.column(column, width=width, anchor=anchor, stretch=stretch)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ctk.CTkScrollbar(frame, command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.bind("<Double-1>", lambda e: self._play_row(self.tree.identify_row(e.y)))
        self.tree.bind("<Return>", lambda _e: self._play_row((self.tree.selection() or [None])[0]))
        self.tree.bind("<Button-3>", self._episode_menu)

    def open_detail(self, show):
        self.current = show
        self.wall.pack_forget()
        self.detail.pack(fill="both", expand=True)
        self._fill_detail()

    def close_detail(self):
        self.current = None
        self.detail.pack_forget()
        self.wall.pack(fill="both", expand=True)
        self.rebuild()           # 觀看進度可能改變（「看到第幾集」）

    def _fill_detail(self):
        show = self.current
        if show is None:
            return
        cinema = self.cinema
        self.episodes = cinema.episodes(show)
        self.detail_cover.configure(image=self.covers.get(cinema, show, DETAIL_COVER))
        self.detail_title.configure(text=show.get("title", ""))
        watched = sum(1 for p in self.episodes if cinema.progress(show, p).get("watched"))
        self.detail_meta.configure(text=f"{show.get('year', '')}　·　共 {len(self.episodes)} 集　·　已看完 {watched} 集")
        self.tree.delete(*self.tree.get_children())
        last = cinema.last_index(show, self.episodes)
        playing = self.video.player.path if self.video.active and self.video.show is show else None
        for index, path in enumerate(self.episodes):
            entry = cinema.progress(show, path)
            if playing and os.path.normcase(playing) == os.path.normcase(path):
                state = "▶ 播放中"
            elif entry.get("position"):
                state = f"看到 {music.format_time(entry['position'])}"
            elif entry.get("watched"):
                state = "✓ 已看完"
            else:
                state = ""
            self.tree.insert("", "end", iid=str(index), values=(index + 1, cinema_module.episode_name(path), state),
                             tags=("playing",) if index == last else ())
        index, start = cinema.resume_point(show)
        if not self.episodes:
            self.resume_button.configure(text="資料夾中沒有影片", state="disabled")
        elif last is None:
            self.resume_button.configure(text="▶  開始觀看", state="normal")
        else:
            position = f" {music.format_time(start)}" if start else ""
            self.resume_button.configure(text=f"▶  繼續 第{index + 1}集{position}", state="normal")

    def _resume(self):
        if self.current:
            self.video.play(self.current)

    def _play_row(self, row, from_start=False):
        if row and self.current:
            index = int(row)
            self.video.play(self.current, index, 0.0 if from_start else None)

    def _episode_menu(self, event):
        row = self.tree.identify_row(event.y)
        if not row or not self.current:
            return
        self.tree.selection_set(row)
        path = self.episodes[int(row)]
        watched = self.cinema.progress(self.current, path).get("watched")
        menu = self.episode_menu
        menu.delete(0, "end")
        menu.add_command(label="播放", command=lambda: self._play_row(row))
        menu.add_command(label="從頭播放", command=lambda: self._play_row(row, from_start=True))
        menu.add_separator()
        menu.add_command(label="標記為未看" if watched else "標記為已看完",
                         command=lambda: (self.cinema.mark_watched(self.current, path, not watched), self._fill_detail()))
        menu.tk_popup(event.x_root, event.y_root)

    def _on_video_change(self):
        if self.current is not None and self.app.current_page is self:
            self._fill_detail()
        else:
            self._dirty = True


class EditDialog(dialogs._Dialog):
    """編輯作品：封面（選擇圖片 / 從影片截圖）、名稱、年份、資料夾。按「儲存」才套用。"""

    width = 560

    def __init__(self, page, show):
        super().__init__(page, "編輯作品")
        self.page, self.show = page, show
        self.cinema = page.cinema
        self.pending_cover = None        # 選好但還沒套用的封面來源圖片
        self._temp = tempfile.mkdtemp(prefix="downloader_cover_")
        self._frame_count = 0

        main = ctk.CTkFrame(self.body, fg_color="transparent")
        main.pack(fill="x")
        left = ctk.CTkFrame(main, fg_color="transparent")
        left.pack(side="left", anchor="n", padx=(0, 18))
        self.preview = ctk.CTkLabel(left, text="", image=page.covers.get(self.cinema, show, (132, 198)),
                                    corner_radius=8)
        self.preview.pack()
        for text, command in (("選擇圖片…", self._choose_image), ("從影片截圖", self._grab_frame)):
            ctk.CTkButton(left, text=text, font=t.FONT_SMALL, height=28, width=132, corner_radius=8,
                          fg_color=t.ROW_BG, hover_color=t.NAV_HOVER, text_color=t.NAV_TEXT,
                          command=command).pack(pady=(6, 0))
        self.cover_hint = ctk.CTkLabel(left, text="", font=(t.FONT_FAMILY, 11), text_color=t.MUTED_TEXT)
        self.cover_hint.pack(pady=(2, 0))

        form = ctk.CTkFrame(main, fg_color="transparent")
        form.pack(side="left", fill="both", expand=True)
        self.title_entry = self._field(form, "名稱", show.get("title", ""))
        self.year_entry = self._field(form, "年份", show.get("year", ""))
        ctk.CTkLabel(form, text="影片資料夾", font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w").pack(
            fill="x", pady=(8, 2))
        folder_row = ctk.CTkFrame(form, fg_color="transparent")
        folder_row.pack(fill="x")
        self.folder_var = tk.StringVar(value=show["folder"])
        ctk.CTkEntry(folder_row, textvariable=self.folder_var, font=t.FONT_SMALL, height=32,
                     state="readonly").pack(side="left", fill="x", expand=True)
        ctk.CTkButton(folder_row, text="變更", font=t.FONT_SMALL, width=56, height=32, corner_radius=8,
                      fg_color=t.ROW_BG, hover_color=t.NAV_HOVER, text_color=t.NAV_TEXT,
                      command=self._choose_folder).pack(side="left", padx=(6, 0))
        self.count_label = ctk.CTkLabel(form, text="", font=(t.FONT_FAMILY, 11), text_color=t.MUTED_TEXT,
                                        anchor="w")
        self.count_label.pack(fill="x", pady=(2, 0))
        self._update_count()
        self._buttons("儲存", "取消")

    def _field(self, master, label, value):
        ctk.CTkLabel(master, text=label, font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w").pack(
            fill="x", pady=(8 if label != "名稱" else 0, 2))
        entry = ctk.CTkEntry(master, font=t.FONT_BODY, height=34)
        entry.insert(0, value)
        entry.pack(fill="x")
        return entry

    def _update_count(self):
        count = len(cinema_module.list_episodes(self.folder_var.get()))
        self.count_label.configure(text=f"共 {count} 集" if count else "這個資料夾裡沒有影片")

    def _set_preview(self, path):
        self.pending_cover = path
        preview = os.path.join(self._temp, f"preview_{self._frame_count}.jpg")
        self._frame_count += 1
        cinema_module.crop_cover(path, preview)
        self._preview_image = ctk.CTkImage(Image.open(preview), size=(132, 198))
        self.preview.configure(image=self._preview_image)

    def _choose_image(self):
        path = filedialog.askopenfilename(
            title="選擇封面圖片", parent=self,
            filetypes=[("圖片", " ".join(f"*{ext}" for ext in cinema_module.IMAGE_EXTENSIONS)), ("所有檔案", "*.*")])
        if path:
            try:
                self._set_preview(path)
                self.cover_hint.configure(text="")
            except Exception as error:
                self.cover_hint.configure(text=f"無法讀取圖片：{error}"[:40])

    def _grab_frame(self):
        """每按一次換一個隨機畫面。"""
        episodes = cinema_module.list_episodes(self.folder_var.get())
        if not episodes:
            self.cover_hint.configure(text="資料夾裡沒有影片")
            return
        video = random.choice(episodes)
        duration = cinema_module.video_duration(video)
        at = random.uniform(0.1, 0.8) * duration if duration else random.uniform(5, 60)
        frame = os.path.join(self._temp, f"frame_{self._frame_count}.jpg")
        self.cover_hint.configure(text="擷取中…")
        self.update_idletasks()
        if cinema_module.grab_frame(video, frame, at=at):
            self._set_preview(frame)
            self.cover_hint.configure(text="再按一次換一張")
        else:
            self.cover_hint.configure(text="無法擷取畫面")

    def _choose_folder(self):
        folder = filedialog.askdirectory(title="選擇影片資料夾", parent=self, initialdir=self.folder_var.get())
        if folder:
            self.folder_var.set(os.path.normpath(folder))
            self._update_count()

    def _ok(self):
        title = self.title_entry.get().strip() or self.show["title"]
        self.cinema.update_show(self.show, title=title, year=self.year_entry.get().strip(),
                                folder=self.folder_var.get())
        if self.pending_cover:
            try:
                self.cinema.set_cover_from_image(self.show, self.pending_cover)
            except Exception as error:
                dialogs.info(self, "封面", f"無法套用封面：{error}")
        self.result = True
        self.destroy()

    def destroy(self):
        import shutil
        shutil.rmtree(self._temp, ignore_errors=True)
        super().destroy()
