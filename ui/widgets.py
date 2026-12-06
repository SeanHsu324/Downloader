'''共用元件：頁面基底、卡片、圖示按鈕、「⋯」選單按鈕、提示框。'''

import tkinter as tk

import customtkinter as ctk

from ui import theme as t

PAGE_PADDING = 28


class Page(ctk.CTkFrame):
    """所有頁面的基底：上方標題列 + self.body 內容區。

    子類別設定 title / subtitle，並把元件放進 self.body（grid 或 pack 皆可），
    標題列右側的按鈕放進 self.actions。
    """

    title = ""
    subtitle = ""

    def __init__(self, app):
        super().__init__(app.content, fg_color="transparent")
        self.app = app
        self.settings = app.settings
        self.theme = app.theme

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=PAGE_PADDING, pady=(PAGE_PADDING - 4, 14))
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left")
        ctk.CTkLabel(titles, text=self.title, font=t.FONT_H1, anchor="w").pack(anchor="w")
        if self.subtitle:
            ctk.CTkLabel(titles, text=self.subtitle, font=t.FONT_SMALL, text_color=t.MUTED_TEXT,
                         anchor="w").pack(anchor="w", pady=(2, 0))
        # 空的 CTkFrame 預設 200x200，必須設成 0，否則標題列會被撐高
        self.actions = ctk.CTkFrame(header, fg_color="transparent", width=0, height=0)
        self.actions.pack(side="right")

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=PAGE_PADDING, pady=(0, PAGE_PADDING - 4))

    def on_show(self):
        """切換到此頁時呼叫。"""


class Card(ctk.CTkFrame):
    def __init__(self, master, title=None, **kwargs):
        kwargs.setdefault("fg_color", t.GLASS_CARD)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", t.GLASS_BORDER)
        kwargs.setdefault("corner_radius", t.CARD_RADIUS)
        super().__init__(master, **kwargs)
        if title:
            ctk.CTkLabel(self, text=title, font=t.FONT_H2, anchor="w").pack(fill="x", padx=20, pady=(16, 4))


def icon_button(master, theme, icon, command, tooltip=None, size=32, accent=True, text=None):
    """膠囊 / 圓形按鈕；text 不為 None 時顯示文字。accent=False 為中性灰的次要按鈕。"""
    if accent:      # 主要按鈕：玻璃膠囊，底下三個光源混色
        from ui.glass import GlassButton
        if text is None:
            button = GlassButton(master, text=icon, font=(t.FONT_FAMILY, 15), width=size, height=size, icon=True,
                                 command=command)
        else:
            button = GlassButton(master, text=f"{text}", font=t.FONT_BUTTON, height=size, command=command)
        theme.button(button)
    elif text is None:
        button = ctk.CTkButton(master, text=icon, font=t.icon_font(15), width=size, height=size,
                               corner_radius=t.PILL, command=command)
    else:
        button = ctk.CTkButton(master, text=f"{text}", font=t.FONT_BUTTON, height=size,
                               corner_radius=t.PILL, command=command)
    if not accent:
        button.configure(fg_color=t.ROW_BG, hover_color=t.ROW_HOVER, text_color=t.NAV_TEXT,
                         text_color_disabled=t.DISABLED_TEXT)
    if tooltip:
        ToolTip(button, tooltip)
    return button


def menu_button(master, theme, items, icon=t.Icon.MORE, tooltip="更多", size=32, text=None, ghost=False):
    """按一下彈出選單的按鈕（收納次要動作）。

    items：[(文字, 指令) 或 None（分隔線）]，或回傳這種清單的函式（每次打開時重新產生）。
    text 不為 None 時顯示「文字 ⌄」的膠囊按鈕（例如排序方式）。
    """
    menu = theme.menu(tk.Menu(master, tearoff=0))
    holder = {}

    def post():
        menu.delete(0, "end")
        for entry in (items() if callable(items) else items):
            if entry is None:
                menu.add_separator()
            else:
                label, command = entry[0], entry[1]
                state = "normal" if len(entry) < 3 or entry[2] else "disabled"
                menu.add_command(label=f"  {label}  ", command=command, state=state)
        button = holder["button"]
        menu.post(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height() + 4)

    if text is None:
        button = icon_button(master, theme, icon, post, tooltip=tooltip, size=size, accent=False)
        if ghost:
            button.configure(fg_color="transparent", hover_color=t.ROW_HOVER)
    else:
        button = ctk.CTkButton(master, text=f"{text}  ⌄", font=t.FONT_BODY, height=size, corner_radius=t.PILL,
                               command=post, fg_color=t.ROW_BG, hover_color=t.ROW_HOVER, text_color=t.NAV_TEXT)
    holder["button"] = button
    button.menu = menu
    return button


TIP_BG = "#2A2A2F"            # 提示框的顏色
TIP_KEY = "#2A2A2E"           # 提示視窗的透明色（和提示框幾乎一樣，圓角邊緣才不會有黑邊）


def _make_tool_window(window):
    """設成 Windows 的工具視窗：不會出現在工作列和 Alt+Tab。"""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        window.update_idletasks()
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        style = user32.GetWindowLongW(hwnd, -20)                          # GWL_EXSTYLE
        user32.SetWindowLongW(hwnd, -20, (style | 0x80 | 0x08000000) & ~0x40000)   # TOOLWINDOW|NOACTIVATE，去掉 APPWINDOW
    except Exception:
        pass


class ToolTip:
    """滑鼠移到元件上時顯示提示；text_provider 可為字串或回傳字串的函式。"""

    DELAY_MS = 350

    def __init__(self, widget, text_provider):
        self.widget = widget
        self.text_provider = text_provider
        self.tipwindow = None
        self._after_id = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self.widget.after(self.DELAY_MS, self._show)

    def _cancel(self):
        if self._after_id:
            self.widget.after_cancel(self._after_id)
            self._after_id = None

    def _show(self):
        self._after_id = None
        text = self.text_provider() if callable(self.text_provider) else self.text_provider
        if self.tipwindow or not text or not self.widget.winfo_exists():
            return
        # 視窗本身是方的：背景設成透明色，四個角才不會露出方形的底色。
        # 透明色只比提示框的顏色差一點點，圓角邊緣的抗鋸齒混到它也看不出黑邊
        # 用一般的 tk.Toplevel：CTkToplevel 在 Windows 上會延後設定圖示、重新顯示視窗，提示框出現時
        # 工作列會多出一個 Python 圖示。再加上「工具視窗」樣式，保證不會出現在工作列
        self.tipwindow = tk.Toplevel(self.widget, bg=TIP_KEY)
        self.tipwindow.withdraw()
        self.tipwindow.wm_overrideredirect(True)
        self.tipwindow.attributes("-topmost", True)
        self.tipwindow.attributes("-transparentcolor", TIP_KEY)
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tipwindow.wm_geometry(f"+{x}+{y}")
        ctk.CTkLabel(
            self.tipwindow, text=text, justify="left", font=t.FONT_SMALL,
            fg_color=TIP_BG, bg_color=TIP_KEY, text_color="white",
            corner_radius=8, padx=10, pady=5, wraplength=360,
        ).pack()
        _make_tool_window(self.tipwindow)
        self.tipwindow.deiconify()

    def _hide(self, _event=None):
        self._cancel()
        if self.tipwindow:
            self.tipwindow.destroy()
            self.tipwindow = None
