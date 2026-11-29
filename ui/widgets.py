'''共用元件：頁面基底、卡片、圖示按鈕、提示框。'''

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
        header.pack(fill="x", padx=PAGE_PADDING, pady=(PAGE_PADDING - 6, 12))
        titles = ctk.CTkFrame(header, fg_color="transparent")
        titles.pack(side="left")
        ctk.CTkLabel(titles, text=self.title, font=t.FONT_H1, anchor="w").pack(anchor="w")
        if self.subtitle:
            ctk.CTkLabel(titles, text=self.subtitle, font=t.FONT_SMALL, text_color=t.MUTED_TEXT,
                         anchor="w").pack(anchor="w")
        # 空的 CTkFrame 預設 200x200，必須設成 0，否則標題列會被撐高
        self.actions = ctk.CTkFrame(header, fg_color="transparent", width=0, height=0)
        self.actions.pack(side="right")

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=PAGE_PADDING, pady=(0, PAGE_PADDING - 8))

    def on_show(self):
        """切換到此頁時呼叫。"""


class Card(ctk.CTkFrame):
    def __init__(self, master, title=None, **kwargs):
        kwargs.setdefault("fg_color", t.CARD_BG)
        kwargs.setdefault("corner_radius", 12)
        super().__init__(master, **kwargs)
        if title:
            ctk.CTkLabel(self, text=title, font=t.FONT_H2, anchor="w").pack(fill="x", padx=18, pady=(14, 4))


def icon_button(master, theme, icon, command, tooltip=None, size=32, accent=True, text=None):
    """圖示按鈕；text 不為 None 時顯示「圖示 + 文字」（文字用一般字型的獨立按鈕寬度）。"""
    if text is None:
        button = ctk.CTkButton(master, text=icon, font=t.icon_font(14), width=size, height=size,
                               corner_radius=8, command=command)
    else:
        button = ctk.CTkButton(master, text=f"{text}", font=t.FONT_BUTTON, height=size,
                               corner_radius=8, command=command)
    if accent:
        theme.button(button)
    else:
        button.configure(fg_color=t.ROW_BG, hover_color=t.NAV_HOVER, text_color=t.NAV_TEXT)
    if tooltip:
        ToolTip(button, tooltip)
    return button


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
        self.tipwindow = ctk.CTkToplevel(self.widget)
        self.tipwindow.wm_overrideredirect(True)
        self.tipwindow.attributes("-topmost", True)
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tipwindow.wm_geometry(f"+{x}+{y}")
        ctk.CTkLabel(
            self.tipwindow, text=text, justify="left", font=t.FONT_SMALL,
            fg_color=("#3a3a3a", "#3a3a3a"), text_color="white",
            corner_radius=6, padx=10, pady=5, wraplength=360,
        ).pack(ipadx=1)

    def _hide(self, _event=None):
        self._cancel()
        if self.tipwindow:
            self.tipwindow.destroy()
            self.tipwindow = None
