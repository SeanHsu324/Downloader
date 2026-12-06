'''與程式風格一致的對話框：輸入文字、確認、訊息。

取代 tkinter.simpledialog（字很小、羽毛圖示、灰色舊式按鈕）。
都是強制回應視窗：呼叫後會等使用者關閉才回傳。
'''

import customtkinter as ctk

from ui import theme as t

WIDTH = 420


class _Dialog(ctk.CTkToplevel):
    width = WIDTH

    def __init__(self, parent, title):
        self.app = parent.winfo_toplevel()
        super().__init__(self.app)
        self.result = None
        self.withdraw()
        self.title(title)
        self.resizable(False, False)
        self.transient(self.app)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=24, pady=(20, 18))
        # CTkToplevel 建立後約 200ms 會把圖示改回預設，要晚一點再設定
        icon = getattr(self.app, "ico_path", None)
        if icon:
            self.after(250, lambda: self._set_icon(icon))

    def _set_icon(self, icon):
        try:
            self.iconbitmap(icon)
        except Exception:
            pass

    def _buttons(self, ok_text, cancel_text=None, danger=False):
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", pady=(18, 0))
        if danger:
            ok = ctk.CTkButton(row, text=ok_text, font=t.FONT_BUTTON, width=110, height=34, corner_radius=t.PILL,
                               command=self._ok)
        else:
            from ui.glass import GlassButton
            ok = GlassButton(row, text=ok_text, font=t.FONT_BUTTON, width=110, height=36, command=self._ok)
        if danger:
            ok.configure(fg_color=("#C62828", "#B23A3A"), hover_color=("#A31F1F", "#8F2E2E"), text_color="white")
        else:
            self.app.theme.button(ok)
        ok.pack(side="right")
        if cancel_text:
            ctk.CTkButton(row, text=cancel_text, font=t.FONT_BUTTON, width=96, height=34, corner_radius=t.PILL,
                          fg_color=t.ROW_BG, hover_color=t.NAV_HOVER, text_color=t.NAV_TEXT,
                          command=self._cancel).pack(side="right", padx=(0, 8))
        self.bind("<Return>", lambda _e: self._ok())
        return ok

    def _message(self, text):
        ctk.CTkLabel(self.body, text=text, font=t.FONT_BODY, justify="left", anchor="w",
                     wraplength=self.width - 48).pack(fill="x")

    def _ok(self):
        self.result = True
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    def run(self, focus=None):
        self.update_idletasks()
        # CTk 的 geometry 寬高會再乘上縮放比例，winfo_* 則是實際像素
        try:
            scale = self._get_window_scaling()
        except Exception:
            scale = 1.0
        height = round(self.winfo_reqheight() / scale)
        x = self.app.winfo_rootx() + (self.app.winfo_width() - round(self.width * scale)) // 2
        y = self.app.winfo_rooty() + max(60, (self.app.winfo_height() - round(height * scale)) // 3)
        self.geometry(f"{self.width}x{height}+{x}+{y}")
        self.deiconify()
        self.lift()
        self.grab_set()
        (focus or self).focus_force()
        self.wait_window()
        return self.result


class _AskString(_Dialog):
    def __init__(self, parent, title, prompt, initial=""):
        super().__init__(parent, title)
        ctk.CTkLabel(self.body, text=prompt, font=t.FONT_BODY, anchor="w").pack(fill="x", pady=(0, 8))
        self.entry = ctk.CTkEntry(self.body, font=t.FONT_BODY, height=36)
        self.entry.pack(fill="x")
        self.entry.insert(0, initial)
        self.entry.select_range(0, "end")
        self._buttons("確定", "取消")

    def _ok(self):
        self.result = self.entry.get().strip() or None
        self.destroy()


def ask_string(parent, title, prompt, initial=""):
    """輸入一行文字；取消或空白時回傳 None。"""
    dialog = _AskString(parent, title, prompt, initial)
    return dialog.run(focus=dialog.entry)


def confirm(parent, title, message, ok_text="確定", danger=False):
    """確認對話框；按下 ok_text 時回傳 True。"""
    dialog = _Dialog(parent, title)
    dialog._message(message)
    dialog._buttons(ok_text, "取消", danger=danger)
    return bool(dialog.run())


def info(parent, title, message):
    dialog = _Dialog(parent, title)
    dialog._message(message)
    dialog._buttons("確定")
    dialog.run()
