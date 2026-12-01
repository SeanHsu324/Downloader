'''字型、顏色與主題色管理。'''

import colorsys
import tkinter.font as tkfont

import customtkinter as ctk

# --- 字型 ---
FONT_FAMILY = "Microsoft JhengHei UI"     # 找不到時 Tk 會自動改用預設字型

FONT_H1 = (FONT_FAMILY, 22, "bold")
FONT_H2 = (FONT_FAMILY, 15, "bold")
FONT_BODY = (FONT_FAMILY, 14)
FONT_BUTTON = (FONT_FAMILY, 14, "bold")
FONT_BIG_BUTTON = (FONT_FAMILY, 16, "bold")
FONT_SMALL = (FONT_FAMILY, 12)
FONT_NAV = (FONT_FAMILY, 14)
MENU_FONT = (FONT_FAMILY, 11)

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


# --- 顏色（淺色, 深色）---
# 灰階分四層，層與層之間拉開明度差，不靠細框線分隔：
#   側邊欄（最深）< 頁面背景 < 卡片 < 卡片上的按鈕、輸入框等互動元件
SIDEBAR_BG = ("#E9E9EB", "#161616")
PAGE_BG = ("#F5F5F7", "#1D1D1D")
CARD_BG = ("#FFFFFF", "#272727")
ROW_BG = ("#ECECEE", "#333333")          # 次要按鈕、卡片中的區塊
ROW_HOVER = ("#DFDFE2", "#3D3D3D")
INPUT_BG = ("#FFFFFF", "#2C2C2C")
INPUT_BORDER = ("#D2D2D6", "#404040")
DISABLED_BG = ("#E6E6E8", "#2E2E2E")      # 尚未可用的主要按鈕 / 選單
DISABLED_TEXT = ("#A3A3A8", "#6B6B6B")
MUTED_TEXT = ("gray40", "gray62")
NAV_TEXT = ("gray15", "gray88")
NAV_HOVER = ("#DCDCE0", "#242424")
SUCCESS_TEXT = ("#2E7D32", "#81C784")


def _install_palette():
    """把預設元件顏色換成上面的灰階（必須在建立任何元件之前執行）。"""
    theme = ctk.ThemeManager.theme
    theme["CTk"]["fg_color"] = list(PAGE_BG)
    theme["CTkToplevel"]["fg_color"] = list(PAGE_BG)
    theme["CTkFrame"]["fg_color"] = list(CARD_BG)
    theme["CTkFrame"]["top_fg_color"] = list(ROW_BG)
    theme["CTkEntry"]["fg_color"] = list(INPUT_BG)
    theme["CTkEntry"]["border_color"] = list(INPUT_BORDER)
    theme["CTkScrollbar"]["button_color"] = ["#C9C9CE", "#3A3A3A"]
    theme["CTkScrollbar"]["button_hover_color"] = ["#B4B4BA", "#4A4A4A"]
    theme["CTkCheckBox"]["border_color"] = ["#9A9AA0", "#6A6A6A"]
    theme["CTkSwitch"]["fg_color"] = ["#CFCFD4", "#3E3E3E"]


_install_palette()

CORNER = 10
CONTROL_HEIGHT = 36

BACKGROUND_MODES = {"深色": "Dark", "淺色": "Light", "系統": "System"}

MENU_PALETTES = {
    "Dark": {"bg": "#2a2a2a", "fg": "white", "activebackground": "#3e3e3e", "activeforeground": "white"},
    "Light": {"bg": "#f0f0f0", "fg": "black", "activebackground": "#d9d9d9", "activeforeground": "black"},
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
        elif self._options.get(widget, lambda: True)():
            widget.configure(fg_color=fg, text_color=text, button_color=hover,
                             button_hover_color=darken_color(hover, 10))
        else:
            widget.configure(fg_color=ROW_BG, text_color=NAV_TEXT, button_color=ROW_HOVER,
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
        widget.configure(fg_color=fg, text_color=text)
        if isinstance(widget, ctk.CTkOptionMenu):
            widget.configure(button_color=hover, button_hover_color=darken_color(hover, 10))

    def _apply_segmented(self, widget):
        fg, text, hover = self.colors
        # 預設未選取項目是灰底白字，淺色模式下幾乎看不到，改成跟著模式調整
        widget.configure(selected_color=fg, selected_hover_color=hover,
                         unselected_color=ROW_BG, unselected_hover_color=ROW_HOVER,
                         fg_color=ROW_BG, text_color=("gray10", "gray92"))

    def _apply_progress(self, widget):
        widget.configure(progress_color=self.colors[0])

    def _apply_tabview(self, widget):
        fg, _, hover = self.colors
        widget.configure(segmented_button_selected_color=fg, segmented_button_selected_hover_color=hover)

    def _apply_menu(self, menu):
        mode = self.settings.get("background_color")
        if mode == "System":
            mode = ctk.get_appearance_mode()
        palette = MENU_PALETTES.get(mode, MENU_PALETTES["Light"])
        menu.configure(font=MENU_FONT, **palette)
