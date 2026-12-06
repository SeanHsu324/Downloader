'''漸層光暈卡片：卡片底部有一團模糊的紫、藍、青色光（Tk 不支援漸層，用 PIL 畫成背景圖）。

放在光暈上的元件無法真的透明（圓角外側會露出 bg_color 的方塊），所以用 blend() 註冊後：
背景圖在這些元件底下會「攤平」成單一顏色（邊緣羽化，看不出來），元件的 bg_color 也設成
同一個顏色，圓角就和背景完全接合。
'''

import weakref

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFilter

from ui import theme as t

# (中心 x, 中心 y, 半徑)：相對於光暈區域的寬高
BLOBS = ((0.18, 1.05, 0.55), (0.55, 1.15, 0.55), (0.92, 0.95, 0.45))
_cards = weakref.WeakSet()


def set_palette(colors):
    """光暈改用使用者選的三個顏色（與背景漸層相同）；淺色模式用淡一點的版本。"""
    rgb = [tuple(int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for c in colors]
    GLOW_COLORS["Dark"] = tuple(rgb)
    GLOW_COLORS["Light"] = tuple(tuple(round(v * 0.45 + 255 * 0.55) for v in c) for c in rgb)
    for card in list(_cards):
        try:
            card._key = None
            card._schedule()
        except Exception:
            pass


GLOW_COLORS = {
    "Dark": ((124, 92, 255), (70, 110, 255), (40, 180, 190)),
    "Light": ((196, 178, 255), (170, 196, 255), (160, 228, 226)),
}
GLOW_ALPHA = {"Dark": 0.55, "Light": 0.75}
DOWNSAMPLE = 6
MODES = ("Light", "Dark")


def _hex(color):
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def glow_image(width, height, mode, band=None, radius=t.CARD_RADIUS, strength=1.0, blobs=BLOBS,
               base=None):
    """圓角卡片背景：底色 + 底部的模糊光暈；圓角外側透明。width/height 為實際像素。"""
    base = _hex(base or t.CARD_BG[0 if mode == "Light" else 1])
    band = min(height, band or height)
    small_w, small_h = max(4, width // DOWNSAMPLE), max(4, band // DOWNSAMPLE)
    layer = Image.new("RGB", (small_w, small_h), base)
    alpha = GLOW_ALPHA[mode] * strength
    for (cx, cy, r), color in zip(blobs, GLOW_COLORS[mode]):
        blob = Image.new("L", (small_w, small_h), 0)
        rx, ry = r * small_w, r * small_h * 1.6
        ImageDraw.Draw(blob).ellipse((cx * small_w - rx, cy * small_h - ry, cx * small_w + rx, cy * small_h + ry),
                                     fill=int(255 * alpha))
        blob = blob.filter(ImageFilter.GaussianBlur(max(2, small_w / 9)))
        layer = Image.composite(Image.new("RGB", layer.size, color), layer, blob)
    # 上緣淡出，光暈和純色區之間沒有接縫
    fade = Image.linear_gradient("L").resize((small_w, small_h))
    layer = Image.composite(layer, Image.new("RGB", layer.size, base), fade)
    image = Image.new("RGB", (width, height), base)
    image.paste(layer.resize((width, band), Image.BICUBIC), (0, height - band))
    mask = Image.new("L", (width * 2, height * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width * 2 - 1, height * 2 - 1), radius=radius * 2, fill=255)
    rgba = image.convert("RGBA")
    rgba.putalpha(mask.resize((width, height), Image.LANCZOS))
    return rgba


def flatten_under(image, boxes, feather):
    """把 boxes 範圍內的背景攤平成平均色（邊緣羽化）。回傳 (新圖, 每個 box 的顏色)。"""
    alpha = image.getchannel("A")
    rgb = image.convert("RGB")
    colors = []
    for (x0, y0, x1, y1) in boxes:
        region = rgb.crop((max(0, x0 - feather), max(0, y0 - feather),
                           min(rgb.width, x1 + feather), min(rgb.height, y1 + feather)))
        color = region.resize((1, 1), Image.BOX).getpixel((0, 0))
        mask = Image.new("L", rgb.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((x0 - feather // 2, y0 - feather // 2, x1 + feather // 2,
                                                y1 + feather // 2), radius=feather, fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(feather / 2))
        ImageDraw.Draw(mask).rectangle((x0, y0, x1, y1), fill=255)
        rgb = Image.composite(Image.new("RGB", rgb.size, color), rgb, mask)
        colors.append("#%02x%02x%02x" % color)
    rgb.putalpha(alpha)
    return rgb, colors


class GlowCard(ctk.CTkFrame):
    """底部帶光暈的卡片。band：光暈高度（邏輯像素，None = 整張卡片）。"""

    FEATHER = 14

    def __init__(self, master, band=180, strength=1.0, **kwargs):
        kwargs.setdefault("fg_color", t.CARD_BG)
        kwargs.setdefault("corner_radius", t.CARD_RADIUS)
        super().__init__(master, **kwargs)
        _cards.add(self)
        self.band = band
        self.strength = strength
        self._base_color = kwargs["fg_color"]
        self._blended = []
        self._key = None
        self._after = None
        # 圓角外側要露出卡片後面的顏色，不是卡片本身的底色
        self.background = ctk.CTkLabel(self, text="", fg_color="transparent", bg_color=self.cget("bg_color"))
        self.background.place(x=0, y=0, relwidth=1, relheight=1)
        self._raise_background()
        self.bind("<Configure>", self._schedule, add="+")

    def blend(self, *widgets):
        """這些元件放在光暈上：底下的背景攤平成單色，元件的 bg_color 設成同一色。"""
        self._blended.extend(widgets)
        for widget in widgets:
            try:
                widget.bind("<Configure>", self._schedule, add="+")
                widget.bind("<Map>", self._schedule, add="+")
                widget.bind("<Unmap>", self._schedule, add="+")
            except NotImplementedError:      # CTkSegmentedButton 不支援 bind；卡片尺寸改變時仍會重畫
                pass
        self._schedule()

    def _scale(self):
        try:
            return self._get_widget_scaling()
        except Exception:
            return 1.0

    def _raise_background(self):
        """背景圖放在卡片自己的畫布之上、其他子元件之下。"""
        self.tk.call("raise", self.background._w, self._canvas._w)

    def _schedule(self, _event=None):
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(50, self._render)

    def refresh(self):
        self._schedule()

    def _boxes(self):
        self._blended = [w for w in self._blended if w.winfo_exists()]
        boxes, widgets = [], []
        for widget in self._blended:
            if not widget.winfo_ismapped():
                continue
            x = widget.winfo_rootx() - self.winfo_rootx()
            y = widget.winfo_rooty() - self.winfo_rooty()
            boxes.append((x, y, x + widget.winfo_width() - 1, y + widget.winfo_height() - 1))
            widgets.append(widget)
        return boxes, widgets

    def _render(self):
        self._after = None
        if not self.winfo_exists():
            return
        width, height = self.winfo_width(), self.winfo_height()
        if width < 20 or height < 20:
            return
        boxes, widgets = self._boxes()
        key = (width, height, tuple(boxes))
        if key == self._key:
            return
        self._key = key
        scale = self._scale()
        band = round(self.band * scale) if self.band else None
        radius = round(t.CARD_RADIUS * scale)
        feather = round(self.FEATHER * scale)
        images, colors = {}, {}
        for i, mode in enumerate(MODES):
            base = self._base_color[i] if isinstance(self._base_color, (tuple, list)) else None
            image = glow_image(width, height, mode, band, radius, self.strength, base=base)
            images[mode], colors[mode] = flatten_under(image, boxes, feather)
        image = ctk.CTkImage(images["Light"], images["Dark"], size=(width / scale, height / scale))
        self.background.configure(image=image)
        self._raise_background()
        for index, widget in enumerate(widgets):
            try:
                widget.configure(bg_color=(colors["Light"][index], colors["Dark"][index]))
            except Exception:
                pass
