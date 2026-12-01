'''主視窗的動畫：補間（tween）與緩動曲線。

只做 Tk 能流暢跑的效果：視窗透明度、視窗 / 元件的位置移動。
（改變視窗或頁面「大小」會讓所有元件重新排版，在 Tk 裡會卡頓，所以不用。）
'''

import time

FRAME_MS = 10


def ease_out_cubic(p):
    return 1 - (1 - p) ** 3


def ease_in_cubic(p):
    return p * p * p


def ease_out_back(p, overshoot=1.4):
    p -= 1
    return 1 + (overshoot + 1) * p ** 3 + overshoot * p ** 2


class Tween:
    """在 duration 秒內，以 easing 曲線把進度 0→1 交給 on_frame(eased)；結束時呼叫 on_done()。

    同一個 key 的新動畫會取代舊的（例如連續切換頁面）。
    """

    _running = {}

    def __init__(self, widget, duration, on_frame, on_done=None, easing=ease_out_cubic, key=None):
        self.widget = widget
        self.duration = max(0.01, duration)
        self.on_frame = on_frame
        self.on_done = on_done
        self.easing = easing
        self.key = key
        self._after_id = None
        if key is not None:
            previous = Tween._running.get(key)
            if previous is not None:
                previous.cancel(finish=True)
            Tween._running[key] = self
        self._started = time.monotonic()
        self._frame()

    def _frame(self):
        self._after_id = None
        progress = min(1.0, (time.monotonic() - self._started) / self.duration)
        try:
            self.on_frame(self.easing(progress))
        except Exception:
            progress = 1.0          # 元件已被刪除等情況：直接結束
        if progress < 1.0:
            self._after_id = self.widget.after(FRAME_MS, self._frame)
        else:
            self._finish()

    def _finish(self):
        if self.key is not None and Tween._running.get(self.key) is self:
            del Tween._running[self.key]
        if self.on_done:
            done, self.on_done = self.on_done, None
            done()

    def cancel(self, finish=False):
        """停止動畫；finish=True 時直接跳到最後一格並呼叫 on_done。"""
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if finish:
            try:
                self.on_frame(1.0)
            except Exception:
                pass
            self._finish()
        else:
            self.on_done = None
            if self.key is not None and Tween._running.get(self.key) is self:
                del Tween._running[self.key]
