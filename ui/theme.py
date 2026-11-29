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
SIDEBAR_BG = ("gray88", "gray11")
CARD_BG = ("gray96", "gray18")
ROW_BG = ("gray91", "gray22")
MUTED_TEXT = ("gray35", "gray65")
NAV_TEXT = ("gray15", "gray88")
NAV_HOVER = ("gray80", "gray20")
SUCCESS_TEXT = ("#2E7D32", "#81C784")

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
        for widget in self._tabviews:
            self._apply_tabview(widget)
        for menu in self._menus:
            self._apply_menu(menu)
        for callback in self._callbacks:
            callback()

    def _apply_button(self, widget):
        fg, text, hover = self.colors
        widget.configure(fg_color=fg, text_color=text, hover_color=hover)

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
                         unselected_color=("gray80", "gray25"), unselected_hover_color=("gray72", "gray32"),
                         fg_color=("gray80", "gray25"), text_color=("gray10", "gray92"))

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
