'''玻璃介面：主視窗背後的三個光源 + 毛玻璃面板 + 玻璃滑塊。

Tk 的元件不能半透明，所以：
- 背景漸層在低解析度的「場」上計算（每格 DS 個實際像素），需要的位置再用雙線性取樣，
  一次只更新露出來的地方：面板之間的縫隙（ring）、玻璃面板的邊緣（折射的光邊）。
- 放滿元件的面板（內容區、播放列）是霧面玻璃：內部是單一顏色（元件才能和底色接合），
  邊緣是即時的折射光邊與高光。
- 側邊欄整個畫在一個 Canvas 上，所以能做成真正透出背後漸層的液態玻璃。
- 視窗沒有焦點、縮小或關閉時停止流動，只在需要時重畫一次。
'''

import ctypes
import math
import sys
import tkinter as tk
import tkinter.font as tkfont
import weakref

import customtkinter as ctk
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageTk

from ui import motion
from ui import theme as t

try:
    from tkinterdnd2 import TkinterDnD as _TkinterDnD
    _DND_BASES = (_TkinterDnD.DnDWrapper,)
except Exception:
    _DND_BASES = ()

if sys.platform == "win32":
    from ctypes import wintypes
    _user32 = ctypes.windll.user32
    _user32.GetParent.argtypes = [wintypes.HWND]
    _user32.GetParent.restype = wintypes.HWND
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_uint]
else:
    _user32 = None
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW, _WS_EX_NOACTIVATE, _WS_EX_APPWINDOW = 0x80, 0x08000000, 0x40000
_GWLP_HWNDPARENT = -8
_WS_EX_TOPMOST = 0x8
_HWND_NOTOPMOST = -2
_SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOACTIVATE = 0x1, 0x2, 0x10


def log(message):
    try:
        from modules.log import logger  # type: ignore
        logger.write_log(message)
    except Exception:
        print(message)

DS = 16                  # 背景場每格的實際像素
FPS = 6
ZOOM = 2                 # 背景視窗的整體背景用 1/ZOOM 解析度合成，再放大
SPEED = 0.10             # 流動速度（弧度 / 秒）
MARGIN = 12              # 面板之間、面板與視窗邊緣的縫隙（邏輯像素）
RADIUS = 22              # 玻璃面板圓角
RIM = 10                 # 折射光邊的深度

DEFAULT_COLORS = ("#7FA6BF", "#A9D3C8", "#C3CFE6")
PRESETS = {
    "霧藍": DEFAULT_COLORS,
    "極光": ("#7C5CFF", "#466EFF", "#28B4BE"),
    "夕陽": ("#FF6B6B", "#FF9F43", "#C44DFF"),
    "海洋": ("#00B4D8", "#0057B8", "#48E5C2"),
    "森林": ("#2ECC71", "#138D75", "#C5E063"),
    "櫻花": ("#FF7AA2", "#FFB86B", "#A78BFA"),
    "單色": ("#8AB4F8", "#5B7FD6", "#B9CCF5"),
}

STYLE = {   # 各模式的參數；sat：顏色飽和度（低飽和度的霧面感），sigma：光暈大小
    "Dark": {"base": (15, 19, 23), "strength": 0.55, "pastel": 0.0, "sat": 0.55, "sigma": 0.34, "spec": 0.35,
             "rim_light": 0.08, "rim_alpha": 0.60, "interior": 0.32},
    "Light": {"base": (220, 228, 233), "strength": 0.90, "pastel": 0.20, "sat": 0.75, "sigma": 0.34, "spec": 0.90,
              "rim_light": 0.55, "rim_alpha": 0.75, "interior": 0.42},
}


def hex_rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def rgb_hex(rgb):
    return "#%02x%02x%02x" % tuple(int(max(0, min(255, c))) for c in rgb)


def parse_colors(text):
    parts = [p.strip() for p in (text or "").split(",")]
    try:
        colors = [rgb_hex(hex_rgb(p)) for p in parts if p]
    except ValueError:
        colors = []
    return tuple(colors[:3]) if len(colors) >= 3 else DEFAULT_COLORS


def mode_name():
    return "Light" if ctk.get_appearance_mode() == "Light" else "Dark"


def tint_rgb(mode):
    return np.array(hex_rgb(t.GLASS_TINT[0 if mode == "Light" else 1]), dtype=np.float32)


# ---------------------------------------------------------------------------
# 背景場
# ---------------------------------------------------------------------------

def make_field(cells_w, cells_h, colors, mode, phase):
    """低解析度的流動漸層：三團高斯光沿著不同的軌跡慢慢移動。回傳 (h+2, w+2, 3) float32（外圍多一格）。"""
    style = STYLE[mode]
    ys, xs = np.mgrid[0:cells_h, 0:cells_w].astype(np.float32)
    scale = float(max(cells_w, cells_h))
    out = np.empty((cells_h, cells_w, 3), dtype=np.float32)
    out[:] = style["base"]
    paths = ((0.9, 0.0, 0.7, 1.3), (0.7, 2.1, 1.1, 0.4), (1.2, 4.2, 0.8, 2.6))
    for (speed, offset, speed_y, offset_y), color in zip(paths, colors):
        rgb = np.array(hex_rgb(color), dtype=np.float32)
        gray = rgb.mean()
        rgb = gray + (rgb - gray) * style["sat"]
        if style["pastel"]:
            rgb = rgb * (1 - style["pastel"]) + 255 * style["pastel"]
        cx = cells_w * (0.5 + 0.36 * math.sin(phase * speed + offset))
        cy = cells_h * (0.5 + 0.36 * math.cos(phase * speed_y + offset_y))
        sigma = style["sigma"] * scale
        g = np.exp(-((xs - cx) ** 2 + (ys - cy) ** 2) / (2 * sigma * sigma)) * style["strength"]
        g = g[..., None]
        out = out * (1 - g) + rgb * g
    return np.pad(out, ((1, 1), (1, 1), (0, 0)), mode="edge")


def field_small(field):
    return Image.fromarray(np.clip(field, 0, 255).astype(np.uint8), "RGB")


def field_region(small, box):
    """把低解析度的場放大成視窗上 box 範圍的圖（PIL 雙線性，C 實作，很快）。

    視窗像素中心 x+0.5 對應到場（含外圍一格）的 (x+0.5)/DS + 1（以像素邊為座標）。
    """
    x0, y0, x1, y1 = box
    size = (max(1, x1 - x0), max(1, y1 - y0))
    # 視窗剛縮放時，排版和場的大小可能暫時對不上：取樣範圍限制在場裡面，不讓它出錯
    fw, fh = small.size
    bx0, by0 = min(max(0.0, 1 + x0 / DS), fw - 0.01), min(max(0.0, 1 + y0 / DS), fh - 0.01)
    bx1, by1 = min(max(bx0 + 0.01, 1 + x1 / DS), fw), min(max(by0 + 0.01, 1 + y1 / DS), fh)
    return small.resize(size, Image.BILINEAR, box=(bx0, by0, bx1, by1))


class Surface:
    """視窗上的一塊矩形（實際像素）。glass 為 None 時是純背景，否則是玻璃面板的一部分。

    glass = (面板 x, y, 寬, 高, 圓角, 光邊深度, 內部透光比例)，都是視窗座標的實際像素。
    只有邊緣（光邊、高光、反鋸齒）的像素需要逐點計算；內部用 PIL 一次混色。
    """

    def __init__(self, rect, glass=None):
        self.rect = rect
        self.glass = glass
        self.photo = None

    def build(self, win_w, win_h):
        x, y, w, h = self.rect
        self.size = (w, h)
        self.box = self.ext = (x, y, x + w, y + h)
        self.inner_box = (0, 0, w, h)
        if self.glass is None:
            return
        gx, gy, gw, gh, radius, rim, self.interior = self.glass
        # 折射會取到外側一點的背景：放大的範圍往外多留一些
        pad = int(rim * 2.2) + 2
        ex0, ey0 = max(0, x - pad), max(0, y - pad)
        ex1, ey1 = min(win_w, x + w + pad), min(win_h, y + h + pad)
        self.ext = (ex0, ey0, ex1, ey1)
        self.inner_box = (x - ex0, y - ey0, x - ex0 + w, y - ey0 + h)
        py, px = np.mgrid[0:h, 0:w].astype(np.float32)
        wx = (px + x + 0.5).ravel()
        wy = (py + y + 0.5).ravel()
        # 圓角矩形的有號距離場（內部為負）與向外的法向量
        cx, cy = gx + gw / 2, gy + gh / 2
        dx, dy = wx - cx, wy - cy
        qx = np.abs(dx) - (gw / 2 - radius)
        qy = np.abs(dy) - (gh / 2 - radius)
        mx, my = np.maximum(qx, 0), np.maximum(qy, 0)
        outside = np.sqrt(mx * mx + my * my)
        sdf = outside + np.minimum(np.maximum(qx, qy), 0) - radius
        corner = (qx > 0) & (qy > 0)
        length = np.where(outside > 1e-6, outside, 1)
        nx = np.where(corner, mx / length, np.where(qx > qy, 1.0, 0.0)) * np.sign(dx)
        ny = np.where(corner, my / length, np.where(qx > qy, 0.0, 1.0)) * np.sign(dy)
        depth = np.maximum(-sdf, 0)
        r = np.clip(1 - depth / rim, 0, 1)
        cov = np.clip(0.5 - sdf, 0, 1)
        rim_a = r ** 1.6
        # 高光：沿著邊緣的一條細線，左上方（迎光面）比較亮
        light = np.clip(-(nx * 0.55 + ny * 0.85), 0, 1)
        spec = np.exp(-((depth - 1.3) ** 2) / 1.1) * (0.25 + 0.75 * light)
        # 只保留邊緣的像素
        idx = np.nonzero((cov < 0.999) | (rim_a > 0.002) | (spec > 0.004))[0]
        self.idx = idx
        self.cov = cov[idx].astype(np.float32)[:, None]
        self.rim = rim_a[idx].astype(np.float32)[:, None]
        self.spec = spec[idx].astype(np.float32)[:, None]
        # 折射：光邊附近看到的是被「彎進來」的外側背景（在放大後的背景圖上取最近點）
        bend = (r[idx] ** 2) * rim * 2.2
        rx = np.clip(np.round(wx[idx] + nx[idx] * bend - 0.5), ex0, ex1 - 1).astype(np.int64) - ex0
        ry = np.clip(np.round(wy[idx] + ny[idx] * bend - 0.5), ey0, ey1 - 1).astype(np.int64) - ey0
        self.refr = ry * (ex1 - ex0) + rx
        self.bgi = (idx // w + y - ey0) * (ex1 - ex0) + (idx % w + x - ex0)
        self._weights = {}

    def _weights_for(self, mode):
        """每個模式的混色權重只算一次：顏色 = A + 背景 * Cw + 折射 * Bw。"""
        weights = self._weights.get(mode)
        if weights is None:
            style = STYLE[mode]
            tint = tint_rgb(mode)
            cov, i = self.cov, self.interior
            a = self.rim * style["rim_alpha"]
            const = (cov * (1 - a) * (1 - i)) * tint + cov * (a * 255 * style["rim_light"] +
                                                         255 * style["spec"] * self.spec)
            cw = cov * (1 - a) * i + (1 - cov)
            bw = cov * a * (1 - style["rim_light"])
            weights = self._weights[mode] = (const.astype(np.float32), cw.astype(np.float32),
                                             bw.astype(np.float32))
        return weights

    def render(self, small, mode):
        """small：低解析度的光源場（field_small）。"""
        region = field_region(small, self.ext)
        if self.glass is None:
            return region
        tint = tuple(int(c) for c in tint_rgb(mode))
        base = Image.new("RGB", self.size, tint)
        if self.interior:
            base = Image.blend(base, region.crop(self.inner_box), self.interior)
        if not len(self.idx):
            return base
        const, cw, bw = self._weights_for(mode)
        src = np.asarray(region).reshape(-1, 3)
        col = src[self.bgi] * cw
        col += src[self.refr] * bw
        col += const
        arr = np.array(base)
        arr.reshape(-1, 3)[self.idx] = np.clip(col, 0, 255).astype(np.uint8)
        return Image.fromarray(arr, "RGB")


# ---------------------------------------------------------------------------
# 管理者
# ---------------------------------------------------------------------------

class _Window(tk.Toplevel, *_DND_BASES):
    """主視窗正後方的無邊框視窗：畫光源與毛玻璃，主視窗的透明色區域會透出它。"""


class Backdrop:
    """主視窗背後的光源與毛玻璃。

    主視窗把 GLASS_KEY 設成透明色（Windows 的 -transparentcolor），玻璃面板、卡片與縫隙都填這個顏色；
    正後方另有一個無邊框視窗（_Window）跟著主視窗移動、縮放，畫出：
      - 縫隙：三個在暗底上慢慢移動的光源
      - 玻璃面板：光源透過毛玻璃（混入底色）+ 折射光邊與高光
    透明色的地方滑鼠會穿過去，所以背景視窗收到的滑鼠事件會轉給主視窗裡對應位置的元件。
    側邊欄是整塊 Canvas（不透明），用同一個光源場自己畫玻璃。
    不支援時（非 Windows 或設定失敗）透明色只是一般的深色，介面照常可用。
    """

    def __init__(self, app):
        self.app = app
        self.owners = []
        self.phase = 0.0
        self.window = None
        self.enabled = False
        self._label = None
        self._photo = None
        self._dirty = True
        self._job = None
        self._field_shape = None
        self._mode = None
        self._size = None
        self._hover_target = None
        self._drop = None
        self._strips = []         # 面板邊緣的光邊（全解析度）
        self._strip_labels = []
        self.chips = []           # 透出背景的玻璃滑塊（GlassChip）
        self.last_small = None    # 最近一次的光源場，給滑塊用
        self.last_mode = None
        app.bind("<Configure>", self._on_configure, add="+")

    # --- 設定 ---

    @property
    def colors(self):
        return parse_colors(self.app.settings.get("backdrop_colors"))

    def set_colors(self, colors):
        self.app.settings.set("backdrop_colors", ",".join(colors))
        from ui import glow
        glow.set_palette(colors)
        refresh_buttons()
        self.render()

    @property
    def flowing(self):
        return self.app.settings.get_bool("backdrop_flow") and self.app.animations

    # --- 註冊 ---

    def register(self, owner):
        self.owners.append(owner)
        self.invalidate()

    def scale(self):
        try:
            return self.app._get_widget_scaling()
        except Exception:
            return 1.0

    def invalidate(self):
        self._dirty = True

    def enable_drop(self, dnd_type, handler):
        """主視窗的拖放也要在背景視窗上註冊（拖到透明的地方時是背景視窗收到）。"""
        self._drop = (dnd_type, handler)
        self._register_drop()

    def _register_drop(self):
        if self._drop is None or self.window is None or not _DND_BASES:
            return
        try:
            self.window.drop_target_register(self._drop[0])
            self.window.dnd_bind("<<Drop>>", self._drop[1])
        except Exception as error:
            log(f"背景視窗拖放註冊失敗: {error}")

    # --- 背景視窗 ---

    def start(self):
        from ui import glow
        glow.set_palette(self.colors)
        if self.window is None and sys.platform == "win32":
            self._create_window()
        if self._job is None:
            self._loop()

    def _create_window(self):
        app = self.app
        try:
            window = _Window(app)
            window.withdraw()
            window.overrideredirect(True)
            window.configure(bg=_color(t.GLASS_TINT, mode_name()))
            label = tk.Label(window, bd=0, highlightthickness=0, padx=0, pady=0)
            label.pack(fill="both", expand=True)
            window.update_idletasks()
            # 工作列不能出現第二個視窗：背景視窗交給一個永遠隱藏的視窗「擁有」（被擁有的視窗沒有工作列按鈕，
            # 也不會被限制在擁有者上方），再加上工具視窗樣式
            owner = tk.Toplevel(app)
            owner.withdraw()
            owner.update_idletasks()
            self._owner = owner
            self._owner_hwnd = _user32.GetParent(owner.winfo_id())
            hwnd = _user32.GetParent(window.winfo_id())
            self.window, self._label, self._hwnd = window, label, hwnd
            self._fix_styles()
            self._main_hwnd = _user32.GetParent(app.winfo_id())
            app.wm_attributes("-transparentcolor", _color(t.GLASS_KEY, mode_name()))
        except Exception as error:
            log(f"毛玻璃背景視窗建立失敗，改用一般背景: {error}")
            self.window = None
            return
        self.enabled = True
        self.bind_forwarding(label)
        label.bind("<Leave>", lambda _e: self._set_hover_target(None, None))
        for sequence in ("<Map>", "<Unmap>", "<FocusIn>"):
            app.bind(sequence, lambda _e: self.app.after_idle(self.follow), add="+")
        self._wrap_alpha()
        self._register_drop()
        self.follow()
        self.render()
        for chip in list(self.chips):          # 改用透明玻璃滑塊：這些元件重畫一次
            try:
                chip.widget.redraw()
            except Exception:
                pass

    def bind_forwarding(self, label):
        """背景視窗上的圖收到的滑鼠事件轉給主視窗裡對應位置的元件。"""
        for sequence in ("<MouseWheel>", "<Button-1>", "<ButtonRelease-1>", "<Double-Button-1>", "<Button-3>",
                         "<B1-Motion>"):
            label.bind(sequence, lambda e, q=sequence: self._forward(e, q))
        label.bind("<Motion>", self._on_motion)

    def _fix_styles(self):
        """Tk 重新顯示視窗時可能重設樣式，每次顯示後都確認一次。"""
        hwnd = self._hwnd
        style = _user32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
        wanted = (style | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE) & ~_WS_EX_APPWINDOW
        if wanted != style:
            _user32.SetWindowLongPtrW(hwnd, _GWL_EXSTYLE, wanted)
        if _user32.GetWindowLongPtrW(hwnd, _GWLP_HWNDPARENT) != self._owner_hwnd:
            _user32.SetWindowLongPtrW(hwnd, _GWLP_HWNDPARENT, self._owner_hwnd)

    def _wrap_alpha(self):
        """主視窗淡入淡出（-alpha）時背景視窗跟著一起。"""
        app, original = self.app, self.app.wm_attributes

        def attributes(*args, **kwargs):
            result = original(*args, **kwargs)
            if len(args) >= 2 and args[0] == "-alpha" and self.window is not None:
                try:
                    self.window.wm_attributes("-alpha", args[1])
                except tk.TclError:
                    pass
            return result
        app.wm_attributes = app.attributes = attributes

    def follow(self):
        """背景視窗對齊主視窗的內容區，放在主視窗正下方；主視窗隱藏時一起隱藏。"""
        window, app = self.window, self.app
        if window is None:
            return
        try:
            visible = app.winfo_viewable() and app.state() in ("normal", "zoomed")
        except tk.TclError:
            return
        if not visible:
            if window.winfo_ismapped():
                window.withdraw()
            return
        x, y, w, h = app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()
        geometry = f"{w}x{h}+{x}+{y}"
        if window.wm_geometry() != geometry or not window.winfo_ismapped():
            if self._stale_size():
                self.invalidate()
            window.geometry(geometry)
            if not window.winfo_ismapped():
                self._fix_styles()
                window.deiconify()
                self._fix_styles()
                self.invalidate()
        # 主視窗暫時置頂（bring_to_front）結束後，背景視窗也要取消置頂，否則會浮在其他程式上面
        main_top = _user32.GetWindowLongPtrW(self._main_hwnd, _GWL_EXSTYLE) & _WS_EX_TOPMOST
        back_top = _user32.GetWindowLongPtrW(self._hwnd, _GWL_EXSTYLE) & _WS_EX_TOPMOST
        if back_top and not main_top:
            _user32.SetWindowPos(self._hwnd, _HWND_NOTOPMOST, 0, 0, 0, 0,
                                 _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)
        _user32.SetWindowPos(self._hwnd, self._main_hwnd, 0, 0, 0, 0,
                             _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)

    def apply_mode(self):
        if self.enabled:
            try:
                self.app.wm_attributes("-transparentcolor", _color(t.GLASS_KEY, mode_name()))
            except tk.TclError:
                pass
        self.invalidate()

    def _on_configure(self, event):
        if event.widget is not self.app:
            return
        if (event.width, event.height) != self._size:      # 只有大小改變才要重建
            self._size = (event.width, event.height)
            self.invalidate()
        self.follow()

    # --- 滑鼠事件轉給主視窗 ---

    def _widget_at(self, x_root, y_root):
        widget = self.app
        while True:
            found = None
            for child in widget.winfo_children():
                if isinstance(child, (tk.Toplevel, tk.Menu)):
                    continue
                try:
                    if not child.winfo_ismapped():
                        continue
                    cx, cy = child.winfo_rootx(), child.winfo_rooty()
                    if cx <= x_root < cx + child.winfo_width() and cy <= y_root < cy + child.winfo_height():
                        found = child
                except tk.TclError:
                    continue
            if found is None:
                return None if widget is self.app else widget
            widget = found

    def _generate(self, target, sequence, event):
        kwargs = {"x": event.x_root - target.winfo_rootx(), "y": event.y_root - target.winfo_rooty(),
                  "rootx": event.x_root, "rooty": event.y_root}
        if sequence == "<MouseWheel>":
            kwargs["delta"] = event.delta
        try:
            target.event_generate(sequence, **kwargs)
        except tk.TclError:
            pass

    def _forward(self, event, sequence):
        target = self._widget_at(event.x_root, event.y_root)
        if target is not None:
            self._generate(target, sequence, event)

    def _set_hover_target(self, target, event):
        if target is self._hover_target:
            return
        previous, self._hover_target = self._hover_target, target
        try:
            if previous is not None and previous.winfo_exists():
                previous.event_generate("<Leave>")
            if target is not None:
                self._generate(target, "<Enter>", event)
                self._label.configure(cursor=target.cget("cursor") if "cursor" in target.keys() else "")
            else:
                self._label.configure(cursor="")
        except tk.TclError:
            pass

    def _on_motion(self, event):
        target = self._widget_at(event.x_root, event.y_root)
        self._set_hover_target(target, event)
        if target is not None:
            self._generate(target, "<Motion>", event)

    # --- 動畫 ---

    def _active(self):
        app = self.app
        try:
            return (app.winfo_viewable() and app.state() in ("normal", "zoomed")
                    and app.focus_get() is not None)
        except Exception:
            return False

    def _loop(self):
        self._job = None
        try:
            if not self.app.winfo_exists():
                return
        except tk.TclError:
            return
        animate = self.flowing and self._active()
        if animate:
            self.phase += SPEED * 3 / FPS
            self.render()
        elif self._dirty or self._mode != mode_name() or self._stale_size():
            self.render()
        self.follow()
        self._job = self.app.after(1000 // FPS if animate else 200, self._loop)

    def _stale_size(self):
        """背景圖的大小和主視窗不一樣（例如從靈動島回來時放大的事件漏掉了）。"""
        try:
            return getattr(self, "_built_size", None) != (self.app.winfo_width(), self.app.winfo_height())
        except tk.TclError:
            return False

    # --- 重畫 ---

    def _window_rect(self, widget):
        x = widget.winfo_rootx() - self.app.winfo_rootx()
        y = widget.winfo_rooty() - self.app.winfo_rooty()
        return x, y, widget.winfo_width(), widget.winfo_height()

    def _rebuild(self):
        """依照各面板的位置重建：半解析度的整體背景 + 每個面板邊緣 8 條全解析度的光邊。"""
        self._dirty = False
        if self.window is None:
            return
        scale = self.scale()
        mode = mode_name()
        win_w, win_h = self.app.winfo_width(), self.app.winfo_height()
        self._built_size = (win_w, win_h)
        z = ZOOM
        sw, sh = -(-win_w // z), -(-win_h // z)
        self._small_size = (sw, sh)
        self._bulk_small = ImageTk.PhotoImage("RGB", (sw, sh))
        self._photo = tk.PhotoImage(master=self.window, width=sw * z, height=sh * z)
        self._label.configure(image=self._photo, anchor="nw")
        self.window.configure(bg=_color(t.GLASS_TINT, mode))
        self._tint_small = Image.new("RGB", (sw, sh), tuple(int(c) for c in tint_rgb(mode)))
        mask = Image.new("L", (sw, sh), 0)
        draw = ImageDraw.Draw(mask)
        strips = []
        for owner in self.owners:
            if not owner.winfo_ismapped():
                continue
            x, y, w, h = self._window_rect(owner)
            if w < 4 or h < 4:
                continue
            radius = min(round(RADIUS * scale), w // 2, h // 2)
            rim = min(round(RIM * scale), radius)
            glass = (x, y, w, h, radius, rim, STYLE[mode]["interior"])
            draw.rounded_rectangle((x / z, y / z, (x + w) / z - 1, (y + h) / z - 1), radius=radius / z, fill=255)
            for lx, ly, lw, lh in ((0, 0, radius, radius), (w - radius, 0, radius, radius),
                                   (0, h - radius, radius, radius), (w - radius, h - radius, radius, radius),
                                   (radius, 0, w - 2 * radius, rim), (radius, h - rim, w - 2 * radius, rim),
                                   (0, radius, rim, h - 2 * radius), (w - rim, radius, rim, h - 2 * radius)):
                # 只留在視窗內的部分（縮放視窗途中面板可能暫時超出視窗，整條在外面就略過）
                sx0, sy0 = max(0, x + lx), max(0, y + ly)
                sx1, sy1 = min(win_w, x + lx + lw), min(win_h, y + ly + lh)
                if sx1 - sx0 >= 1 and sy1 - sy0 >= 1:
                    strips.append(Surface((sx0, sy0, sx1 - sx0, sy1 - sy0), glass))
        self._mask_small = mask
        while len(self._strip_labels) < len(strips):
            self._strip_labels.append(tk.Label(self.window, bd=0, highlightthickness=0, padx=0, pady=0))
            self.bind_forwarding(self._strip_labels[-1])
        for label in self._strip_labels[len(strips):]:
            label.place_forget()
        for surface, label in zip(strips, self._strip_labels):
            surface.build(win_w, win_h)
            surface.photo = ImageTk.PhotoImage("RGB", surface.size)
            x, y, w, h = surface.rect
            label.configure(image=surface.photo)
            label.place(x=x, y=y, width=w, height=h)
            label.lift()
        self._strips = strips
        for chip in self.chips:
            if chip.label is not None:
                chip.label.lift()

    def render(self):
        app = self.app
        win_w, win_h = app.winfo_width(), app.winfo_height()
        if win_w < 50 or win_h < 50:
            return
        field_w, field_h = win_w // DS + 3, win_h // DS + 3       # 含外圍兩格
        mode = mode_name()
        self._mode = mode
        if self._dirty or self._field_shape != (field_w, field_h) or self._stale_size():
            self._field_shape = (field_w, field_h)
            self._rebuild()
        if self.window is None or self._photo is None:
            return
        field = make_field(field_w - 2, field_h - 2, self.colors, mode, self.phase)
        small = field_small(field)
        self.last_small, self.last_mode = small, mode
        z = ZOOM
        sw, sh = self._small_size
        half = small.resize((sw, sh), Image.BILINEAR, box=(1, 1, 1 + sw * z / DS, 1 + sh * z / DS))
        frosted = Image.blend(self._tint_small, half, STYLE[mode]["interior"])
        self._bulk_small.paste(Image.composite(frosted, half, self._mask_small))
        # 低解析度合成後由 Tk 內部放大（最近鄰，比在 PIL 放大再傳整張圖快）：光源很平滑看不出格子；
        # 面板邊緣由全解析度的光邊蓋住
        self._photo.tk.call(self._photo, "copy", str(self._bulk_small), "-zoom", z, z)
        for surface in self._strips:
            surface.photo.paste(surface.render(small, mode))
        for chip in self.chips:
            chip.refresh()


# ---------------------------------------------------------------------------
# 毛玻璃面板（內容區、播放列）
# ---------------------------------------------------------------------------

class GlassPanel(ctk.CTkFrame):
    """填透明色的面板：背景視窗在這個位置畫毛玻璃（光源 + 底色 + 折射光邊）。"""

    transparent = True

    def __init__(self, master, backdrop, **kwargs):
        kwargs.setdefault("fg_color", t.GLASS_KEY)
        kwargs.setdefault("corner_radius", 0)
        kwargs.setdefault("bg_color", t.GLASS_KEY)
        super().__init__(master, **kwargs)
        self.backdrop = backdrop
        self._surfaces = []
        self.bind("<Configure>", lambda _e: backdrop.invalidate(), add="+")
        self.bind("<Map>", lambda _e: backdrop.invalidate(), add="+")
        self.bind("<Unmap>", lambda _e: backdrop.invalidate(), add="+")
        backdrop.register(self)

    def lift_rim(self):
        pass


# ---------------------------------------------------------------------------
# 玻璃滑塊（分段按鈕、側邊欄共用）
# ---------------------------------------------------------------------------

_slider_cache = {}


def button_radius(scale, height):
    """統一的按鈕圓角（實際像素）。"""
    return min(height / 2, t.BUTTON_RADIUS * scale)


def glass_pill(width, height, mode, strong=False, radius=None):
    """玻璃滑塊的圖（RGBA，3 倍取樣後縮小，邊緣平滑）。radius：實際像素，None = 膠囊形。"""
    key = (width, height, mode, strong, radius)
    image = _slider_cache.get(key)
    if image is not None:
        return image
    ss = 3
    w, h = max(2, width) * ss, max(2, height) * ss
    radius = h // 2 if radius is None else min(h // 2, round(radius * ss))
    img = Image.new("RGBA", (w, h + 6 * ss), (0, 0, 0, 0))
    if mode == "Light":
        shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle((2 * ss, 3 * ss, w - 2 * ss, h + 2 * ss), radius, fill=(40, 40, 80, 40))
        img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(3 * ss)))
    body = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(body)
    if mode == "Light":
        draw.rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=(255, 255, 255, 245),
                               outline=(255, 255, 255, 255), width=ss)
    else:
        draw.rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=(255, 255, 255, 30 if not strong else 26),
                               outline=(255, 255, 255, 60), width=ss)
    img = Image.alpha_composite(img, body)
    # 上緣的高光（玻璃的反光）與下緣淡淡的折射亮邊
    shine = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shine).rounded_rectangle((ss * 2, ss, w - ss * 2, h // 2), radius,
                                            fill=(255, 255, 255, 34 if mode == "Dark" else 70))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=255)
    shine.putalpha(Image.composite(shine.getchannel("A"), Image.new("L", img.size, 0), mask))
    img = Image.alpha_composite(img, shine.filter(ImageFilter.GaussianBlur(ss * 1.5)))
    image = img.resize((max(2, width), max(2, height) + 6), Image.LANCZOS)
    if len(_slider_cache) > 200:
        _slider_cache.clear()
    _slider_cache[key] = image
    return image


def _pill(width, height, color, ss=3, radius=None):
    """圓角矩形（RGBA）。radius：實際像素，None = 膠囊形。"""
    img = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
    r = height * ss // 2 if radius is None else min(height * ss // 2, round(radius * ss))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, width * ss - 1, height * ss - 1), r, fill=color)
    return img.resize((width, height), Image.LANCZOS)


def _color(value, mode):
    if isinstance(value, (tuple, list)):
        value = value[0 if mode == "Light" else 1]
    return value


class GlassSegmented(ctk.CTkFrame):
    """分段按鈕：選取時一塊玻璃滑塊滑過去（帶一點液體般的伸縮）。

    介面和 CTkSegmentedButton 相容：values、command、set()、get()、configure(state=, values=, command=)。
    """

    INSET = 3
    PAD = 14

    def __init__(self, master, values=(), command=None, font=None, height=32, width=0, **_ignored):
        super().__init__(master, fg_color="transparent", width=10, height=height, corner_radius=0)
        self._values = list(values)
        self._command = command
        self._font_spec = font or t.FONT_BODY
        self._height = height
        self._min_width = width
        self._value = None
        self._state = "normal"
        self._slider = None           # (x, w) 目前位置（實際像素）
        self._hover = None
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", lambda _e: self._set_hover(None))
        self._images = {}
        self._chip = chip_for(self)
        self._hover_chip = chip_for(self, weak=True, host=self._chip)
        self._use_chip = False
        self.after_idle(self.redraw)

    # --- 相容介面 ---

    def get(self):
        return self._value

    def set(self, value):
        self._value = value
        self._slider = None
        self.redraw()

    def configure(self, require_redraw=False, **kwargs):
        redraw = False
        for key in ("selected_color", "selected_hover_color", "unselected_color", "unselected_hover_color",
                    "text_color", "text_color_disabled", "dynamic_resizing"):
            kwargs.pop(key, None)
        if "values" in kwargs:
            self._values = list(kwargs.pop("values"))
            redraw = True
        if "command" in kwargs:
            self._command = kwargs.pop("command")
        if "state" in kwargs:
            self._state = kwargs.pop("state")
            redraw = True
        if "font" in kwargs:
            self._font_spec = kwargs.pop("font")
            redraw = True
        if "bg_color" in kwargs or "fg_color" in kwargs:
            redraw = True
        if kwargs:
            super().configure(require_redraw=require_redraw, **kwargs)
        if redraw:
            self.after_idle(self.redraw)

    def cget(self, attribute):
        if attribute == "state":
            return self._state
        if attribute == "values":
            return list(self._values)
        return super().cget(attribute)

    def _set_appearance_mode(self, mode_string):
        super()._set_appearance_mode(mode_string)
        self.after_idle(self.redraw)

    # --- 繪製 ---

    def _scale(self):
        try:
            return self._get_widget_scaling()
        except Exception:
            return 1.0

    def _font(self, bold=False):
        family, size = self._font_spec[0], self._font_spec[1]
        weight = "bold" if bold or (len(self._font_spec) > 2 and self._font_spec[2] == "bold") else "normal"
        return tkfont.Font(family=family, size=-round(size * self._scale()), weight=weight)

    def _layout(self):
        scale = self._scale()
        font = self._font(bold=True)
        pad = round(self.PAD * scale)
        inset = round(self.INSET * scale)
        widths = [font.measure(str(v)) + 2 * pad for v in self._values]
        total = sum(widths) + 2 * inset
        minimum = round(self._min_width * scale)
        if minimum > total and widths:
            extra = (minimum - total) / len(widths)
            widths = [round(w + extra) for w in widths]
            total = sum(widths) + 2 * inset
        xs, x = [], inset
        for w in widths:
            xs.append(x)
            x += w
        return xs, widths, total, round(self._height * scale), inset

    def redraw(self):
        if not self.winfo_exists():
            return
        mode = mode_name()
        scale = self._scale()
        xs, widths, total, height, inset = self._layout()
        # 依內容決定大小（邏輯像素）
        super().configure(width=total / scale, height=height / scale)
        bg = self._apply_appearance_mode(self._bg_color)
        canvas = self.canvas
        canvas.configure(bg=bg, width=total, height=height)
        canvas.delete("all")
        radius = button_radius(scale, height)
        self._radius = radius
        # 放在玻璃上（底色是透明色）時，軌道只畫外框、滑塊由背景視窗畫，才會透出背景
        self._use_chip = (self._chip is not None and self._chip.active
                          and str(bg).lower() == _color(t.GLASS_KEY, mode).lower())
        index = self._index()
        if index is not None and self._slider is None:
            self._slider = (xs[index], widths[index])
        hover_index = self._hover if (self._hover is not None and self._hover != index) else None
        if self._use_chip:
            self._chip.set_area((0, inset, total, height - 2 * inset))
            track = _outline_pill(total, height, radius, hex_rgb(_color(t.INPUT_BORDER, mode)) + (255,))
            self._images["track"] = ImageTk.PhotoImage(track)
            canvas.create_image(0, 0, image=self._images["track"], anchor="nw")
            if hover_index is not None:
                self._hover_chip.set((xs[hover_index], inset, widths[hover_index], height - 2 * inset),
                                     radius - inset)
            else:
                self._hover_chip.hide()
            self._place_chip()
        else:
            for chip in (self._chip, self._hover_chip):
                if chip is not None:
                    chip.hide()
            track = _pill(total, height, hex_rgb(_color(t.SEGMENT_TRACK, mode)) + (255,), radius=radius)
            self._images["track"] = ImageTk.PhotoImage(track)
            canvas.create_image(0, 0, image=self._images["track"], anchor="nw")
            if hover_index is not None:
                i = hover_index
                hover = _pill(widths[i], height - 2 * inset, hex_rgb(_color(t.ROW_HOVER, mode)) + (255,),
                              radius=radius - inset)
                self._images["hover"] = ImageTk.PhotoImage(hover)
                canvas.create_image(xs[i], inset, image=self._images["hover"], anchor="nw")
            if index is not None:
                sx, sw = self._slider
                pill = glass_pill(round(sw), height - 2 * inset, mode, radius=radius - inset)
                if self._state == "disabled":
                    pill = pill.copy()
                    pill.putalpha(pill.getchannel("A").point(lambda a: a // 2))
                self._images["slider"] = ImageTk.PhotoImage(pill)
                canvas.create_image(round(sx), inset, image=self._images["slider"], anchor="nw", tags="slider")
        text = _color(t.NAV_TEXT, mode)
        muted = _color(t.MUTED_TEXT, mode)
        disabled = _color(t.DISABLED_TEXT, mode)
        font_on, font_off = self._font(bold=True), self._font()
        self._fonts = (font_on, font_off)
        for i, value in enumerate(self._values):
            selected = i == index
            color = disabled if self._state == "disabled" else (text if selected else muted)
            canvas.create_text(xs[i] + widths[i] / 2, height / 2, text=str(value), fill=color,
                               font=font_on if selected else font_off)
        canvas.configure(cursor="arrow" if self._state == "disabled" else "hand2")

    def _place_chip(self):
        if self._slider is None or self._index() is None:
            self._chip.hide()
            return
        *_, height, inset = self._layout()
        sx, sw = self._slider
        self._chip.set((sx, inset, sw, height - 2 * inset), self._radius - inset)

    def _index(self):
        try:
            return self._values.index(self._value)
        except ValueError:
            return None

    # --- 互動 ---

    def _hit(self, x):
        xs, widths, *_ = self._layout()
        for i, (x0, w) in enumerate(zip(xs, widths)):
            if x0 <= x < x0 + w:
                return i
        return None

    def _set_hover(self, index):
        if index != self._hover:
            self._hover = index
            self.redraw()

    def _on_motion(self, event):
        if self._state != "disabled":
            self._set_hover(self._hit(event.x))

    def _on_click(self, event):
        if self._state == "disabled":
            return
        index = self._hit(event.x)
        if index is None or self._values[index] == self._value:
            return
        xs, widths, *_ = self._layout()
        start = self._slider or (xs[index], widths[index])
        target = (xs[index], widths[index])
        self._value = self._values[index]
        self._hover = None
        animate = _animations_enabled(self)
        self._slider = start
        self.redraw()          # 文字的選取狀態先更新；動畫中只移動滑塊

        def frame(p):
            # 移動中稍微拉長，到點後彈回（像一滴液體）
            stretch = math.sin(math.pi * min(1.0, max(0.0, p))) * abs(target[0] - start[0]) * 0.18
            x = start[0] + (target[0] - start[0]) * p
            w = start[1] + (target[1] - start[1]) * p + stretch
            self._slider = (x - stretch / 2, w)
            if self._use_chip:
                self._place_chip()
            else:
                self.redraw()

        if animate:
            motion.Tween(self, 0.34, frame, easing=motion.ease_out_back, key=f"seg-{id(self)}")
        else:
            self._slider = target
            self.redraw()
        if self._command:
            self._command(self._value)


def _animations_enabled(widget):
    try:
        return bool(widget.winfo_toplevel().animations)
    except Exception:
        return True


# ---------------------------------------------------------------------------
# 玻璃按鈕：三個光源在毛玻璃底下混色
# ---------------------------------------------------------------------------

_button_cache = {}
_glass_buttons = weakref.WeakSet()

BUTTON_STYLE = {   # 主要按鈕：實心霧藍黑（淺色）/ 霧白（深色）
    "Light": {"normal": (31, 52, 68), "hover": (43, 69, 88), "pressed": (24, 41, 56), "disabled": (226, 232, 236),
              "text": "#FFFFFF", "disabled_text": "#9AA6AF"},
    "Dark": {"normal": (227, 234, 239), "hover": (242, 246, 248), "pressed": (203, 213, 220), "disabled": (36, 43, 50),
             "text": "#15212B", "disabled_text": "#5F6B75"},
}


def refresh_buttons():
    """背景顏色換了：所有玻璃按鈕重畫。"""
    _button_cache.clear()
    for button in list(_glass_buttons):
        try:
            button.redraw()
        except Exception:
            pass


def glass_button_image(width, height, mode, colors, state, radius=None):
    """主要按鈕的圖（RGBA）：實心圓角方形，上緣一條很淡的亮線。state：normal / hover / pressed / disabled。"""
    key = (width, height, mode, state, radius)
    image = _button_cache.get(key)
    if image is not None:
        return image
    style = BUTTON_STYLE[mode]
    ss = 3
    w, h = width * ss, height * ss
    r = h / 2 if radius is None else min(h / 2, radius * ss)
    fill = style[state]
    image = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=fill + (255,))
    if state != "disabled":
        top = tuple(min(255, c + 22) for c in fill)
        draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=r, outline=top + (255,), width=ss)
        draw.rounded_rectangle((0, ss * 2, w - 1, h - 1), radius=r, outline=fill + (255,), width=ss)
    image = image.resize((width, height), Image.LANCZOS)
    _button_cache[key] = image
    return image


class GlassButton(tk.Canvas):
    """主要按鈕：實心的圓角方形（淺色是霧藍黑、深色是霧白），畫在 Canvas 上，圓角外側和玻璃接合。

    介面與 CTkButton 相容的部分：text / command / state / font / width / height / bg_color，
    其他 CTk 顏色參數直接忽略。icon=True 時 text 是 Segoe 圖示字。
    """

    def __init__(self, master, text="", command=None, font=None, width=0, height=36, icon=False, **kwargs):
        super().__init__(master, highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._font_spec = font or t.FONT_BUTTON
        self._req_w, self._req_h = width, height
        self._icon = icon
        self._state = kwargs.get("state", "normal")
        self._bg_override = None
        self._hover = self._pressed = False
        self._photo = None
        self._fonts = {}
        _glass_buttons.add(self)
        self.bind("<Enter>", lambda _e: self._set(hover=True))
        self.bind("<Leave>", lambda _e: self._set(hover=False, pressed=False))
        self.bind("<ButtonPress-1>", lambda _e: self._set(pressed=True))
        self.bind("<ButtonRelease-1>", self._on_release)
        self._actual = None
        self._drawn = (0, 0)
        self.bind("<Configure>", self._on_configure)
        try:
            ctk.AppearanceModeTracker.add(lambda _m: self.redraw(), self)
        except Exception:
            pass
        self.redraw()

    # --- CTkButton 相容 ---

    def configure(self, cnf=None, **kwargs):
        if cnf:
            kwargs.update(cnf)
        redraw = False
        for key in ("text", "font", "width", "height", "state", "command", "bg_color"):
            if key not in kwargs:
                continue
            value = kwargs.pop(key)
            if key == "text":
                self._text = value
            elif key == "font":
                self._font_spec, self._fonts = value, {}
            elif key == "width":
                self._req_w = value
            elif key == "height":
                self._req_h = value
            elif key == "state":
                self._state = str(value)
                super().configure(cursor="hand2" if self._state != "disabled" else "")
            elif key == "command":
                self._command = value
                continue
            elif key == "bg_color":
                self._bg_override = value
            redraw = True
        tk_keys = {k: v for k, v in kwargs.items() if k in ("cursor",)}
        if tk_keys:
            super().configure(**tk_keys)
        if redraw:
            self.redraw()

    config = configure

    def cget(self, key):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        if key == "command":
            return self._command
        if key == "font":
            return self._font_spec
        return super().cget(key)

    def invoke(self):
        if self._state != "disabled" and self._command:
            self._command()

    # --- 繪製 ---

    def _scale(self):
        try:
            return ctk.ScalingTracker.get_widget_scaling(self)
        except Exception:
            return 1.0

    def _font(self):
        s = self._scale()
        key = (s, self._icon)
        if key not in self._fonts:
            spec = self._font_spec
            family = t.icon_font(spec[1])[0] if self._icon else spec[0]
            weight = "bold" if (len(spec) > 2 and "bold" in spec[2:]) else "normal"
            self._fonts[key] = tkfont.Font(family=family, size=-round(spec[1] * s), weight=weight)
        return self._fonts[key]

    def _background(self, mode):
        if self._bg_override is not None:
            return _color(self._bg_override, mode)
        widget = self.master
        while widget is not None:
            try:
                color = widget.cget("fg_color")
            except Exception:
                try:
                    return widget.cget("bg")
                except Exception:
                    return _color(t.GLASS_KEY, mode)
            if color != "transparent":
                return _color(color, mode)
            widget = widget.master
        return _color(t.GLASS_KEY, mode)

    def _colors(self):
        try:
            return self.winfo_toplevel().backdrop.colors
        except Exception:
            try:
                return self.nametowidget(".").backdrop.colors
            except Exception:
                return DEFAULT_COLORS

    def redraw(self):
        if not self.winfo_exists():
            return
        mode = mode_name()
        s = self._scale()
        font = self._font()
        height = round(self._req_h * s)
        width = round(self._req_w * s) if self._req_w else font.measure(self._text) + round(36 * s)
        if self._icon and not self._req_w:
            width = height
        width = max(width, height)
        natural = width
        if self._actual and self._actual[0] > width:      # pack(fill="x") 撐寬時畫滿實際寬度
            width = self._actual[0]
        state = ("disabled" if self._state == "disabled" else
                 "pressed" if self._pressed else "hover" if self._hover else "normal")
        style = BUTTON_STYLE[mode]
        super().configure(width=natural, height=height, bg=self._background(mode))
        self._drawn = (width, height)
        self._photo = ImageTk.PhotoImage(glass_button_image(width, height, mode, self._colors(), state,
                                                            radius=button_radius(s, height)))
        self.delete("all")
        self.create_image(0, 0, image=self._photo, anchor="nw")
        self.create_text(width / 2, height / 2 + (1 if state == "pressed" else 0), text=self._text, font=font,
                         fill=style["disabled_text"] if state == "disabled" else style["text"])

    def _on_configure(self, event):
        if abs(event.width - self._drawn[0]) > 1:
            self._actual = (event.width, event.height)
            self.redraw()

    # --- 互動 ---

    def _set(self, hover=None, pressed=None):
        if self._state == "disabled":
            return
        if hover is not None:
            self._hover = hover
        if pressed is not None:
            self._pressed = pressed
        self.redraw()

    def _on_release(self, event):
        was_pressed = self._pressed
        self._set(pressed=False)
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        if was_pressed and inside:
            self.invoke()


# ---------------------------------------------------------------------------
# 玻璃滑塊（透出背景）：畫在背景視窗上，主視窗那一塊是透明色
# ---------------------------------------------------------------------------

CHIP_STYLE = {   # tint：滑塊玻璃的底色；interior：透出背景的比例；rim：上緣亮邊 → 下緣暗邊（RGBA）
    "Light": {"tint": (255, 255, 255), "interior": 0.40, "rim": ((255, 255, 255, 255), (118, 140, 156, 110)),
              "weak": 0.7},
    "Dark": {"tint": (62, 72, 84), "interior": 0.62, "rim": ((255, 255, 255, 120), (0, 0, 0, 90)), "weak": 0.5},
}
_chip_masks = {}


def _chip_overlay(width, height, radius, mode):
    """滑塊的圓角遮罩（L）與光邊（RGBA），依尺寸快取。"""
    key = (width, height, round(radius), mode)
    cached = _chip_masks.get(key)
    if cached is not None:
        return cached
    ss = 3
    w, h, r = width * ss, height * ss, max(0, radius) * ss
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
    top, bottom = CHIP_STYLE[mode]["rim"]
    ring = Image.new("L", (w, h), 0)
    ImageDraw.Draw(ring).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, outline=255, width=round(ss * 1.2))
    fade = Image.linear_gradient("L").resize((w, h))
    overlay = Image.composite(Image.new("RGBA", (w, h), bottom), Image.new("RGBA", (w, h), top), fade)
    overlay.putalpha(Image.composite(overlay.getchannel("A"), Image.new("L", (w, h), 0), ring))
    result = (mask.resize((width, height), Image.LANCZOS), overlay.resize((width, height), Image.LANCZOS))
    if len(_chip_masks) > 300:
        _chip_masks.clear()
    _chip_masks[key] = result
    return result


class GlassChip:
    """一塊透出背景的玻璃（選取滑塊、hover）。位置是 widget 內的實際像素座標。

    主視窗裡那塊地方必須是透明色（widget 不畫任何東西），背景視窗在正下方畫：
    背景光源透過比面板更亮的玻璃 + 光邊。會被祖先元件（例如捲動區）裁切。

    area：背景視窗上的圖固定蓋住的範圍（例如整條分段按鈕的軌道）。滑塊移動時只換圖、
    不移動視窗，才不會出現舊位置還沒重畫的殘影。host：附屬的 hover 玻璃畫在主滑塊的圖裡。
    """

    def __init__(self, backdrop, widget, weak=False, host=None):
        self.backdrop = backdrop
        self.widget = widget
        self.weak = weak
        self.host = host
        self.rect = None
        self.radius = 0
        self.area = None
        self.subs = []
        self.label = None
        self.photo = None
        self._job = None
        self._placed = None
        if host is not None:
            host.subs.append(self)
            return
        backdrop.chips.append(self)
        ancestor = widget
        while ancestor is not None and ancestor is not backdrop.app:
            for sequence in ("<Configure>", "<Map>", "<Unmap>"):
                try:
                    ancestor.bind(sequence, self.schedule, add="+")
                except (NotImplementedError, tk.TclError):
                    pass
            ancestor = ancestor.master

    @property
    def active(self):
        return self.backdrop.enabled

    def set(self, rect, radius):
        rect = tuple(round(v) for v in rect)
        if rect == self.rect and radius == self.radius:
            return
        self.rect = rect
        self.radius = radius
        self._changed()

    def hide(self):
        if self.rect is not None:
            self.rect = None
            self._changed()

    def set_area(self, area):
        area = None if area is None else tuple(round(v) for v in area)
        if area != self.area:
            self.area = area
            self.update()

    def _changed(self):
        (self.host or self).update()

    def schedule(self, _event=None):
        if self._job is None:
            try:
                self._job = self.widget.after_idle(self._run)
            except tk.TclError:
                pass

    def _run(self):
        self._job = None
        self.update()

    def _items(self):
        """要畫的玻璃：(rect, radius, weak)，先畫 hover 再畫選取滑塊。"""
        items = [(sub.rect, sub.radius, True) for sub in self.subs if sub.rect is not None]
        if self.rect is not None:
            items.append((self.rect, self.radius, self.weak))
        return items

    def _visible_box(self, rect):
        """rect（widget 座標）在視窗座標中的 (完整框, 可見框)；看不到時回傳 None。"""
        app, widget = self.backdrop.app, self.widget
        try:
            if not widget.winfo_exists() or not widget.winfo_viewable():
                return None
            ox, oy = app.winfo_rootx(), app.winfo_rooty()
            x, y, w, h = rect
            wx, wy = widget.winfo_rootx() - ox + x, widget.winfo_rooty() - oy + y
            full = (wx, wy, wx + w, wy + h)
            box = [max(0, wx), max(0, wy), min(app.winfo_width(), wx + w), min(app.winfo_height(), wy + h)]
            ancestor = widget.master
            while ancestor is not None and ancestor is not app:
                ax, ay = ancestor.winfo_rootx() - ox, ancestor.winfo_rooty() - oy
                box = [max(box[0], ax), max(box[1], ay), min(box[2], ax + ancestor.winfo_width()),
                       min(box[3], ay + ancestor.winfo_height())]
                ancestor = ancestor.master
        except tk.TclError:
            return None
        if box[2] - box[0] < 1 or box[3] - box[1] < 1:
            return None
        return full, tuple(box)

    def update(self):
        if self.host is not None:
            self.host.update()
            return
        backdrop = self.backdrop
        if not backdrop.enabled or backdrop.window is None:
            return
        items = self._items()
        small = backdrop.last_small
        boxes = None
        if items and small is not None:
            area = self.area
            if area is None:          # 沒指定範圍：剛好蓋住所有玻璃
                x0 = min(r[0] for r, _, _ in items)
                y0 = min(r[1] for r, _, _ in items)
                x1 = max(r[0] + r[2] for r, _, _ in items)
                y1 = max(r[1] + r[3] for r, _, _ in items)
                area = (x0, y0, x1 - x0, y1 - y0)
            boxes = self._visible_box(area)
        if boxes is None:
            if self.label is not None and self._placed is not None:
                self.label.place_forget()
                self._placed = None
            return
        full, box = boxes
        image = self._render(small, backdrop.last_mode, full, box, items)
        size = (box[2] - box[0], box[3] - box[1])
        if self.label is None:
            self.label = tk.Label(backdrop.window, bd=0, highlightthickness=0, padx=0, pady=0)
            backdrop.bind_forwarding(self.label)
        if self.photo is None or (self.photo.width(), self.photo.height()) != size:
            self.photo = ImageTk.PhotoImage(image)
            self.label.configure(image=self.photo)
        else:
            self.photo.paste(image)
        placed = (box[0], box[1], size[0], size[1])
        if placed != self._placed:
            self.label.place(x=box[0], y=box[1], width=size[0], height=size[1])
            self.label.lift()
            self._placed = placed

    def refresh(self):
        """背景流動時重畫（位置不變）。"""
        if self._placed is not None:
            self.update()

    def _render(self, small, mode, full, box, items):
        x0, y0, x1, y1 = full
        w, h = x1 - x0, y1 - y0
        region = field_region(small, full)
        style = CHIP_STYLE[mode]
        tint = tuple(int(c) for c in tint_rgb(mode))
        panel = Image.blend(Image.new("RGB", (w, h), tint), region, STYLE[mode]["interior"])
        glassy = Image.blend(Image.new("RGB", (w, h), style["tint"]), region, style["interior"])
        image = panel.convert("RGBA")
        ox, oy = self._area_origin(full)
        for rect, radius, weak in items:
            rx, ry, rw, rh = rect
            px, py = rx - ox, ry - oy
            if rw < 1 or rh < 1:
                continue
            crop = (px, py, px + rw, py + rh)
            chip = glassy.crop(crop)
            if weak:
                chip = Image.blend(panel.crop(crop), chip, style["weak"])
            mask, overlay = _chip_overlay(rw, rh, radius, mode)
            piece = Image.new("RGBA", (rw, rh))
            piece.paste(chip.convert("RGBA"), (0, 0))
            piece.putalpha(mask)
            image.alpha_composite(piece, (max(0, px), max(0, py)), (max(0, -px), max(0, -py)))
            if not weak:
                image.alpha_composite(overlay, (max(0, px), max(0, py)), (max(0, -px), max(0, -py)))
        image = image.convert("RGB")
        return image.crop((box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0))

    def _area_origin(self, full):
        """area 左上角在 widget 座標中的位置（把玻璃的 widget 座標換成圖內座標）。"""
        app, widget = self.backdrop.app, self.widget
        return (full[0] - (widget.winfo_rootx() - app.winfo_rootx()),
                full[1] - (widget.winfo_rooty() - app.winfo_rooty()))


def chip_for(widget, weak=False, host=None):
    """主視窗裡的元件才有透明玻璃滑塊；其他視窗（或不支援時）回傳 None，改用一般的圖。"""
    try:
        backdrop = widget.winfo_toplevel().backdrop
    except Exception:
        return None
    return GlassChip(backdrop, widget, weak=weak, host=host)


def _outline_pill(width, height, radius, color, ss=3):
    """只有外框的圓角矩形（內部透明，在主視窗裡會透出背景）。"""
    img = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, width * ss - 1, height * ss - 1), round(radius * ss),
                                          outline=color, width=ss)
    return img.resize((width, height), Image.LANCZOS)
