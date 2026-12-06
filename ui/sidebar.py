'''左側導覽列：整個畫在一個 Canvas 上的液態玻璃面板（透出背後流動的漸層），
選取的項目底下有一塊玻璃滑塊，切換頁面時滑過去。'''

import tkinter as tk
import tkinter.font as tkfont

from PIL import ImageTk

from ui import glass, motion
from ui import theme as t
from ui.glass import glass_pill, mode_name, _color

ITEM_H = 44
HEADER_H = 30
GAP_H = 14
PAD_X = 10
TOP = 72


class Sidebar(tk.Canvas):
    """底色是主視窗的透明色：玻璃由背景視窗畫（見 ui/glass.py 的 Backdrop）。"""

    WIDTH = 216
    transparent = True

    def __init__(self, master, theme, items, on_select, backdrop):
        super().__init__(master, highlightthickness=0, bd=0, width=self._px(master, self.WIDTH))
        self.app = master
        self.theme = theme
        self.on_select = on_select
        self.backdrop = backdrop
        self.entries = [(None if key == "-" else key, icon, label) for key, icon, label in items]
        self.active = None
        self.hover = None
        self.badges = {}
        self._slider_y = None
        self._surfaces = []
        self._images = {}
        self._chip = glass.chip_for(self)
        self._hover_chip = glass.chip_for(self, weak=True, host=self._chip)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Configure>", lambda _e: (backdrop.invalidate(), self.redraw()), add="+")
        backdrop.register(self)
        theme.on_apply(self.refresh)

    @staticmethod
    def _px(widget, value):
        try:
            return round(value * widget._get_widget_scaling())
        except Exception:
            return value

    def _scale(self):
        try:
            return self.app._get_widget_scaling()
        except Exception:
            return 1.0

    # --- 版面 ---

    def _rows(self):
        """[(key, icon, label, y0, height)]，實際像素。"""
        s = self._scale()
        y = TOP * s
        rows = []
        for key, icon, label in self.entries:
            if key is None:
                h = (HEADER_H if label else GAP_H) * s
            else:
                h = ITEM_H * s
            rows.append((key, icon, label, y, h))
            y += h + (4 * s if key is not None else 0)
        return rows

    def _item_y(self, key):
        for row_key, _, _, y, _ in self._rows():
            if row_key == key:
                return y
        return None

    # --- 繪製 ---

    def _font(self, size, bold=False, icon=False):
        family = t.icon_font(size)[0] if icon else t.FONT_FAMILY
        return tkfont.Font(family=family, size=-round(size * self._scale()), weight="bold" if bold else "normal")

    def refresh(self):
        self.backdrop.invalidate()     # 深淺色的玻璃透光比例不同，要重建
        self.redraw()

    def redraw(self):
        if not self.winfo_exists():
            return
        mode = mode_name()
        s = self._scale()
        width = self.winfo_width()
        self.configure(bg=_color(t.GLASS_KEY, mode))
        self.delete("fg")
        text = _color(t.NAV_TEXT, mode)
        muted = _color(t.MUTED_TEXT, mode)
        accent, accent_text, _ = self.theme.colors
        if not hasattr(self, "_fonts"):
            self._fonts = (self._font(21, bold=True), self._font(16), self._font(16, bold=True),
                           self._font(18, icon=True), self._font(13), self._font(12, bold=True))
        title_font, font, font_bold, icon_font, small, badge_font = self._fonts
        self.create_text(22 * s, 40 * s, text="Downloader", anchor="w", fill=text, font=title_font, tags="fg")
        item_w = max(10, round(width - 2 * PAD_X * s))
        item_h = round(ITEM_H * s)
        use_chip = self._chip is not None and self._chip.active
        radius = glass.button_radius(s, item_h)
        hover_y = self._item_y(self.hover) if (self.hover is not None and self.hover != self.active) else None
        if self.active is not None and self._slider_y is None:
            self._slider_y = self._item_y(self.active)
        if use_chip:
            # 滑塊與 hover 由背景視窗畫（透出背景的玻璃），這裡只畫文字和圖示；
            # 背景視窗上的圖固定蓋住整排項目，滑塊移動時只換圖
            rows = [(y, h) for key, _i, _l, y, h in self._rows() if key is not None]
            if rows:
                top = min(y for y, _ in rows)
                bottom = max(y + h for y, h in rows)
                self._chip.set_area((PAD_X * s, top, item_w, bottom - top))
            if hover_y is not None:
                self._hover_chip.set((PAD_X * s, hover_y, item_w, item_h), radius)
            else:
                self._hover_chip.hide()
            self._place_slider()
        elif self.hover is not None and self.hover != self.active:
            y = hover_y
            if y is not None:
                hover = glass._pill(item_w, item_h, glass.hex_rgb(text) + ((20,) if mode == "Dark" else (16,)),
                                    radius=glass.button_radius(s, item_h))
                self._images["hover"] = ImageTk.PhotoImage(hover)
                self.create_image(PAD_X * s, y, image=self._images["hover"], anchor="nw", tags="fg")
        if not use_chip and self.active is not None:
            if self._slider_y is not None:
                self._images["slider"] = ImageTk.PhotoImage(glass_pill(item_w, item_h, mode, radius=glass.button_radius(s, item_h)))
                self.create_image(PAD_X * s, self._slider_y, image=self._images["slider"], anchor="nw", tags="fg")
        for key, icon, label, y, h in self._rows():
            if key is None:
                if label:
                    self.create_text(22 * s, y + h - 9 * s, text=label, anchor="w", fill=muted, font=small, tags="fg")
                continue
            active = key == self.active
            cy = y + h / 2
            self.create_text((PAD_X + 24) * s, cy, text=icon, fill=accent if active else muted, font=icon_font,
                             tags="fg")
            self.create_text((PAD_X + 50) * s, cy, text=label, anchor="w", fill=text,
                             font=font_bold if active else font, tags="fg")
            badge = self.badges.get(key)
            if badge:
                bw, bh = max(round(24 * s), badge_font.measure(badge) + round(12 * s)), round(20 * s)
                self._images[f"badge-{key}"] = ImageTk.PhotoImage(glass._pill(bw, bh, glass.hex_rgb(accent) + (255,)))
                bx = width - (PAD_X + 12) * s - bw
                self.create_image(bx, cy - bh / 2, image=self._images[f"badge-{key}"], anchor="nw", tags="fg")
                self.create_text(bx + bw / 2, cy, text=badge, fill=accent_text, font=badge_font, tags="fg")

    def _place_slider(self):
        if self._chip is None:
            return
        if self._slider_y is None or self.active is None:
            self._chip.hide()
            return
        s = self._scale()
        item_w = max(10, round(self.winfo_width() - 2 * PAD_X * s))
        item_h = round(ITEM_H * s)
        self._chip.set((PAD_X * s, self._slider_y, item_w, item_h), glass.button_radius(s, item_h))

    # --- 互動 ---

    def _hit(self, y):
        for key, _, _, y0, h in self._rows():
            if key is not None and y0 <= y < y0 + h:
                return key
        return None

    def _set_hover(self, key):
        if key != self.hover:
            self.hover = key
            self.configure(cursor="hand2" if key else "")
            self.redraw()

    def _on_leave(self, _event):
        # 透明的地方滑鼠事件由背景視窗轉送過來：真的離開側邊欄範圍才取消 hover
        x, y = self.winfo_pointerxy()
        rx, ry = self.winfo_rootx(), self.winfo_rooty()
        if not (rx <= x < rx + self.winfo_width() and ry <= y < ry + self.winfo_height()):
            self._set_hover(None)

    def _on_motion(self, event):
        self._set_hover(self._hit(event.y))

    def _on_click(self, event):
        key = self._hit(event.y)
        if key:
            self.on_select(key)

    def select(self, key):
        self.on_select(key)

    def set_active(self, key, animate=False):
        previous = self.active
        self.active = key
        target = self._item_y(key)
        start = self._slider_y
        if not animate or start is None or target is None or previous is None:
            self._slider_y = target
            self.redraw()
            return

        self.redraw()          # 圖示與粗體先換到新頁；動畫中只移動滑塊

        def frame(p):
            self._slider_y = start + (target - start) * p
            if self._chip is not None and self._chip.active:
                self._place_slider()
            else:
                self.redraw()
        motion.Tween(self, 0.36, frame, easing=motion.ease_out_back, key="sidebar-slider")

    def set_badge(self, key, text):
        if self.badges.get(key) != (text or None):
            self.badges[key] = text or None
            self.redraw()
