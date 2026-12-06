'''字型、顏色與主題色管理。'''

import colorsys
import tkinter.font as tkfont

import customtkinter as ctk

# --- 字型 ---
FONT_FAMILY = "Microsoft JhengHei UI"     # 找不到時 Tk 會自動改用預設字型

FONT_H1 = (FONT_FAMILY, 28)           # 大標題用一般粗細，比較輕盈
FONT_H2 = (FONT_FAMILY, 17, "bold")
FONT_BODY = (FONT_FAMILY, 16)
FONT_BUTTON = (FONT_FAMILY, 16, "bold")
FONT_BIG_BUTTON = (FONT_FAMILY, 18, "bold")
FONT_SMALL = (FONT_FAMILY, 14)
FONT_NAV = (FONT_FAMILY, 16)
MENU_FONT = (FONT_FAMILY, 12)

# 舊名稱（仍被部分元件使用）
FONT_LARGE = FONT_BUTTON
FONT_NORMAL = FONT_BODY

_icon_family = None


def icon_font(size=16):
    """Windows 11 的 Segoe Fluent Icons；Windows 10 改用 Segoe MDL2 Assets。"""
    global _icon_family
    if _icon_family is None:
        families = set(tkfont.families())
        _icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families), "")
    return (_icon_family or FONT_FAMILY, size)


class Icon:
    """Segoe 圖示字型的字碼。"""
    MUSIC = ""
    MOVIE = ""
    PREVIOUS = ""
    NEXT = ""
    SHUFFLE = ""
    REPEAT_ALL = ""
    REPEAT_ONE = ""
    VOLUME = ""
    HEART = ""
    HEART_FILLED = ""
    ADD = ""
    REFRESH = ""
    SEARCH = ""
    DOWNLOAD = ""
    LIST = ""
    HISTORY = ""
    TOOLS = ""
    SETTINGS = ""
    HELP = ""
    PASTE = ""
    FOLDER = ""
    PAUSE = ""
    PLAY = ""
    CANCEL = ""
    RETRY = ""
    DELETE = ""
    MORE = "\uE712"
    ROBOT = "\uE99A"
    CLOSE = "\uE711"
    CHEVRON_DOWN = "\uE70D"


# --- 顏色（淺色, 深色）---
# 深色背景上浮著圓角卡片（bento 風格）；選取狀態用中性灰，主題色只用在主要按鈕、進度條與開關。
#   視窗 / 頁面背景（最深）< 側邊欄、卡片 < 卡片上的按鈕、輸入框
WINDOW_BG = ("#EEF2F5", "#101418")       # 對話框等其他視窗的底色
# 主視窗裡這個顏色是「透明色」：看得到後面背景視窗畫的光源與毛玻璃（見 ui/glass.py）。
# 選一個接近毛玻璃平均色、又不太會剛好出現在圖片裡的顏色（文字反鋸齒會混到這個顏色）。
GLASS_KEY = ("#EFF3F5", "#12161A")
PAGE_BG = GLASS_KEY
GLASS_TINT = ("#F6F9FA", "#161B20")       # 霧面玻璃的底色（與背景混合）
SIDEBAR_BG = GLASS_TINT
GLASS_CARD = GLASS_KEY                    # 玻璃上的卡片：透明 + 細邊框
GLASS_BORDER = ("#FFFFFF", "#2A333B")
CARD_BG = ("#FFFFFF", "#1A2026")          # 不透明的卡片（對話框、影院封面）
ROW_BG = ("#F5F8FA", "#222A31")           # 次要按鈕、卡片中的區塊
ROW_HOVER = ("#E7EDF1", "#2C353D")
INPUT_BG = ("#F7F9FB", "#171D22")
INPUT_BORDER = ("#D9E1E7", "#2E373F")
DISABLED_BG = ("#E9EEF1", "#222930")      # 尚未可用的主要按鈕 / 選單
DISABLED_TEXT = ("#A3AEB6", "#5B6670")
MUTED_TEXT = ("#6C7A85", "#8F9BA5")
NAV_TEXT = ("#1B2731", "#E3E9ED")
NAV_HOVER = ("#F1F4F7", "#232A31")
NAV_ACTIVE = ("#E9EEF2", "#2A3239")       # 歌單的選取狀態
SEGMENT_TRACK = ("#E5EBEF", "#20272E")    # 分段按鈕的軌道
SEGMENT_SELECTED = ("#FFFFFF", "#36404A")
SUCCESS_TEXT = ("#2E7D32", "#81C784")

CARD_RADIUS = 20
BUTTON_RADIUS = 10                        # 所有按鈕、輸入框、分段按鈕統一的圓角（圓角方形，不用膠囊形）
PILL = BUTTON_RADIUS                      # 舊名稱：原本是膠囊形
DEFAULT_ACCENT = "#3E6A85"                 # 霧藍：深淺色都看得清楚
OLD_DEFAULT_ACCENTS = ("#478058", "#8AB4F8")
OLD_BACKDROP_COLORS = "#7C5CFF,#466EFF,#28B4BE"
DEFAULT_BACKDROP_COLORS = "#7FA6BF,#A9D3C8,#C3CFE6"


def _install_palette():
    """把預設元件顏色與圓角換成上面的設定（必須在建立任何元件之前執行）。"""
    theme = ctk.ThemeManager.theme
    theme["CTk"]["fg_color"] = list(GLASS_KEY)
    theme["CTkToplevel"]["fg_color"] = list(WINDOW_BG)
    theme["CTkFrame"]["fg_color"] = list(CARD_BG)
    theme["CTkFrame"]["top_fg_color"] = list(ROW_BG)
    theme["CTkButton"]["corner_radius"] = PILL
    theme["CTkEntry"]["fg_color"] = list(INPUT_BG)
    theme["CTkEntry"]["border_color"] = list(INPUT_BORDER)
    theme["CTkEntry"]["border_width"] = 1
    theme["CTkEntry"]["corner_radius"] = PILL
    theme["CTkOptionMenu"]["corner_radius"] = BUTTON_RADIUS
    seg = theme["CTkSegmentedButton"]
    seg["fg_color"] = list(SEGMENT_TRACK)            # 按鈕之間的縫隙也是這個顏色（預設 gray29 會變成一條條亮線）
    seg["selected_color"] = seg["selected_hover_color"] = list(SEGMENT_SELECTED)
    seg["unselected_color"] = list(SEGMENT_TRACK)
    seg["unselected_hover_color"] = list(ROW_HOVER)
    seg["text_color"] = list(NAV_TEXT)
    seg["corner_radius"] = BUTTON_RADIUS
    theme["CTkComboBox"]["corner_radius"] = BUTTON_RADIUS
    theme["CTkScrollbar"]["button_color"] = ["#D2D2D8", "#2E2E33"]
    theme["CTkScrollbar"]["button_hover_color"] = ["#BCBCC4", "#3E3E44"]
    theme["CTkCheckBox"]["border_color"] = ["#A0A0A8", "#5A5A62"]
    theme["CTkCheckBox"]["corner_radius"] = 6
    theme["CTkSwitch"]["fg_color"] = ["#D6D6DC", "#34343A"]
    theme["CTkProgressBar"]["fg_color"] = ["#E4E4EA", "#2A2A2F"]


_install_palette()


def _speed_up_scrollbar():
    """CTkScrollbar 每次重畫都呼叫 update_idletasks()，會讓整個視窗在排版途中同步重繪一次：
    切換頁面、捲動時明顯卡頓。拿掉這個呼叫（Tk 閒置時本來就會重繪）。"""
    try:
        from customtkinter.windows.widgets.ctk_scrollbar import CTkScrollbar
    except Exception:
        return
    original = CTkScrollbar._draw

    def _draw(self, no_color_updates=False):
        canvas = self._canvas
        if "update_idletasks" not in canvas.__dict__:
            canvas.update_idletasks = lambda: None
        return original(self, no_color_updates)
    CTkScrollbar._draw = _draw


_speed_up_scrollbar()

CORNER = 10
CONTROL_HEIGHT = 36

BACKGROUND_MODES = {"深色": "Dark", "淺色": "Light", "系統": "System"}

MENU_PALETTES = {
    "Dark": {"bg": "#202024", "fg": "#E6E6EA", "activebackground": "#34343A", "activeforeground": "white",
             "relief": "flat", "borderwidth": 0, "activeborderwidth": 0},
    "Light": {"bg": "#FFFFFF", "fg": "#1C1C22", "activebackground": "#E8E8EE", "activeforeground": "black",
              "relief": "flat", "borderwidth": 0, "activeborderwidth": 0},
}


def is_light_color(hex_color: str) -> bool:
    hex_color = hex_color.lstrip("#")
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return (r * 299 + g * 587 + b * 114) / 1000 > 127


def darken_color(color: str, percent: float) -> str:
    color = color.lstrip("#")
    r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    l = max(0, l - (percent / 100))
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return f"#{int(r * 255):02X}{int(g * 255):02X}{int(b * 255):02X}"


class ThemeManager:
    """記錄需要套用主題色的元件；換色時一次更新全部。

    建立元件時呼叫 button()/field()/... 註冊；其他需要跟著換色的元件
    （例如側邊欄）用 on_apply() 註冊回呼。
    """

    def __init__(self, settings):
        self.settings = settings
        if (settings.get("subject_color") or "").upper() in (c.upper() for c in OLD_DEFAULT_ACCENTS):
            settings.update(subject_color=DEFAULT_ACCENT, text_color="white",
                            hover_color=darken_color(DEFAULT_ACCENT, 6))
        if (settings.get("backdrop_colors") or "").upper() == OLD_BACKDROP_COLORS:
            settings.set("backdrop_colors", DEFAULT_BACKDROP_COLORS)
        self._buttons = []
        self._fields = []      # 下拉選單、標籤、勾選框、開關
        self._segmented = []
        self._menus = []
        self._tabviews = []
        self._progress_bars = []
        self._options = {}
        self._callbacks = []

    # --- 註冊 ---

    def button(self, widget):
        self._buttons.append(widget)
        self._apply_button(widget)
        return widget

    def field(self, widget):
        self._fields.append(widget)
        self._apply_field(widget)
        return widget

    def segmented(self, widget):
        self._segmented.append(widget)
        self._apply_segmented(widget)
        return widget

    def progress(self, widget):
        self._progress_bars.append(widget)
        self._apply_progress(widget)
        return widget

    def tabview(self, widget):
        self._tabviews.append(widget)
        self._apply_tabview(widget)
        return widget

    def menu(self, menu):
        self._menus.append(menu)
        self._apply_menu(menu)
        return menu

    def on_apply(self, callback):
        self._callbacks.append(callback)
        callback()

    # --- 顏色 ---

    @property
    def colors(self):
        return (
            self.settings.get("subject_color"),
            self.settings.get("text_color"),
            self.settings.get("hover_color"),
        )

    def set_accent(self, color_code: str):
        self.settings.update(
            subject_color=color_code,
            text_color="black" if is_light_color(color_code) else "white",
            hover_color=darken_color(color_code, 20),
        )
        self.apply()

    def set_mode(self, mode: str):
        self.settings.set("background_color", mode)
        self.apply()

    def apply(self):
        ctk.set_appearance_mode(self.settings.get("background_color"))
        # 清單中的列會被刪除，先清掉已不存在的元件
        alive = lambda widgets: [w for w in widgets if w.winfo_exists()]
        self._buttons, self._fields = alive(self._buttons), alive(self._fields)
        self._segmented, self._tabviews = alive(self._segmented), alive(self._tabviews)
        self._progress_bars = alive(self._progress_bars)
        for widget in self._buttons:
            self._apply_button(widget)
        for widget in self._fields:
            self._apply_field(widget)
        for widget in self._segmented:
            self._apply_segmented(widget)
        for widget in self._progress_bars:
            self._apply_progress(widget)
        self._options = {w: f for w, f in self._options.items() if w.winfo_exists()}
        for widget in self._options:
            self._apply_option(widget)
        for widget in self._tabviews:
            self._apply_tabview(widget)
        for menu in self._menus:
            self._apply_menu(menu)
        for callback in self._callbacks:
            callback()

    def _apply_button(self, widget):
        fg, text, hover = self.colors
        if str(widget.cget("state")) == "disabled":
            # 還不能按（例如還沒輸入網址、還沒選檔案）：中性灰，不用主題色
            widget.configure(fg_color=DISABLED_BG, text_color_disabled=DISABLED_TEXT, hover_color=DISABLED_BG)
        else:
            widget.configure(fg_color=fg, text_color=text, hover_color=hover)

    def set_enabled(self, widget, enabled):
        """切換主要按鈕 / 選單的可用狀態，並換成對應的顏色。"""
        widget.configure(state="normal" if enabled else "disabled")
        if widget in self._buttons:
            self._apply_button(widget)
        elif widget in self._options:
            self._apply_option(widget)

    def option(self, widget, active=lambda: True):
        """下拉選單：active() 為 True 時用主題色，否則用中性灰；停用時再淡一階。"""
        self._options[widget] = active
        self._apply_option(widget)
        return widget

    def _apply_option(self, widget):
        fg, text, hover = self.colors
        if str(widget.cget("state")) == "disabled":
            widget.configure(fg_color=DISABLED_BG, button_color=DISABLED_BG, text_color_disabled=DISABLED_TEXT)
        else:
            widget.configure(fg_color=ROW_BG, text_color=NAV_TEXT, button_color=ROW_BG,
                             button_hover_color=ROW_HOVER)

    def refresh_option(self, widget):
        self._apply_option(widget)

    def _apply_field(self, widget):
        fg, text, hover = self.colors
        if isinstance(widget, ctk.CTkSwitch):
            widget.configure(progress_color=fg)
            return
        if isinstance(widget, ctk.CTkCheckBox):
            widget.configure(fg_color=fg, hover_color=hover, checkmark_color=text)
            return
        if isinstance(widget, ctk.CTkOptionMenu):
            widget.configure(fg_color=ROW_BG, text_color=NAV_TEXT, button_color=ROW_BG,
                             button_hover_color=ROW_HOVER)
            return
        widget.configure(fg_color=fg, text_color=text)

    def _apply_segmented(self, widget):
        if hasattr(widget, "redraw"):          # 玻璃滑塊的分段按鈕自己依主題重畫
            widget.redraw()
            return
        fg, text, hover = self.colors
        # 預設未選取項目是灰底白字，淺色模式下幾乎看不到，改成跟著模式調整
        widget.configure(selected_color=SEGMENT_SELECTED, selected_hover_color=SEGMENT_SELECTED,
                         unselected_color=SEGMENT_TRACK, unselected_hover_color=ROW_HOVER,
                         fg_color=SEGMENT_TRACK, text_color=NAV_TEXT, text_color_disabled=DISABLED_TEXT)

    def _apply_progress(self, widget):
        widget.configure(progress_color=self.colors[0])

    def _apply_tabview(self, widget):
        fg, _, hover = self.colors
        widget.configure(segmented_button_selected_color=SEGMENT_SELECTED,
                         segmented_button_selected_hover_color=SEGMENT_SELECTED)

    def _apply_menu(self, menu):
        mode = self.settings.get("background_color")
        if mode == "System":
            mode = ctk.get_appearance_mode()
        palette = MENU_PALETTES.get(mode, MENU_PALETTES["Light"])
        menu.configure(font=MENU_FONT, **palette)
