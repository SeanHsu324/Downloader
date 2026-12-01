'''左側導覽列。'''

import customtkinter as ctk

from ui import motion
from ui import theme as t

INDICATOR_SIZE = (4, 20)


class NavItem(ctk.CTkFrame):
    """圖示 + 文字 + 數字徽章的導覽項目。"""

    def __init__(self, master, sidebar, key, icon, label):
        super().__init__(master, fg_color="transparent", corner_radius=8, height=42, cursor="hand2")
        self.sidebar = sidebar
        self.key = key
        self.active = False
        self.hovered = False
        self.pack_propagate(False)

        self.icon_label = ctk.CTkLabel(self, text=icon, font=t.icon_font(16), width=28)
        self.icon_label.pack(side="left", padx=(12, 6))
        self.text_label = ctk.CTkLabel(self, text=label, font=t.FONT_NAV, anchor="w")
        self.text_label.pack(side="left", fill="x", expand=True)
        self.badge = ctk.CTkLabel(self, text="", font=(t.FONT_FAMILY, 11, "bold"), width=24, height=20,
                                  corner_radius=10)

        for widget in (self, self.icon_label, self.text_label, self.badge):
            widget.bind("<Button-1>", lambda _e: sidebar.select(key))
            widget.bind("<Enter>", lambda _e: self._set_hover(True))
            widget.bind("<Leave>", lambda _e: self._set_hover(False))

    def _set_hover(self, value):
        self.hovered = value
        self.refresh()

    def set_badge(self, text):
        if text:
            self.badge.configure(text=text)
            self.badge.pack(side="right", padx=10)
        else:
            self.badge.pack_forget()

    def refresh(self):
        fg, text, _ = self.sidebar.theme.colors
        if self.active:
            self.configure(fg_color=fg)
            color = text
        else:
            self.configure(fg_color=t.NAV_HOVER if self.hovered else "transparent")
            color = t.NAV_TEXT
        self.icon_label.configure(text_color=color)
        self.text_label.configure(text_color=color)
        # 徽章：選取時反白，未選取時用主題色
        self.badge.configure(fg_color=text if self.active else fg, text_color=fg if self.active else text)


class Sidebar(ctk.CTkFrame):
    WIDTH = 200

    def __init__(self, master, theme, items, on_select, footer_items=()):
        super().__init__(master, width=self.WIDTH, corner_radius=0, fg_color=t.SIDEBAR_BG)
        self.theme = theme
        self.on_select = on_select
        self.items = {}
        self.grid_propagate(False)
        self.pack_propagate(False)

        ctk.CTkLabel(self, text="Downloader", font=(t.FONT_FAMILY, 20, "bold"), anchor="w").pack(
            fill="x", padx=20, pady=(22, 18))

        for key, icon, label in items:
            if key == "-":          # 分組標題
                ctk.CTkLabel(self, text=label, font=t.FONT_SMALL, text_color=t.MUTED_TEXT, anchor="w").pack(
                    fill="x", padx=22, pady=(12, 2))
                continue
            item = NavItem(self, self, key, icon, label)
            item.pack(fill="x", padx=10, pady=2)
            self.items[key] = item

        spacer = ctk.CTkFrame(self, fg_color="transparent")
        spacer.pack(fill="both", expand=True)
        for icon, label, command in footer_items:
            link = ctk.CTkLabel(self, text=f"{label}", font=t.FONT_SMALL, text_color=t.MUTED_TEXT,
                                anchor="w", cursor="hand2")
            link.pack(fill="x", padx=22, pady=(0, 14))
            link.bind("<Button-1>", lambda _e, c=command: c())

        # 目前頁面左側的小指示條：切換頁面時滑到新的項目
        self.indicator = ctk.CTkFrame(self, width=INDICATOR_SIZE[0], height=INDICATOR_SIZE[1], corner_radius=2,
                                      fg_color=theme.colors[0])
        self._indicator_y = None
        theme.on_apply(self.refresh)

    def select(self, key):
        self.on_select(key)

    def set_active(self, key, animate=False):
        for item_key, item in self.items.items():
            item.active = item_key == key
            item.refresh()
        item = self.items.get(key)
        if item is not None:
            self.after_idle(lambda: self._move_indicator(item, animate))

    def _move_indicator(self, item, animate):
        try:
            scale = self._get_widget_scaling()
        except Exception:
            scale = 1.0
        target = (item.winfo_y() + item.winfo_height() / 2) / scale - INDICATOR_SIZE[1] / 2
        start = self._indicator_y
        if not animate or start is None:
            self._indicator_y = target
            self.indicator.place(x=2, y=round(target))
            return

        def frame(p):
            self._indicator_y = start + (target - start) * p
            self.indicator.place(x=2, y=round(self._indicator_y))
        motion.Tween(self, 0.28, frame, easing=motion.ease_out_back, key="sidebar-indicator")

    def set_badge(self, key, text):
        if key in self.items:
            self.items[key].set_badge(text)

    def refresh(self):
        for item in self.items.values():
            item.refresh()
        if hasattr(self, "indicator"):
            self.indicator.configure(fg_color=self.theme.colors[0])
