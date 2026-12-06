'''靈動島的平滑邊緣。

靈動島視窗用透明色（-transparentcolor）挖出形狀：每個像素只能「全透明或不透明」，邊緣一定有鋸齒。
做法：用超取樣算出形狀每個像素被蓋住多少（0～255），
- 完全蓋住的像素：畫成圖片放在靈動島的畫布上（Tk 照原樣顯示，清楚知道哪些像素是不透明的）
- 只蓋住一部分的邊緣像素：畫在靈動島正下方的 Windows 分層視窗（UpdateLayeredWindow，每個像素有自己的透明度）
兩邊剛好互補：不會重疊（半透明主題不會出現深色的線），也不會有縫。

分層視窗不接收滑鼠（WS_EX_TRANSPARENT），也不會出現在工作列。
'''

import ctypes
import tkinter as tk
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw

SUPERSAMPLE = 4               # 靜止時的超取樣倍數（越大越平滑）
SUPERSAMPLE_FAST = 2          # 動畫中（形狀每一幀都在變）用較小的倍數，比較快

_GWL_EXSTYLE = -20
_WS_EX_LAYERED = 0x00080000
_WS_EX_TRANSPARENT = 0x00000020
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_APPWINDOW = 0x00040000
_ULW_ALPHA = 0x2
_AC_SRC_ALPHA = 0x1
_SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOACTIVATE = 0x1, 0x2, 0x10

_user32 = ctypes.windll.user32
_gdi32 = ctypes.windll.gdi32


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_user32.GetParent.restype = wintypes.HWND
_user32.GetParent.argtypes = [wintypes.HWND]
_user32.GetDC.restype = wintypes.HDC
_user32.GetDC.argtypes = [wintypes.HWND]
_user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
_user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                        ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                        wintypes.COLORREF, ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD]
_user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, wintypes.UINT]
_gdi32.CreateCompatibleDC.restype = wintypes.HDC
_gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP
_gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                    wintypes.HANDLE, wintypes.DWORD]
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteDC.argtypes = [wintypes.HDC]

_SOLID = [255 if v == 255 else 0 for v in range(256)]


def _hex_rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


class EdgeLayer:
    """跟著靈動島的平滑邊緣視窗。island 是 Island（CTkToplevel）。"""

    def __init__(self, island):
        self.island = island
        self.window = tk.Toplevel(island)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self._hwnd = None
        self._shown = False
        self._key = None            # 上次算的形狀（一樣就不重算）
        self._edge = None           # 邊緣的圖片（BGRA、已預乘）
        self._pushed = None         # 上次貼到螢幕的位置
        self.colors = ("#000000", None, 1.0)

    # --- 視窗 ---

    def _ensure_hwnd(self):
        if self._hwnd:
            return self._hwnd
        self.window.update_idletasks()
        hwnd = _user32.GetParent(self.window.winfo_id()) or self.window.winfo_id()
        style = _user32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
        style = (style | _WS_EX_LAYERED | _WS_EX_TRANSPARENT | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE) \
            & ~_WS_EX_APPWINDOW
        _user32.SetWindowLongPtrW(hwnd, _GWL_EXSTYLE, style)
        self._hwnd = hwnd
        return hwnd

    def _island_hwnd(self):
        island = self.island
        return _user32.GetParent(island.winfo_id()) or island.winfo_id()

    def set_colors(self, bg, rim, alpha):
        self.colors = (bg, rim, alpha)
        self._key = None

    def hide(self):
        if self._shown:
            self.window.withdraw()
            self._shown = False
        self._pushed = None

    def destroy(self):
        try:
            self.window.destroy()
        except tk.TclError:
            pass

    # --- 繪製 ---

    def prepare(self, width, height, polygons, key_color, fast=False):
        """算出新的形狀。回傳要放在靈動島畫布上的圖片（RGB，透明的地方是 key_color）；跟上次一樣時回傳 None。"""
        width, height = max(1, int(width)), max(1, int(height))
        key = (width, height, tuple(tuple(round(v, 2) for v in p) for p in polygons), self.colors, key_color, fast)
        if key == self._key:
            return None
        self._key = key
        solid, edge = self._render(width, height, polygons, key_color, SUPERSAMPLE_FAST if fast else SUPERSAMPLE)
        self._edge = edge
        self._pushed = None
        return solid

    def show_at(self, x, y):
        """把邊緣放到靈動島的位置（x, y：實際像素）並貼在它正下方。"""
        if self._edge is None:
            return
        hwnd = self._ensure_hwnd()
        if not self._shown:
            self.window.deiconify()
            self._shown = True
        if self._pushed != (x, y):
            try:
                self._push(hwnd, self._edge, x, y)
            except Exception:
                return
            self._pushed = (x, y)
        self.restack()

    def restack(self):
        """緊貼在靈動島正下方（也是最上層）：其他最上層視窗不會插在兩者中間。"""
        if self._shown and self._hwnd:
            _user32.SetWindowPos(self._hwnd, self._island_hwnd(), 0, 0, 0, 0,
                                 _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)

    def _render(self, width, height, polygons, key_color, ss):
        bg, rim, alpha = self.colors
        size, big_size = (width, height), (width * ss, height * ss)
        shapes = [[v * ss for v in points] for points in polygons if len(points) >= 6]
        big = Image.new("L", big_size, 0)
        draw = ImageDraw.Draw(big)
        for points in shapes:
            draw.polygon(points, fill=255)
        coverage = big.resize(size, Image.BOX)                      # 每個像素被形狀蓋住多少
        color = Image.new("RGB", size, _hex_rgb(bg))
        if rim:                                                     # 玻璃主題的外框
            line = Image.new("L", big_size, 0)
            line_draw = ImageDraw.Draw(line)
            for points in shapes:
                line_draw.line(points + points[:2], fill=255, width=max(1, ss), joint="curve")
            line = ImageChops.multiply(line.resize(size, Image.BOX), coverage)
            color = Image.composite(Image.new("RGB", size, _hex_rgb(rim)), color, line)
        solid_mask = coverage.point(_SOLID)
        # 靈動島畫布：完全蓋住的像素畫顏色，其他是透明色
        solid = Image.composite(color, Image.new("RGB", size, _hex_rgb(key_color)), solid_mask)
        # 分層視窗：只有邊緣（部分蓋住）的像素；半透明主題再乘上靈動島的透明度
        edge_alpha = ImageChops.subtract(coverage, solid_mask)
        if alpha < 0.999:
            edge_alpha = edge_alpha.point([round(v * alpha) for v in range(256)])
        r, g, b = (ImageChops.multiply(channel, edge_alpha) for channel in color.split())   # 預乘透明度
        return solid, Image.merge("RGBA", (b, g, r, edge_alpha))                       # BGRA 順序

    @staticmethod
    def _push(hwnd, image, x, y):
        width, height = image.size
        screen = _user32.GetDC(None)
        memory = _gdi32.CreateCompatibleDC(screen)
        header = _BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        header.biWidth, header.biHeight = width, -height        # 負數＝由上往下
        header.biPlanes, header.biBitCount = 1, 32
        bits = ctypes.c_void_p()
        bitmap = _gdi32.CreateDIBSection(memory, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        old = _gdi32.SelectObject(memory, bitmap)
        try:
            data = image.tobytes()               # 已經是 BGRA 順序
            ctypes.memmove(bits, data, len(data))
            blend = _BLENDFUNCTION(0, 0, 255, _AC_SRC_ALPHA)
            _user32.UpdateLayeredWindow(hwnd, screen, ctypes.byref(wintypes.POINT(round(x), round(y))),
                                        ctypes.byref(wintypes.SIZE(width, height)), memory,
                                        ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), _ULW_ALPHA)
        finally:
            _gdi32.SelectObject(memory, old)
            _gdi32.DeleteObject(bitmap)
            _gdi32.DeleteDC(memory)
            _user32.ReleaseDC(None, screen)
