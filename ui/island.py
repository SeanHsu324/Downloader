'''靈動島：關閉主視窗後在螢幕邊緣的浮動面板（參考 NotchPixel）。

狀態：
    hidden  沒有任何工作：完全藏在螢幕外。
    tab     有事情時（音樂 / 影片、下載、轉檔、剪貼簿有 YouTube 網址），或滑鼠在螢幕頂端中央停留：
            露出小凸片，用小動畫表示目前最重要的一件事；閒置時顯示時間。
    panel   滑鼠碰到凸片：彈出面板。上方是圖示工具列（進行中、剪貼簿、檔案架、小工具、提醒、
            開啟主視窗、結束程式），下方是目前分頁的內容；會記住上次看的分頁。

造型：浮動膠囊，或像 MacBook 瀏海一樣和螢幕邊緣相連、肩部內凹（角落一律是圓形）。
主題：黑、石墨、玻璃（半透明，加邊緣高光）、玫瑰、薰衣草、蜜桃。
動畫：彈出時像有慣性一樣衝過頭再彈回來；收回時先縮成水滴形狀，再被吸回邊緣。
提醒事項、專注計時結束時會自動彈出（主視窗開著也會）。
按住 Alt 拖曳可以移到螢幕任一邊或四個角落，位置會記住；滑鼠停在螢幕頂端中央永遠能叫出來。
不會出現在工作列。
'''

import math
import time
import tkinter as tk

import customtkinter as ctk

from modules import download_queue as dq  # type: ignore
from ui import island_tabs
import io

from PIL import Image, ImageDraw, ImageEnhance, ImageTk

from ui.island_edge import EdgeLayer
from ui import theme as t
from ui.widgets import ToolTip

try:
    from tkinterdnd2 import DND_FILES
except Exception:
    DND_FILES = None

KEY_COLOR = "#010203"          # 視窗背景設成透明的顏色，讓面板有圓角

# 主題：底色、列、按鈕、滑過、文字、次要文字、進度條底、主色（None＝跟著程式的主題色）、整體透明度
THEMES = {
    "black":    dict(name="黑", bg="#121212", row="#1E1E1E", button="#262626", hover="#303030", text="#F2F2F2",
                     muted="#9A9A9A", track="#3A3A3A", accent=None, alpha=1.0, rim=None),
    "graphite": dict(name="石墨", bg="#25272C", row="#2F3238", button="#373A41", hover="#41454D", text="#F1F2F4",
                     muted="#A4A8B0", track="#474B53", accent=None, alpha=1.0, rim=None),
    "glass":    dict(name="玻璃", bg="#1C1C22", row="#2A2A32", button="#33333C", hover="#3E3E48", text="#FFFFFF",
                     muted="#C2C2CC", track="#4A4A55", accent=None, alpha=0.8, rim="#6A6A78"),
    "rose":     dict(name="玫瑰", bg="#2B1C22", row="#38252D", button="#432C36", hover="#4F3440", text="#FCEFF3",
                     muted="#D6AABA", track="#5A3D49", accent="#F48FB1", alpha=1.0, rim=None),
    "lavender": dict(name="薰衣草", bg="#211D36", row="#2C2746", button="#352F54", hover="#3F3862", text="#F2EFFF",
                     muted="#B8AFE0", track="#4A4370", accent="#B39DDB", alpha=1.0, rim=None),
    "peach":    dict(name="蜜桃", bg="#2C211A", row="#3A2C23", button="#45342A", hover="#513D31", text="#FFF4EC",
                     muted="#DBB59C", track="#5C4637", accent="#FFAB91", alpha=1.0, rim=None),
}
SHAPES = {"island": "浮動膠囊", "notch": "瀏海"}

PANEL_WIDTH = 440
TAB = (300, 42)                 # 浮動膠囊的凸片：上半部藏在螢幕外，只露出 TAB_VISIBLE
TAB_VISIBLE = 30
TAB_RADIUS = 15
TAB_SIDE_LENGTH = 260           # 停靠在左右兩側時，直式凸片的長度（小動畫 + 直排的文字）
NOTCH_TAB = (220, 30)           # 瀏海的凸片：整個露出、和邊緣相連
NOTCH_SIDE_LENGTH = 220
SHOULDER = 12                   # 瀏海兩側內凹肩部的半徑
TOP_MARGIN = 10                 # 浮動膠囊的面板離螢幕邊緣的距離
EDGES = ("top", "left", "right")          # 不能停在下方（會擋住工作列和視窗底部的按鈕）
CORNERS = ("top-left", "top-right")
CORNER_TAB = 64                 # 角落的凸片：圓形，只露出 CORNER_VISIBLE 的一角
CORNER_VISIBLE = 40
CORNER_ZONE = 140               # 拖到離角落多近（兩個方向都在範圍內）會吸附到角落

TICK_MS = 400
EQ_SHAPE = (0.30, 0.50, 1.0, 0.58, 0.84)   # 音量條的造型：五條、上下置中、圓頭（各條的基本高度）
EQ_SPEED = 2.2                             # 音量條起伏的速度（越小越慢）
EXTERNAL_PAUSED_KEEP_S = 600     # 其他程式暫停後，面板繼續顯示它多久（之後回到本程式的歌或時間）
HOVER_POLL_MS = 60
COLLAPSE_DELAY_S = 0.45         # 滑鼠離開面板多久後收回
IDLE_HIDE_S = 1.5               # 沒有工作、滑鼠也不在附近時，凸片多久後藏起來
DWELL_S = 0.45                  # 滑鼠在停靠邊停留多久後露出凸片（「一般」）
DWELL_CHOICES = {"fast": 0.2, "normal": DWELL_S, "slow": 0.9}
ACTIVITIES = {                  # 凸片可以顯示的活動（設定頁可以個別關閉）
    "music": "音樂與影片",
    "external": "其他程式的播放",
    "downloads": "下載與轉檔進度",
    "clipboard": "剪貼簿的 YouTube 網址",
    "agents": "AI 助手工作中",
}
DOCK_CHOICES = {
    "top": "上方中央", "left": "左側", "right": "右側", "top-left": "左上角", "top-right": "右上角",
}
DWELL_ZONE = 260                # 停靠邊的感應範圍（靈動島中心兩側各多少像素）
PEEK_HOLD_S = 3.0               # 滑鼠停留叫出凸片後，至少顯示多久（讓滑鼠有時間移過去）
CLIPBOARD_PROMPT_S = 15
TAB_FRAME_MS = 40               # 凸片小動畫的更新間隔
MARQUEE_SPEED = 32              # 跑馬燈每秒移動的像素
MARQUEE_PAUSE_S = 1.0           # 每次從頭開始前先停一下
FRAME_MS = 12
WEEKDAYS = "一二三四五六日"
BUBBLE_GAP = 8                  # 分裂出來的小泡泡和凸片之間的距離
NECK_BREAK = 7                  # 泡泡離開超過這個距離（邏輯像素）黏著的頸部就斷開（要小於最後的間距）

HIDDEN, TAB_MODE, PANEL_MODE = "hidden", "tab", "panel"
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000

_font_cache = {}


# --- 動畫曲線 ---

def ease_in_out(p):
    return 3 * p * p - 2 * p * p * p


def ease_in(p):
    return p * p * p


def spring(p):
    """阻尼彈簧：衝過頭約 12% 再彈回來。"""
    return 1 - math.exp(-6.5 * p) * math.cos(11 * p)


def ease_out_back(p, overshoot=1.9):
    p -= 1
    return 1 + (overshoot + 1) * p ** 3 + overshoot * p ** 2


class Island(ctk.CTkToplevel):
    def __init__(self, app):
        super().__init__(app, fg_color=KEY_COLOR)
        self.app = app
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-transparentcolor", KEY_COLOR)
        self.visible = False
        self.mode = None
        self._geometry = None           # (寬, 高, inset, 圓角)：主體大小（不含瀏海肩部）
        self._panel_height = 160
        self._anim_id = None
        self._tick_id = None
        self._hover_id = None
        self._tab_anim_id = None
        self._left_at = None
        self._idle_since = None
        self._dwell_since = None
        self._peek_until = 0.0
        self._clip_url = None
        self._clip_until = 0.0
        self._alert = None              # 目前顯示中的提醒（彈出面板、不會自動收回）
        self._event = None              # 短暫通知 (文字, 圖示, 結束時間)，例如 AI 助手完成
        self._external_seen = None      # 最後一次看到其他程式在播放的時間（本程式開始播放時清掉）
        self._tab_cover = None          # 凸片音量條底下的縮圖 (key, 圖片內容)；沒有時是 None
        self._cover_photo = (None, None)   # ((key, 邊長), PhotoImage)
        self._bubble = 0.0              # 分裂泡泡：0＝合在凸片裡，1＝完全分開
        self._bubble_item = None        # 泡泡裡顯示的第二件事
        self._bubble_tween = None
        self._dragging = False
        self._load_dock()
        self._shift = 0.0               # 停在左右兩側時，面板沿著邊的暫時位移（實際像素；換分頁伸縮時固定上緣）
        self._edge_polys = {}           # 形狀的多邊形（主體、泡泡、頸部），由 EdgeLayer 畫成平滑的形狀
        self._edge_job = None
        self.edge_layer = EdgeLayer(self)
        self._build()
        self._setup_drag()
        app.theme.on_apply(self.restyle)

    # ------------------------------------------------------------------
    # 外觀
    # ------------------------------------------------------------------

    @property
    def style_key(self):
        key = self.app.settings.get("island_theme")
        return key if key in THEMES else "black"

    @property
    def shape(self):
        shape = self.app.settings.get("island_shape")
        return shape if shape in SHAPES else "island"

    @property
    def notch(self):
        return self.shape == "notch" and not self.corner

    def _build(self):
        """依目前主題建立所有內容（換主題時整個重建）。"""
        self.c = THEMES[self.style_key]
        fg, text, hover = self.app.theme.colors
        self.accent = self.c["accent"] or fg
        self.accent_text = "#1A1A1A" if t.is_light_color(self.accent) else "#FFFFFF"
        self.accent_hover = t.darken_color(self.accent, 12)
        self.attributes("-alpha", self.c["alpha"])
        # 膠囊背景用 Canvas 自己畫：改變大小時和視窗同步重畫（CTkFrame 會延後重畫而閃爍、邊緣有雜色）。
        self.pill = tk.Canvas(self, bg=KEY_COLOR, highlightthickness=0, bd=0)
        self.pill.pack(fill="both", expand=True)
        self.pill.pack_propagate(False)
        # 形狀不用畫布的多邊形（透明色挖出的邊一定有鋸齒）：EdgeLayer 算出完全蓋住的像素畫成這張圖，
        # 半透明的邊緣像素放在靈動島下面的分層視窗
        self._shape_item = self.pill.create_image(0, 0, anchor="nw")
        self._shape_photo = None
        self._edge_polys = {}
        self.edge_layer.set_colors(self.c["bg"], self.c["rim"], self.c["alpha"])
        self._build_tab()
        self._build_panel()

    def restyle(self):
        """主題、造型或程式主題色改變：重建內容並回到目前狀態。"""
        if not hasattr(self, "pill"):
            return
        mode = self.mode
        self.tab.destroy()
        self.panel.destroy()
        self.pill.destroy()
        self._build()
        self.mode = None
        if self.visible and mode:
            self._geometry = None
            self._apply_geometry(*self._target(HIDDEN))
            self._set_mode(mode)

    def fit(self, text, size, max_width, bold=False):
        """依實際字寬截斷文字並加「…」。max_width 為邏輯像素。"""
        scale = self._scale()
        key = (size, bold, scale)
        font = _font_cache.get(key)
        if font is None:
            import tkinter.font as tkfont
            font = tkfont.Font(family=t.FONT_FAMILY, size=-round(size * scale), weight="bold" if bold else "normal")
            _font_cache[key] = font
        limit = max_width * scale
        if font.measure(text) <= limit:
            return text
        while text and font.measure(text + "…") > limit:
            text = text[:-1]
        return text + "…"

    @staticmethod
    def date_text():
        local = time.localtime()
        return f"{local.tm_mon}/{local.tm_mday}（週{WEEKDAYS[local.tm_wday]}）"

    # ------------------------------------------------------------------
    # 凸片
    # ------------------------------------------------------------------

    def _build_tab(self):
        # 凸片用小動畫表示正在做的事；只有影片名稱、歌名、剪貼簿提示、閒置時的時間才用文字（放不下時跑馬燈）
        bg = self.c["bg"]
        # bg_color 必須明確指定：預設會沿用 Canvas 的透明色，邊緣會漏出 1px 透明縫
        self.tab = ctk.CTkFrame(self.pill, fg_color=bg, corner_radius=0, bg_color=bg)
        self.tab_canvas = tk.Canvas(self.tab, bg=bg, highlightthickness=0, bd=0, height=1)
        self.tab_canvas.pack(fill="both", expand=True)
        self.tab_canvas.bind("<Configure>", lambda _e: self._draw_tab())
        self._tab_items = []
        self._marquee = ""
        self._marquee_started = time.monotonic()
        self._tab_started = time.monotonic()

    def _pack_tab(self):
        width, height = self._tab_size()
        if self.corner:
            # 圓形只露出靠螢幕角落的四分之一：內容放在圓內的小正方形，才不會凸出圓形邊緣
            side = 26
            cx = 40 if self.edge.endswith("left") else 24
            cy = 40 if self.edge.startswith("top") else 24
            self.tab.configure(width=side, height=side)
            self.tab.pack_propagate(False)
            self.tab.place(x=cx - side / 2, y=cy - side / 2)
            return
        self.tab.pack_propagate(True)
        hidden = 0 if self.notch else (width if self.vertical else height) - TAB_VISIBLE
        along = 14 + (SHOULDER if self.notch else 0)
        right = along + self._bubble_extra()
        padding = {"top": dict(padx=(along, right), pady=(hidden + 3, 5)),
                   "bottom": dict(padx=(along, right), pady=(5, hidden + 3)),
                   "left": dict(padx=(hidden + 3, 5), pady=along), "right": dict(padx=(5, hidden + 3), pady=along)}
        self.tab.pack(fill="both", expand=True, **padding[self.edge])

    # ------------------------------------------------------------------
    # 面板：圖示工具列 + 分頁內容
    # ------------------------------------------------------------------

    def _build_panel(self):
        c = self.c
        self.panel = ctk.CTkFrame(self.pill, fg_color=c["bg"], corner_radius=0, bg_color=c["bg"])

        # 提醒（到期時出現在最上方）
        self.alert_box = ctk.CTkFrame(self.panel, fg_color=c["row"], corner_radius=12)
        self.alert_title = ctk.CTkLabel(self.alert_box, text="", font=(t.FONT_FAMILY, 14, "bold"),
                                        text_color=c["text"], anchor="w")
        self.alert_title.pack(fill="x", padx=12, pady=(10, 0))
        self.alert_text = ctk.CTkLabel(self.alert_box, text="", font=(t.FONT_FAMILY, 12), text_color=c["muted"],
                                       anchor="w", justify="left", wraplength=360)
        self.alert_text.pack(fill="x", padx=12)
        self.alert_buttons = ctk.CTkFrame(self.alert_box, fg_color="transparent")
        self.alert_buttons.pack(fill="x", padx=10, pady=(6, 10))

        # 工具列：分頁圖示（左）＋開啟主視窗 / 結束程式（右）
        self.toolbar = ctk.CTkFrame(self.panel, fg_color="transparent")
        self.toolbar.pack(fill="x", pady=(0, 8))
        self.tab_buttons = {}
        self.pages = {}
        self.content = ctk.CTkFrame(self.panel, fg_color="transparent")
        self.content.pack(fill="x")
        for tab_class in island_tabs.TABS:
            page = tab_class(self.content, self)
            self.pages[tab_class.__name__] = page
            button = ctk.CTkButton(self.toolbar, text=tab_class.icon, font=t.icon_font(15), width=36, height=32,
                                   corner_radius=10, fg_color="transparent", hover_color=c["hover"],
                                   text_color=c["muted"], command=lambda n=tab_class.__name__: self.select_tab(n))
            button.pack(side="left", padx=(0, 2))
            self.tab_buttons[tab_class.__name__] = button
            ToolTip(button, tab_class.name)
        for icon, command, tip in ((island_tabs.ICON_POWER, self.app.quit_app, "結束程式"),
                                   (island_tabs.ICON_HOME, self.app.show_main, "開啟主視窗")):
            button = ctk.CTkButton(self.toolbar, text=icon, font=t.icon_font(14), width=32, height=32,
                                   corner_radius=10, fg_color="transparent", hover_color=c["hover"],
                                   text_color=c["muted"], command=command)
            button.pack(side="right", padx=(2, 0))
            ToolTip(button, tip)
        self.flash_label = ctk.CTkLabel(self.toolbar, text="", font=(t.FONT_FAMILY, 11), text_color=self.accent)
        self.flash_label.pack(side="right", padx=6)
        name = self.app.settings.get("island_tab")
        self.current_tab = name if name in self.pages else "NowTab"
        self.apply_tab_visibility()
        self._show_tab(self.current_tab)
        self._setup_drop()

    def _show_tab(self, name):
        for key, page in self.pages.items():
            if key != name:
                page.pack_forget()
        self.pages[name].pack(fill="x")
        for key, button in self.tab_buttons.items():
            active = key == name
            button.configure(fg_color=self.c["button"] if active else "transparent",
                             text_color=self.accent if active else self.c["muted"])

    def hidden_tabs(self):
        value = str(self.app.settings.get("island_hidden_tabs") or "")
        return {name for name in value.split(",") if name and name != "NowTab"}

    def apply_tab_visibility(self):
        """設定頁關掉的分頁不顯示在工具列；目前的分頁被關掉時回到「進行中」。"""
        hidden = self.hidden_tabs()
        for button in self.tab_buttons.values():
            button.pack_forget()
        for name, button in self.tab_buttons.items():
            if name not in hidden:
                button.pack(side="left", padx=(0, 2))
        if self.current_tab in hidden:
            self.current_tab = "NowTab"
            self._show_tab("NowTab")
            if self.mode == PANEL_MODE and self._anim_id is None:
                self._resize_panel()

    def shows(self, activity):
        """凸片是否顯示這種活動（設定頁可以關閉）。"""
        return activity not in str(self.app.settings.get("island_activities_off") or "").split(",")

    def set_dock(self, edge):
        """設定頁選擇位置：停到指定的邊或角落（和 Alt 拖曳的結果相同）。"""
        if edge not in EDGES + CORNERS:
            return
        self.edge, self.pos = edge, 0.5
        self._save_dock()
        self.restyle()

    def _dwell_s(self):
        return DWELL_CHOICES.get(self.app.settings.get("island_dwell"), DWELL_S)

    def select_tab(self, name):
        """切換分頁（會記住，下次打開回到這一頁）；面板高度跟著內容平順調整。"""
        if name not in self.pages or name in self.hidden_tabs():
            return
        self.current_tab = name
        self.app.settings.set("island_tab", name)
        self._show_tab(name)
        self.pages[name].update()
        if self.mode == PANEL_MODE and self._anim_id is None:
            self._resize_panel()

    def _measure_panel(self):
        self.panel.update_idletasks()
        self._panel_height = round(self.panel.winfo_reqheight() / self._scale()) + 16

    def _resize_panel(self):
        old = self._panel_height
        self._measure_panel()
        if abs(self._panel_height - old) <= 1:
            return
        start, end = self._geometry, self._target(PANEL_MODE)
        if self.vertical:
            # 停在左右兩側時面板以停靠位置為中心：伸縮時視窗會同時移動和改變大小，Windows 先搬移舊畫面
            # 再重畫內容，看起來會破圖。改成固定上緣、只伸縮下緣（和停在上方一樣），收回時再回到原位
            shift = self._shift + (end[1] - start[1]) * self._scale() / 2
            start, end = (*start, self._shift), (*end, shift)
        self._animate([(0, start, None), (1, end, ease_in_out)], 0.25)

    def _pack_panel(self):
        pad_along = 10 + (SHOULDER if self.notch else 0)
        if self.vertical:
            self.panel.pack(fill="both", expand=True, padx=10, pady=pad_along)
        else:
            self.panel.pack(fill="both", expand=True, padx=pad_along, pady=8)

    def flash(self, text):
        self.flash_label.configure(text=text)
        self.after(1500, lambda: self.flash_label.configure(text="") if self.flash_label.winfo_exists() else None)

    # --- 拖檔案到靈動島（檔案架）---

    def _setup_drop(self):
        if DND_FILES is None or not getattr(self.app, "dnd_enabled", False):
            return
        targets = [self.panel, self.toolbar, self.content, self.tab, self.tab_canvas, self.pill]
        targets += list(self.pages.values())
        for widget in targets:
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

    def _on_drop(self, event):
        paths = self.tk.splitlist(event.data)
        added = self.app.file_shelf.add(paths)
        self.select_tab("ShelfTab")
        self.flash(f"已加入 {added} 個檔案" if added else "已經在檔案架上")
        return event.action

    # ------------------------------------------------------------------
    # 提醒彈窗
    # ------------------------------------------------------------------

    def alert(self, title, text, buttons):
        """彈出提醒：buttons = [(文字, 函式, 是否主要按鈕)]。按下任一按鈕後關閉。"""
        self._alert = (title, text, buttons)
        self.alert_title.configure(text=title)
        self.alert_text.configure(text=text)
        for child in self.alert_buttons.winfo_children():
            child.destroy()
        for label, command, primary in buttons:
            if primary:
                colors = dict(fg_color=self.accent, hover_color=self.accent_hover, text_color=self.accent_text)
            else:
                colors = dict(fg_color=self.c["button"], hover_color=self.c["hover"], text_color=self.c["text"])
            ctk.CTkButton(self.alert_buttons, text=label, font=(t.FONT_FAMILY, 12), height=28, corner_radius=14,
                          width=90, command=lambda f=command: self._close_alert(f), **colors).pack(side="left",
                                                                                                padx=(0, 6))
        self.alert_box.pack(fill="x", pady=(0, 8), before=self.toolbar)
        if not self.visible:
            self.show(for_alert=True)
        self._set_mode(PANEL_MODE)
        if self.mode == PANEL_MODE and self._anim_id is None:
            self._resize_panel()

    def _close_alert(self, command):
        self._alert = None
        self.alert_box.pack_forget()
        try:
            command()
        finally:
            if self.app.winfo_viewable():           # 主視窗開著時，提醒處理完就收起靈動島
                self.hide()
            elif self.mode == PANEL_MODE:
                self._resize_panel()

    # ------------------------------------------------------------------
    # 位置與動畫
    #
    # 停靠在螢幕的上、下、左、右任一邊或四個角落（Alt＋拖曳），self.pos 是沿著邊的位置（0~1）。
    # 大小以 (寬, 高, inset, 圓角) 表示：主體的邏輯尺寸；inset 是離停靠邊的距離（負數＝部分藏在螢幕外）。
    # 瀏海造型的視窗比主體多出兩側肩部。座標用 Windows 回報的螢幕工作區計算（不用 winfo_screenwidth，
    # Tk 在 DPI 縮放生效前就記下了螢幕大小，會讓位置偏掉）。
    # ------------------------------------------------------------------

    def _scale(self):
        try:
            return self._get_window_scaling()
        except Exception:
            return 1.0

    def _hide_from_taskbar(self):
        try:
            import ctypes
            user32 = ctypes.windll.user32
            self.update_idletasks()
            hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)
        except Exception:
            pass

    def _load_dock(self):
        """設定中的停靠位置：「邊|位置|錨點x|錨點y」。"""
        self.edge, self.pos, self._anchor = "top", 0.5, None
        parts = str(self.app.settings.get("island_dock") or "").split("|")
        if len(parts) == 4 and parts[0].startswith("bottom"):
            parts[0] = parts[0].replace("bottom", "top")       # 舊設定停在下方：改到同一個螢幕的上方
        if len(parts) == 4 and parts[0] in EDGES + CORNERS:
            try:
                self.edge = parts[0]
                self.pos = min(1.0, max(0.0, float(parts[1])))
                self._anchor = (int(parts[2]), int(parts[3]))
            except ValueError:
                self.edge, self.pos, self._anchor = "top", 0.5, None

    def _save_dock(self):
        x, y = self._anchor or (0, 0)
        self.app.settings.set("island_dock", f"{self.edge}|{self.pos:.4f}|{x}|{y}")

    def _work_area(self):
        """停靠位置所在螢幕的工作區 (左, 上, 右, 下)，實際像素。"""
        try:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            user32 = ctypes.windll.user32
            user32.MonitorFromPoint.restype = wintypes.HMONITOR
            user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            monitor = user32.MonitorFromPoint(wintypes.POINT(*(self._anchor or (0, 0))), 2)
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                rect = info.rcWork
                return rect.left, rect.top, rect.right, rect.bottom
        except Exception:
            pass
        return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()

    @property
    def vertical(self):
        return self.edge in ("left", "right")

    @property
    def corner(self):
        return self.edge in CORNERS

    def _tab_size(self):
        if self.corner:
            return CORNER_TAB, CORNER_TAB
        if self.notch:
            return (NOTCH_TAB[1], NOTCH_SIDE_LENGTH) if self.vertical else NOTCH_TAB
        return (TAB[1], TAB_SIDE_LENGTH) if self.vertical else TAB

    def _target(self, mode):
        if mode == PANEL_MODE:
            width, height = PANEL_WIDTH, self._panel_height
            return width, height, 0 if self.notch else TOP_MARGIN, 22
        width, height = self._tab_size()
        if self.corner:                                   # 角落：圓形，往兩個方向各藏一部分
            if mode == TAB_MODE:
                return width, height, -(CORNER_TAB - CORNER_VISIBLE), CORNER_TAB / 2
            return width, height, -(CORNER_TAB + 4), CORNER_TAB / 2
        depth = width if self.vertical else height       # 垂直於停靠邊的厚度
        if mode == TAB_MODE:
            return width, height, 0 if self.notch else -(depth - TAB_VISIBLE), 14 if self.notch else TAB_RADIUS
        return width, height, -(depth + 4), 14 if self.notch else TAB_RADIUS     # 完全藏在螢幕外

    def _apply_geometry(self, width, height, inset, radius, shift=None):
        if shift is not None:
            self._shift = shift
        # CTk 會把寬高乘上縮放比例，但 x、y 是實際像素
        width, height = max(8, round(width)), max(8, round(height))
        radius = max(2, min(round(radius), width // 2, height // 2))
        s = self._scale()
        if self.notch:
            # 瀏海一律貼著螢幕邊緣：彈簧曲線衝過頭、收回時的水滴都不能讓它離開邊緣（只能往螢幕外藏）
            inset = min(inset, 0)
        shoulder = SHOULDER if self.notch else 0
        extra = self._bubble_extra()
        win_w = width + (0 if self.vertical else 2 * shoulder) + extra
        win_h = height + (2 * shoulder if self.vertical else 0)
        left, top, right, bottom = self._work_area()
        pw, ph, offset = win_w * s, win_h * s, inset * s
        if self.corner:
            x = left + offset if self.edge.endswith("left") else right - offset - pw
            y = top + offset if self.edge.startswith("top") else bottom - offset - ph
        elif self.vertical:
            y = top + self.pos * (bottom - top) - ph / 2 + self._shift
            y = min(max(y, top), bottom - ph) if ph < bottom - top else y
            x = left + offset if self.edge == "left" else right - offset - pw
        else:
            x = left + self.pos * (right - left) - pw / 2
            x = min(max(x, left), right - pw) if pw < right - left else x
            y = top + offset if self.edge == "top" else bottom - offset - ph
        self.geometry(f"{win_w}x{win_h}+{round(x)}+{round(y)}")
        self._draw_shape(round(pw - extra * s), round(ph), radius * s, shoulder * s)
        self._draw_bubble(round(pw - extra * s), round(ph), s)
        # 動畫中用較快的畫法，停下來後再畫一次高品質的
        fast = self._anim_id is not None or self._tab_anim_id is not None
        self._render_shape(round(pw), round(ph), fast)
        self.update_idletasks()             # 大小與形狀在同一次重繪中完成，不會閃
        self._geometry = (width, height, inset, radius)
        self._place_edge(round(x), round(y), round(pw), round(ph), fast)

    def _set_polygon(self, name, points):
        """記下形狀的一部分（主體 main、泡泡 bubble、頸部 neck）；points 為 None＝不畫。"""
        if points is None:
            self._edge_polys.pop(name, None)
        else:
            self._edge_polys[name] = points

    def _render_shape(self, width, height, fast):
        """算出平滑的形狀：完全蓋住的像素畫在畫布上的圖片，邊緣交給 EdgeLayer。"""
        polygons = [self._edge_polys[name] for name in ("neck", "main", "bubble") if name in self._edge_polys]
        try:
            image = self.edge_layer.prepare(width, height, polygons, KEY_COLOR, fast=fast)
        except Exception:
            return
        if image is None:
            return
        photo = self._shape_photo
        if photo is not None and (photo.width(), photo.height()) == image.size:
            photo.paste(image)
        else:
            self._shape_photo = ImageTk.PhotoImage(image)
            self.pill.itemconfigure(self._shape_item, image=self._shape_photo)
        self.pill.tag_lower(self._shape_item)

    def _place_edge(self, x, y, width, height, fast):
        if not self.visible:
            return
        self.edge_layer.show_at(x, y)
        if self._edge_job is not None:
            self.after_cancel(self._edge_job)
            self._edge_job = None
        if fast:
            self._edge_job = self.after(150, lambda: self._final_edge(x, y, width, height))

    def _final_edge(self, x, y, width, height):
        self._edge_job = None
        if not self.visible:
            return
        self._render_shape(width, height, False)
        self._place_edge(x, y, width, height, False)

    # --- 分裂泡泡（類似 iPhone 靈動島同時有兩件事時的分裂；只用在上下兩邊的凸片）---

    def _bubble_allowed(self):
        return self.mode == TAB_MODE and not self.vertical and not self.corner

    def _bubble_size(self):
        """泡泡直徑（邏輯像素）：和凸片露出的部分一樣高，留一點邊。"""
        visible = NOTCH_TAB[1] if self.notch else TAB_VISIBLE
        return visible - 4

    def _bubble_extra(self):
        """泡泡需要多出的視窗寬度（邏輯像素）。"""
        if not self._bubble_allowed() or self._bubble <= 0:
            return 0
        return round(self._bubble * (BUBBLE_GAP + self._bubble_size()))

    def _bubble_center(self, main_width, height, s):
        """泡泡圓心（實際像素）：從凸片右端裡面出發，往右移到最後的位置。"""
        diameter = self._bubble_size() * s
        r = diameter / 2
        visible = (NOTCH_TAB[1] if self.notch else TAB_VISIBLE) * s
        cy = height - visible / 2 if self.edge == "top" else visible / 2
        start = main_width - r - 4 * s
        end = main_width + BUBBLE_GAP * s + r
        return start + (end - start) * self._bubble, cy, r

    def _draw_bubble(self, main_width, height, s):
        canvas = self.pill
        if not self._bubble_allowed() or self._bubble <= 0.01:
            # 隱藏（不能只把座標設成 0：畫布仍會在左上角畫出一個點）
            self._set_polygon("bubble", None)
            self._set_polygon("neck", None)
            canvas.delete("bubble")
            return
        cx, cy, r = self._bubble_center(main_width, height, s)
        r_now = r * min(1.0, 0.55 + 0.45 * self._bubble)          # 分開時由小變大
        steps = 28
        circle = []
        for i in range(steps):
            a = 2 * math.pi * i / steps
            circle += [cx + r_now * math.cos(a), cy + r_now * math.sin(a)]
        self._set_polygon("bubble", circle)
        # 黏著的頸部：兩條往內凹的曲線連接凸片右端與泡泡；距離越遠越細，超過 NECK_BREAK 就斷開
        edge_x = main_width - 2 * s
        gap = (cx - r_now) - edge_x
        limit = NECK_BREAK * s
        if gap < limit:
            stretch = max(0.0, gap) / limit
            half = r_now * (0.85 - 0.75 * stretch)                 # 頸部中間的半寬
            x0, x1 = edge_x - 6 * s, cx
            top, bottom = [], []
            for i in range(13):
                p = i / 12
                x = x0 + (x1 - x0) * p
                # 兩端的寬度＝泡泡半徑，中間收窄成 half（拋物線）
                w = r_now + (half - r_now) * (1 - (2 * p - 1) ** 2)
                top.append((x, cy - w))
                bottom.append((x, cy + w))
            points = [c for pt in top + bottom[::-1] for c in pt]
            self._set_polygon("neck", points)
        else:
            self._set_polygon("neck", None)
        self._draw_bubble_content(cx, cy, r_now, s)

    def _draw_bubble_content(self, cx, cy, r, s):
        canvas = self.pill
        canvas.delete("bubble")
        item = self._bubble_item
        if item is None or r < 6 * s:
            return
        now = time.monotonic() - self._tab_started
        ring = r - 4 * s
        kind = item[0]
        if kind == "eq":
            self._draw_eq(canvas, cx, cy, ring * 1.5, s, now, True, self.accent, bar_w=2 * s, tags="bubble")
            return
        canvas.create_oval(cx - ring, cy - ring, cx + ring, cy + ring, outline=self.c["track"], width=2 * s,
                           tags="bubble")
        fraction = item[1]
        if fraction is None:
            canvas.create_arc(cx - ring, cy - ring, cx + ring, cy + ring, start=-(now * 300) % 360, extent=100,
                              style="arc", outline=self.accent, width=2 * s, tags="bubble")
        elif fraction:
            canvas.create_arc(cx - ring, cy - ring, cx + ring, cy + ring, start=90,
                              extent=-359.9 * min(fraction, 1.0), style="arc", outline=self.accent, width=2 * s,
                              tags="bubble")
        glyph = t.Icon.DOWNLOAD if kind == "download" else t.Icon.TOOLS
        canvas.create_text(cx, cy, text=glyph, fill=self.c["text"], font=(t.icon_font()[0], -round(8 * s)),
                           tags="bubble")

    def _set_bubble(self, item):
        """第二件事出現 / 消失：泡泡帶著黏著的頸部分離出去，或被吸回來合併。"""
        self._bubble_item = item if item is not None else self._bubble_item
        target = 1.0 if item is not None else 0.0
        if (self._bubble_tween is None and abs(self._bubble - target) < 0.01) or \
                (self._bubble_tween is not None and self._bubble_tween[1] == target):
            return
        start, started = self._bubble, time.monotonic()
        duration = 0.7 if target else 0.45
        curve = ease_out_back if target else ease_in

        def frame():
            p = min(1.0, (time.monotonic() - started) / duration)
            self._bubble = max(0.0, start + (target - start) * curve(p))
            if self.mode == TAB_MODE and self._geometry is not None and self._anim_id is None:
                self._apply_geometry(*self._geometry)
                self._repack_tab()
            if p < 1.0:
                self._bubble_tween = (self.after(FRAME_MS, frame), target)
            else:
                self._bubble_tween = None
                self._bubble = target
                if not target:
                    self._bubble_item = None
        if self._bubble_tween is not None:
            self.after_cancel(self._bubble_tween[0])
        self._bubble_tween = (None, target)
        frame()

    def _repack_tab(self):
        if self.mode == TAB_MODE and self.tab.winfo_manager() == "pack":
            right = 14 + (SHOULDER if self.notch else 0) + self._bubble_extra()
            self.tab.pack_configure(padx=(14 + (SHOULDER if self.notch else 0), right))

    def _draw_shape(self, width, height, radius, shoulder):
        if shoulder <= 0:
            points = self._rounded_rect(width, height, radius)
        else:
            points = self._notch_shape(width, height, radius, shoulder)
        self._set_polygon("main", points)

    @staticmethod
    def _rounded_rect(width, height, radius):
        """圓角矩形（圓角等於短邊一半時就是膠囊 / 圓形）。"""
        radius = max(1.0, min(radius, width / 2, height / 2))
        points = []
        steps = max(4, min(16, int(radius / 2)))
        for cx, cy, start in ((width - radius, radius, -90), (width - radius, height - radius, 0),
                              (radius, height - radius, 90), (radius, radius, 180)):
            for i in range(steps + 1):
                angle = math.radians(start + 90 * i / steps)
                points += [cx + radius * math.cos(angle), cy + radius * math.sin(angle)]
        return points

    def _notch_shape(self, width, height, radius, shoulder):
        """瀏海：靠停靠邊的一側和邊緣相連，兩端有內凹的肩部，另一側是圓角。

        先在「沿著邊 u／離開邊 v」的座標畫，再轉到視窗座標，四條邊共用同一段程式。
        """
        length, depth = (height, width) if self.vertical else (width, height)
        s = min(shoulder, depth / 2)
        r = max(1.0, min(radius, (length - 2 * s) / 2, depth - s))
        steps = 10
        uv = []
        for i in range(steps + 1):                       # 左肩：內凹弧，從邊緣 (0,0) 到 (s,s)
            a = math.radians(90 * i / steps)
            uv.append((s * math.sin(a), s - s * math.cos(a)))
        for i in range(steps + 1):                       # 左下圓角
            a = math.radians(180 - 90 * i / steps)
            uv.append((s + r + r * math.cos(a), depth - r + r * math.sin(a)))
        for i in range(steps + 1):                       # 右下圓角
            a = math.radians(90 - 90 * i / steps)
            uv.append((length - s - r + r * math.cos(a), depth - r + r * math.sin(a)))
        for i in range(steps + 1):                       # 右肩
            a = math.radians(90 - 90 * i / steps)
            uv.append((length - s * math.sin(a), s - s * math.cos(a)))
        points = []
        for u, v in uv:
            x, y = {"top": (u, v), "bottom": (u, height - v), "left": (v, u), "right": (width - v, u)}[self.edge]
            points += [x, y]
        return points

    def _animate(self, keyframes, duration, on_done=None):
        """keyframes：[(時間比例 0~1, (寬, 高, inset, 圓角[, 位移]), 曲線), ...]，第一個是起點。"""
        if self._shift and all(len(frame[1]) == 4 for frame in keyframes):
            # 換狀態（收回、展開、隱藏）時，換分頁留下的位移一起平順地回到 0
            keyframes = [(t0, (*g, self._shift if i == 0 else 0.0), c) for i, (t0, g, c) in enumerate(keyframes)]
        if self._anim_id is not None:
            self.after_cancel(self._anim_id)
            self._anim_id = None
        started = time.monotonic()

        def frame():
            elapsed = min(1.0, (time.monotonic() - started) / duration)
            for (t0, a, _), (t1, b, curve) in zip(keyframes, keyframes[1:]):
                if elapsed <= t1:
                    local = (elapsed - t0) / (t1 - t0) if t1 > t0 else 1.0
                    eased = curve(local)
                    self._apply_geometry(*(x + (y - x) * eased for x, y in zip(a, b)))
                    break
            if elapsed < 1.0:
                self._anim_id = self.after(FRAME_MS, frame)
            else:
                self._anim_id = None
                self._apply_geometry(*keyframes[-1][1])
                if on_done:
                    on_done()
        frame()

    def _set_mode(self, mode):
        if mode == self.mode:
            return
        if mode != TAB_MODE and self._bubble:
            if self._bubble_tween is not None and self._bubble_tween[0]:
                self.after_cancel(self._bubble_tween[0])
            self._bubble_tween, self._bubble, self._bubble_item = None, 0.0, None
            self.pill.delete("bubble")
        previous, self.mode = self.mode, mode
        start = self._geometry or self._target(HIDDEN)
        self.tab.pack_forget()
        self.tab.place_forget()
        self.panel.pack_forget()
        if mode == PANEL_MODE:
            self.pages[self.current_tab].update()
            self._measure_panel()                 # 先排好內容，才知道面板要多高
            end = self._target(mode)
            # 彈出：大小與位置都用彈簧曲線，衝過頭再彈回來
            self._animate([(0, start, None), (1, end, spring)], 0.55, self._panel_ready)
            return
        end = self._target(mode)
        if mode == TAB_MODE:
            self._update_tab()
            if previous == PANEL_MODE:
                # 收回成水滴：先縮窄、遠離停靠邊的那一端變圓（水滴），再被吸回邊緣，最後凸片輕輕彈一下
                tab_w, tab_h = self._tab_size()
                if self.corner:
                    drop = (92, 92, start[2], 46)
                    neck = (tab_w + 6, tab_h + 6, end[2] + 4, (tab_w + 6) / 2)
                elif self.vertical:
                    drop = (start[0] * 0.62, 84, start[2], 42)
                    neck = (tab_w + 8, 67, end[2] + 4, 34)
                else:
                    drop = (84, start[1] * 0.62, start[2], 42)
                    neck = (67, tab_h + 8, end[2] + 4, 34)
                self._animate([(0, start, None), (0.42, drop, ease_in_out), (0.72, neck, ease_in),
                               (1.0, end, ease_out_back)], 0.6, self._tab_ready)
            else:
                self._animate([(0, start, None), (1, end, ease_out_back)], 0.35, self._tab_ready)   # 從邊緣滑出
        else:
            self._animate([(0, start, None), (1, end, ease_in)], 0.22)             # 收回邊緣外

    def _panel_ready(self):
        if self.mode == PANEL_MODE:
            self._pack_panel()

    def _tab_ready(self):
        if self.mode == TAB_MODE:
            self._pack_tab()
            self._update_tab()

    # ------------------------------------------------------------------
    # 顯示 / 隱藏
    # ------------------------------------------------------------------

    def show(self, for_alert=False):
        self.visible = True
        self.mode = None
        self._idle_since = time.monotonic()
        self._dwell_since = None
        self._geometry = None
        self._apply_geometry(*self._target(HIDDEN))
        self._hide_from_taskbar()
        self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        if not for_alert:
            self._set_mode(TAB_MODE if self._is_working() else HIDDEN)
        self._tick()
        self._poll()

    def hide(self):
        self.visible = False
        self._dragging = False
        for attr in ("_tick_id", "_hover_id", "_anim_id", "_tab_anim_id"):
            after_id = getattr(self, attr)
            if after_id:
                self.after_cancel(after_id)
                setattr(self, attr, None)
        self.tab.pack_forget()
        self.tab.place_forget()
        self.panel.pack_forget()
        self._geometry = None
        self.mode = None
        self._shift = 0.0
        if self._edge_job is not None:
            self.after_cancel(self._edge_job)
            self._edge_job = None
        self.edge_layer.hide()
        self.withdraw()

    # ------------------------------------------------------------------
    # 滑鼠與狀態
    # ------------------------------------------------------------------

    def _pointer(self):
        return self.winfo_pointerxy()

    def _edge_distance(self, x, y):
        """(滑鼠離停靠邊的距離, 沿著停靠邊的座標)，實際像素。角落用離兩條邊比較近的那條。"""
        left, top, right, bottom = self._work_area()
        if self.corner:
            dx = x - left if self.edge.endswith("left") else right - 1 - x
            dy = y - top if self.edge.startswith("top") else bottom - 1 - y
            return min(dx, dy), (dx, dy)
        return {"top": (y - top, x), "bottom": (bottom - 1 - y, x),
                "left": (x - left, y), "right": (right - 1 - x, y)}[self.edge]

    def _over_window(self, x, y):
        distance, along = self._edge_distance(x, y)
        left, top, right, bottom = self._work_area()
        if self.corner:
            dx, dy = along
            reach_x = max(0, self.winfo_rootx() + self.winfo_width() - left) if self.edge.endswith("left") \
                else max(0, right - self.winfo_rootx())
            reach_y = max(0, self.winfo_rooty() + self.winfo_height() - top) if self.edge.startswith("top") \
                else max(0, bottom - self.winfo_rooty())
            if self.mode == TAB_MODE:
                return 3 <= min(dx, dy) and dx <= reach_x + 6 and dy <= reach_y + 6
            if self.mode == PANEL_MODE:
                return 0 <= dx <= reach_x and 0 <= dy <= reach_y
            return False
        if self.vertical:
            start, length, depth = self.winfo_rooty(), self.winfo_height(), self.winfo_width()
        else:
            start, length, depth = self.winfo_rootx(), self.winfo_width(), self.winfo_height()
        if self.mode == TAB_MODE:
            # 感應範圍放大一點；但貼著螢幕邊緣（停留叫出凸片的位置）不算，要往內碰到凸片才彈出
            visible = round(TAB_VISIBLE * self._scale())
            return start - 16 <= along < start + length + 16 and 3 <= distance <= visible + 6
        if self.mode == PANEL_MODE:
            # 面板與螢幕邊緣之間的空隙也算在內，滑鼠從凸片移向面板時才不會收回
            reach = round((0 if self.notch else TOP_MARGIN) * self._scale()) + depth
            return start <= along < start + length and 0 <= distance < reach
        return False

    def _at_edge(self, x, y):
        """叫出凸片的位置：滑鼠貼在停靠邊（靈動島附近），或貼在螢幕頂端中央（停在別處也找得到）。"""
        left, top, right, bottom = self._work_area()
        zone = DWELL_ZONE * self._scale()
        if 0 <= y - top <= 2 and abs(x - (left + right) / 2) <= zone and left <= x < right:
            return True
        distance, along = self._edge_distance(x, y)
        if self.corner:
            dx, dy = along
            corner_zone = CORNER_ZONE * self._scale()
            return 0 <= distance <= 2 and dx <= corner_zone and dy <= corner_zone
        center = (top + self.pos * (bottom - top)) if self.vertical else (left + self.pos * (right - left))
        inside = (top <= y < bottom) if not self.vertical else (left <= x < right)
        return inside and 0 <= distance <= 2 and abs(along - center) <= zone

    # --- Alt + 拖曳：沿著螢幕邊緣移動 ---

    def _setup_drag(self):
        for sequence, handler in (("<ButtonPress-1>", self._drag_start), ("<B1-Motion>", self._drag_move),
                                  ("<ButtonRelease-1>", self._drag_end)):
            self.bind_all(sequence, handler, add="+")

    def _is_mine(self, event):
        try:
            return event.widget.winfo_toplevel() is self
        except Exception:
            return False

    @staticmethod
    def _alt_down():
        try:
            import ctypes
            return bool(ctypes.windll.user32.GetAsyncKeyState(0x12) & 0x8000)      # VK_MENU
        except Exception:
            return False

    def _drag_start(self, event):
        if self.visible and self._is_mine(event) and self._alt_down():
            self._dragging = True
            if self._anim_id is not None:
                self.after_cancel(self._anim_id)
                self._anim_id = None

    def _drag_move(self, event):
        if not self._dragging:
            return
        self._anchor = (event.x_root, event.y_root)
        self._shift = 0.0                      # 拖到新位置：以新的停靠位置為準
        left, top, right, bottom = self._work_area()
        x, y = event.x_root, event.y_root
        # 只能停在上方、左右兩側和上方兩個角落（拖到下半部時吸附到最近的左右兩側）
        distances = {"top": y - top, "left": x - left, "right": right - x}
        edge = min(distances, key=distances.get)
        corner_zone = CORNER_ZONE * self._scale()
        horizontal = "left" if distances["left"] <= distances["right"] else "right"
        if distances[horizontal] <= corner_zone and distances["top"] <= corner_zone:
            edge = f"top-{horizontal}"
        changed = edge != self.edge
        self.edge = edge
        if self.vertical:
            self.pos = min(1.0, max(0.0, (y - top) / max(1, bottom - top)))
        elif not self.corner:
            self.pos = min(1.0, max(0.0, (x - left) / max(1, right - left)))
        mode = self.mode or TAB_MODE
        self._apply_geometry(*self._target(mode))
        if changed:
            self.tab.pack_forget()
            self.tab.place_forget()
            self.panel.pack_forget()
            (self._pack_tab if mode == TAB_MODE else self._pack_panel)()

    def _drag_end(self, _event):
        if self._dragging:
            self._dragging = False
            self._save_dock()

    def clip(self):
        if self._clip_url and time.monotonic() < self._clip_until:
            return self._clip_url
        self._clip_url = None
        return None

    def notify_clip(self, url):
        """主程式偵測到新的 YouTube 網址（剪貼簿）。"""
        self._clip_url = url
        self._clip_until = time.monotonic() + CLIPBOARD_PROMPT_S

    def notify_event(self, text, icon, seconds=8):
        """短暫通知：凸片顯示幾秒（靈動島沒在顯示時不打擾）。"""
        if self.visible:
            self._event = (text, icon, time.monotonic() + seconds)

    def event(self):
        if self._event and time.monotonic() < self._event[2]:
            return self._event
        self._event = None
        return None

    def external(self, paused=False):
        """其他程式正在播放的內容（本程式自己在播時不算）。

        本程式的歌播完或暫停後，其他程式開始播放就換成顯示它。
        paused=True：剛才顯示的是其他程式、現在被暫停了，也回傳（面板要留著讓使用者按繼續）。
        那個程式的視窗開在畫面上（沒有最小化）時不顯示；最小化或收到背景後才顯示。
        """
        if self.app.music.playing or self.app.video.active:
            self._external_seen = None
            return None
        if not self.shows("external"):
            return None
        snapshot = getattr(self.app, "media_sessions", None) and self.app.media_sessions.snapshot
        if not snapshot or snapshot.get("window_open"):     # 那個程式的視窗開著：本來就看得到，不顯示
            return None
        now = time.monotonic()
        if snapshot.get("playing"):
            self._external_seen = now
            return snapshot
        recent = self._external_seen is not None and now - self._external_seen < EXTERNAL_PAUSED_KEEP_S
        return snapshot if paused and recent else None

    def busy_agent(self):
        if not self.shows("agents"):
            return None
        return next((a for a in getattr(self.app, "agent_sessions", []) if a["status"] in ("working", "tool")), None)

    def _is_working(self):
        media = self.shows("music") and (self.app.video.active or self.app.music.playing)
        transfers = self.shows("downloads") and (self.app.queue.active or self.tools())
        return bool(self.clip() or self.event() or media or self.external() or transfers or self.busy_agent())

    def _poll(self):
        self._hover_id = None
        if not self.visible:
            return
        if self._dragging:                     # 拖曳中不切換狀態
            self._hover_id = self.after(HOVER_POLL_MS, self._poll)
            return
        now = time.monotonic()
        x, y = self._pointer()
        working = self._is_working()
        if working:
            self._idle_since = None
        elif self._idle_since is None:
            self._idle_since = now

        if self._over_window(x, y):
            self._left_at = None
            self._set_mode(PANEL_MODE)
        elif self.mode == PANEL_MODE:
            if self._alert is None:            # 提醒還沒處理時不收回
                self._left_at = self._left_at or now
                if now - self._left_at > COLLAPSE_DELAY_S:
                    self._left_at = None
                    self._idle_since = None if working else now
                    self._set_mode(TAB_MODE)
        elif self.mode == TAB_MODE:
            if (not working and not self._at_edge(x, y) and now > self._peek_until
                    and self._idle_since and now - self._idle_since > IDLE_HIDE_S):
                self._set_mode(HIDDEN)
        else:   # HIDDEN
            if (self.app.winfo_viewable() and self._alert is None and not self._dragging
                    and now > self._peek_until):   # 從設定頁預覽時先留著
                self.hide()                    # 主視窗開著（例如預覽或提醒結束後）就完全收起
                return
            if self._at_edge(x, y):
                self._dwell_since = self._dwell_since or now
            else:
                self._dwell_since = None
            if working or (self._dwell_since and now - self._dwell_since > self._dwell_s()):
                if not working:
                    self._peek_until = now + PEEK_HOLD_S
                self._dwell_since = None
                self._idle_since = None if working else now
                self._set_mode(TAB_MODE)
        self._hover_id = self.after(HOVER_POLL_MS, self._poll)

    # ------------------------------------------------------------------
    # 狀態摘要（分頁共用）
    # ------------------------------------------------------------------

    def downloads(self):
        """(文字, 進度 0~1, 是否全部暫停中)；沒有下載時回傳 None。"""
        active = self.app.queue.active
        paused = [item for item in self.app.queue.items if item.state == dq.PAUSED]
        if not active and not paused:
            return None
        running = [item for item in active if item.state == dq.RUNNING]
        percent = (sum(item.progress.percent for item in running) / len(running)) if running else 0.0
        if running:
            more = f"（共 {len(active)} 個）" if len(active) > 1 else ""
            return f"{percent:.0f}%{more}　{running[0].title}", percent / 100, False
        if active:
            return f"{len(active)} 個下載等待中", 0.0, False
        return f"{len(paused)} 個下載已暫停", 0.0, True

    def tools(self):
        tools = self.app.pages.get("tools")
        return tools.progress_summary() if tools is not None and tools.busy else None

    def download_clipboard(self):
        url, self._clip_url = self._clip_url, None
        if url:
            self.download_url(url)

    def download_url(self, url):
        page = self.app.pages["download"]
        page.set_url(url)
        page.add_to_queue()
        self.flash("已加入下載")

    # ------------------------------------------------------------------
    # 內容更新
    # ------------------------------------------------------------------

    def _tick(self):
        self._tick_id = None
        if not self.visible:
            return
        self.refresh()
        self._tick_id = self.after(TICK_MS, self._tick)

    def refresh(self):
        if not self.visible:
            return
        if self.mode == TAB_MODE:
            self._update_tab()
        elif self.mode == PANEL_MODE and self._anim_id is None:
            self.pages[self.current_tab].update()
            self._resize_panel()

    def _update_tab(self):
        """凸片一次只顯示一種狀態：剪貼簿 → 影片 → 音樂 → 下載 → 轉檔；閒置時顯示時間。"""
        controller = self.app.music
        track, video, downloads, tools, clip = (controller.current, self.app.video.summary(), self.downloads(),
                                                self.tools(), self.clip())
        external, event, agent = self.external(paused=True), self.event(), self.busy_agent()
        if not self.shows("music"):
            track, video = None, None
        if not self.shows("downloads"):
            downloads, tools = None, None
        cover = None
        if event:
            items, marquee = [("glyph", event[1])], event[0]
        elif clip:
            items, marquee = [("glyph", t.Icon.PASTE)], "偵測到 YouTube 網址　·　移過來下載"
        elif video:
            items, marquee = [("glyph", t.Icon.MOVIE)], f"{video[0]}　·　{video[1]}"
        elif external:                        # 本程式在播放時 external 是 None；播完、暫停後才輪到其他程式
            items, marquee = [("eq", external["playing"])], f"{external['title']}　·　{external['app']}"
            if external.get("thumbnail"):
                cover = (external["key"], external["thumbnail"])
        elif track is not None and (controller.playing or not (downloads or tools)):
            items, marquee = [("eq", controller.playing)], track.title
        elif downloads:
            items, marquee = [("glyph", t.Icon.DOWNLOAD), ("bar", None if downloads[2] else downloads[1],
                                                           downloads[2])], ""
        elif tools:
            items, marquee = [("spinner", None), ("bar", tools[2], False)], ""
        elif agent:
            items, marquee = [("spinner", None)], f"{agent['agent']}　·　{agent['project']}　·　{agent['text']}"
        else:
            items, marquee = [("glyph", island_tabs.ICON_CLOCK)], f"{time.strftime('%H:%M')}　{self.date_text()}"
        if marquee != self._marquee:
            self._marquee, self._marquee_started = marquee, time.monotonic()
        self._tab_items, self._tab_cover = items, cover
        # 同時有第二件事（下載、轉檔，或主畫面是下載時的音樂）就分裂出小泡泡
        main_kind = items[0][0] if items else None
        second = None
        if downloads and items[0][1:2] != (t.Icon.DOWNLOAD,):
            second = ("download", None if downloads[2] else downloads[1])
        elif tools and main_kind != "spinner":
            second = ("tools", tools[2])
        elif track is not None and controller.playing and main_kind != "eq":
            second = ("eq",)
        self._set_bubble(second if self._bubble_allowed() else None)
        if self._tab_anim_id is None:
            self._tab_frame()

    def _tab_frame(self):
        self._tab_anim_id = None
        if not self.visible or self.mode != TAB_MODE:
            return
        self._draw_tab()
        if self._bubble > 0.01 and self._geometry is not None and self._anim_id is None:
            s = self._scale()
            main_width = round((self._geometry[0] + (2 * SHOULDER if self.notch else 0)) * s)
            height = round(self._geometry[1] * s)
            cx, cy, r = self._bubble_center(main_width, height, s)
            self._draw_bubble_content(cx, cy, r * min(1.0, 0.55 + 0.45 * self._bubble), s)
        self._tab_anim_id = self.after(TAB_FRAME_MS, self._tab_frame)

    def _draw_tab(self):
        canvas = self.tab_canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 10 or height < 6:
            return
        s = self._scale()
        now = time.monotonic() - self._tab_started
        if self.corner:
            self._draw_tab_corner(canvas, width, height, s, now)
            return
        if self.vertical:
            self._draw_tab_vertical(canvas, width, height, s, now)
            return
        cy = height / 2
        gap = 10 * s
        widths = {"glyph": 16 * s, "eq": self._eq_size(height, s), "bar": 64 * s, "spinner": 14 * s}
        left_total = sum(widths[item[0]] for item in self._tab_items) + gap * (len(self._tab_items) - 1)
        if self._marquee:
            # 先畫文字，再用底色蓋住左側，左側的小動畫畫在最上面
            x0 = left_total + gap
            font = (t.FONT_FAMILY, -round(12 * s))
            text_id = canvas.create_text(0, cy, text=self._marquee, fill=self.c["text"], font=font, anchor="w")
            bbox = canvas.bbox(text_id)
            text_width = bbox[2] - bbox[0]
            if text_width <= width - x0:
                canvas.coords(text_id, x0, cy)
            else:
                # 依時間計算位置（不受畫面更新頻率影響）；每一輪開頭先停一下再捲動
                spacing = 40 * s
                loop = text_width + spacing
                cycle = MARQUEE_PAUSE_S + loop / (MARQUEE_SPEED * s)
                elapsed = (time.monotonic() - self._marquee_started) % cycle
                offset = max(0.0, elapsed - MARQUEE_PAUSE_S) * MARQUEE_SPEED * s
                canvas.coords(text_id, x0 - offset, cy)
                canvas.create_text(x0 - offset + loop, cy, text=self._marquee, fill=self.c["text"], font=font,
                                   anchor="w")
            canvas.create_rectangle(0, 0, x0 - 2, height, fill=self.c["bg"], outline="")
            x = 0.0
        else:
            x = max(0.0, (width - left_total) / 2)
        for item in self._tab_items:
            self._draw_item(canvas, item, x, cy, height, s, now, widths[item[0]])
            x += widths[item[0]] + gap

    def _draw_item(self, canvas, item, x, cy, height, s, now, size):
        kind, accent = item[0], self.accent
        if kind == "glyph":
            canvas.create_text(x + size / 2, cy, text=item[1], fill=self.c["text"],
                               font=(t.icon_font()[0], -round(13 * s)))
        elif kind == "eq":
            self._draw_eq_item(canvas, x + size / 2, cy, size, height - 6 * s, s, now, item[1])
        elif kind == "bar":
            fraction, paused = item[1], item[2]
            line_w = 4 * s
            x1 = x + size
            canvas.create_line(x + line_w, cy, x1 - line_w, cy, fill=self.c["track"], width=line_w, capstyle="round")
            color = self.c["muted"] if paused else accent
            if fraction is None and not paused:
                span = (x1 - x - 2 * line_w) * 0.3
                pos = (math.sin(now * 3) + 1) / 2 * (x1 - x - 2 * line_w - span)
                canvas.create_line(x + line_w + pos, cy, x + line_w + pos + span, cy, fill=color, width=line_w,
                                   capstyle="round")
            elif fraction:
                end = x + line_w + (x1 - x - 2 * line_w) * max(0.0, min(fraction, 1.0))
                canvas.create_line(x + line_w, cy, max(end, x + line_w + 1), cy, fill=color, width=line_w,
                                   capstyle="round")
        elif kind == "spinner":
            r = 5.5 * s
            cx = x + size / 2
            canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=-(now * 360) % 360, extent=270, style="arc",
                              outline=accent, width=2 * s)

    def _eq_size(self, thickness, s):
        """音量條在凸片上佔的大小；底下有縮圖時是縮圖的邊長（thickness：凸片的厚度）。"""
        if self._tab_cover is None:
            return 22 * s
        return max(14 * s, min(thickness - 4 * s, 26 * s))

    def _draw_eq(self, canvas, cx, cy, full, s, now, playing, color, bar_w=None, tags=None):
        """五條圓頭、上下置中的音量條，以 (cx, cy) 為中心；full 是最高那一條的高度。"""
        bar_w = bar_w or 2.4 * s
        step = bar_w * 1.9
        x0 = cx - step * (len(EQ_SHAPE) - 1) / 2
        for i, base in enumerate(EQ_SHAPE):
            level = base * (0.68 + 0.32 * math.sin(now * (EQ_SPEED + i * 0.37) + i * 1.9)) if playing else base * 0.5
            half = max(0.4, (full * level - bar_w) / 2)        # 圓頭會再多出半個寬度
            bx = x0 + i * step
            canvas.create_line(bx, cy - half, bx, cy + half, fill=color, width=bar_w, capstyle="round",
                               tags=tags or ())

    def _draw_eq_item(self, canvas, cx, cy, size, full, s, now, playing):
        """凸片上的音量條；其他程式有提供縮圖時，縮圖墊在底下、音量條疊在上面。"""
        photo = self._cover_image(round(size)) if self._tab_cover is not None else None
        if photo is None:
            self._draw_eq(canvas, cx, cy, full, s, now, playing, self.accent if playing else self.c["muted"])
            return
        canvas.create_image(cx, cy, image=photo)
        self._draw_eq(canvas, cx, cy, size * 0.62, s, now, playing, "#ffffff" if playing else "#c8c8c8",
                      bar_w=max(1.6 * s, size * 0.085))

    def _cover_image(self, side):
        """縮圖：置中裁成正方形、圓角、調暗（白色音量條才看得清楚）。圖片壞掉時回傳 None。"""
        key = (self._tab_cover[0], side)
        if self._cover_photo[0] != key:
            photo = None
            try:
                picture = Image.open(io.BytesIO(self._tab_cover[1])).convert("RGB")
                short = min(picture.size)
                left, top = (picture.width - short) // 2, (picture.height - short) // 2
                picture = picture.crop((left, top, left + short, top + short)).resize((side, side), Image.LANCZOS)
                picture = ImageEnhance.Brightness(picture).enhance(0.55).convert("RGBA")
                mask = Image.new("L", (side * 4, side * 4), 0)
                ImageDraw.Draw(mask).rounded_rectangle((0, 0, side * 4 - 1, side * 4 - 1), side, fill=255)
                picture.putalpha(mask.resize((side, side), Image.LANCZOS))
                photo = ImageTk.PhotoImage(picture, master=self)
            except Exception:
                photo = None
            self._cover_photo = (key, photo)
        return self._cover_photo[1]

    def _draw_tab_corner(self, canvas, width, height, s, now):
        """角落：露出的一角只放一個小動畫；下載 / 轉檔畫成環狀進度。"""
        cx, cy = width / 2, height / 2
        kinds = [item[0] for item in self._tab_items]
        bar = next((item for item in self._tab_items if item[0] == "bar"), None)
        r = min(width, height) / 2 - 2 * s
        accent = self.accent
        if "eq" in kinds:
            playing = self._tab_items[kinds.index("eq")][1]
            self._draw_eq(canvas, cx, cy, r * 1.3, s, now, playing, accent if playing else self.c["muted"])
            return
        if bar is not None:
            fraction, paused = bar[1], bar[2]
            canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=self.c["track"], width=3 * s)
            color = self.c["muted"] if paused else accent
            if fraction is None and not paused:
                canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=-(now * 300) % 360, extent=90, style="arc",
                                  outline=color, width=3 * s)
            elif fraction:
                canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=90, extent=-359.9 * min(fraction, 1.0),
                                  style="arc", outline=color, width=3 * s)
        if "spinner" in kinds and bar is None:
            canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=-(now * 360) % 360, extent=270, style="arc",
                              outline=accent, width=2 * s)
        glyph = next((item[1] for item in self._tab_items if item[0] == "glyph"), None)
        if glyph:
            canvas.create_text(cx, cy, text=glyph, fill=self.c["text"], font=(t.icon_font()[0], -round(12 * s)))

    def _draw_tab_vertical(self, canvas, width, height, s, now):
        """停靠在左右兩側：直的凸片，小動畫由上往下排，文字轉成直的接在下面（太長就往上捲動）。"""
        cx = width / 2
        sizes = {"glyph": 16 * s, "eq": self._eq_size(width, s), "bar": 54 * s, "spinner": 14 * s}
        gap = 8 * s
        total = sum(sizes[item[0]] for item in self._tab_items) + gap * (len(self._tab_items) - 1)
        if self._marquee:
            # 和橫的凸片一樣：先畫文字，再用底色蓋住上面那一段，小動畫畫在最上面
            y0 = total + gap
            font = (t.FONT_FAMILY, -round(12 * s))
            text_id = canvas.create_text(cx, 0, text=self._marquee, fill=self.c["text"], font=font, anchor="w",
                                         angle=270)
            bbox = canvas.bbox(text_id)
            text_length = bbox[3] - bbox[1]
            if text_length <= height - y0:
                canvas.coords(text_id, cx, y0)
            else:
                spacing = 40 * s
                loop = text_length + spacing
                cycle = MARQUEE_PAUSE_S + loop / (MARQUEE_SPEED * s)
                elapsed = (time.monotonic() - self._marquee_started) % cycle
                offset = max(0.0, elapsed - MARQUEE_PAUSE_S) * MARQUEE_SPEED * s
                canvas.coords(text_id, cx, y0 - offset)
                canvas.create_text(cx, y0 - offset + loop, text=self._marquee, fill=self.c["text"], font=font,
                                   anchor="w", angle=270)
            canvas.create_rectangle(0, 0, width, y0 - 2, fill=self.c["bg"], outline="")
            y = 0.0
        else:
            y = max(0.0, (height - total) / 2)
        accent = self.accent
        for item in self._tab_items:
            kind, size = item[0], sizes[item[0]]
            if kind == "glyph":
                canvas.create_text(cx, y + size / 2, text=item[1], fill=self.c["text"],
                                   font=(t.icon_font()[0], -round(13 * s)))
            elif kind == "eq":
                self._draw_eq_item(canvas, cx, y + size / 2, size, min(size, 18 * s), s, now, item[1])
            elif kind == "bar":
                fraction, paused = item[1], item[2]
                line_w = 4 * s
                y0, y1 = y + line_w, y + size - line_w
                canvas.create_line(cx, y0, cx, y1, fill=self.c["track"], width=line_w, capstyle="round")
                color = self.c["muted"] if paused else accent
                if fraction is None and not paused:
                    span = (y1 - y0) * 0.3
                    pos = (math.sin(now * 3) + 1) / 2 * (y1 - y0 - span)
                    canvas.create_line(cx, y0 + pos, cx, y0 + pos + span, fill=color, width=line_w, capstyle="round")
                elif fraction:
                    canvas.create_line(cx, y0, cx, max(y0 + 1, y0 + (y1 - y0) * min(fraction, 1.0)), fill=color,
                                       width=line_w, capstyle="round")
            elif kind == "spinner":
                r = 5.5 * s
                cy = y + size / 2
                canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=-(now * 360) % 360, extent=270, style="arc",
                                  outline=accent, width=2 * s)
            y += size + gap
