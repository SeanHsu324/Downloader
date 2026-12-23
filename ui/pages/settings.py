'''設定頁：分組清單（左側說明、右側控制項）。'''

import os
from tkinter import colorchooser, filedialog, messagebox

import customtkinter as ctk

from modules import config  # type: ignore
from modules.log import logger  # type: ignore
from ui import theme as t
from ui.glass import GlassSegmented
from ui.widgets import Page, icon_button, menu_button

COOKIE_HELP_URL = "https://seanhsu324.github.io/Downloader/#cookies"
HELP_URL = "https://seanhsu324.github.io/Downloader/#showcase"


class SettingsList(Page):
    """設定類頁面的共用版面：分組標題 + 一列一個設定（左側說明、右側控制項）。"""

    def __init__(self, app):
        super().__init__(app)
        self.scroll = ctk.CTkScrollableFrame(self.body, fg_color="transparent")
        self.scroll.pack(fill="both", expand=True)
        self.scroll.grid_columnconfigure(0, weight=1)
        self._row = 0

    def _section(self, title):
        ctk.CTkLabel(self.scroll, text=title, font=t.FONT_H2, anchor="w").grid(
            row=self._row, column=0, sticky="ew", pady=(22 if self._row else 10, 8), padx=4)
        self._row += 1

    def _row_frame(self, label, hint):
        row = ctk.CTkFrame(self.scroll, fg_color=t.GLASS_CARD, border_width=1, border_color=t.GLASS_BORDER, corner_radius=16)
        row.grid(row=self._row, column=0, sticky="ew", pady=3, padx=(0, 6))
        self._row += 1
        texts = ctk.CTkFrame(row, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True, padx=18, pady=12)
        row.title_label = ctk.CTkLabel(texts, text=label, font=t.FONT_BODY, anchor="w")
        row.title_label.pack(fill="x")
        row.hint_label = ctk.CTkLabel(texts, text=hint, font=t.FONT_SMALL, text_color=t.MUTED_TEXT,
                                      anchor="w", justify="left")
        if hint is not None:
            row.hint_label.pack(fill="x")
        # 右側控制項要有邊距
        spacer = ctk.CTkFrame(row, fg_color="transparent", width=14, height=1)
        spacer.pack(side="right")

        # 文字區最後才排版：右側控制項先拿到需要的寬度，長路徑不會把按鈕擠扁
        def repack_texts():
            if texts.winfo_exists():
                texts.pack_forget()
                texts.pack(side="left", fill="x", expand=True, padx=18, pady=12)
        row.after_idle(repack_texts)
        return row

    def _switch(self, label, hint, key, confirm_off=None, on_change=None):
        row = self._row_frame(label, hint)
        var = ctk.StringVar(value=self.settings.get(key))

        def changed():
            value = var.get()
            if value == "False" and confirm_off and not messagebox.askyesno("操作確認", confirm_off):
                var.set("True")
                return
            self.settings.set(key, value)
            if on_change:
                on_change()

        switch = self.theme.field(ctk.CTkSwitch(row, text="", variable=var, onvalue="True", offvalue="False",
                                                command=changed, width=46))
        switch.pack(side="right")
        switch.var = var
        switch.key = key
        self._switches = getattr(self, "_switches", []) + [switch]
        return switch

    def refresh_switches(self):
        for switch in getattr(self, "_switches", []):
            switch.var.set(self.settings.get(switch.key))


class SettingsPage(SettingsList):
    title = "設定"

    def __init__(self, app):
        super().__init__(app)

        # --- 外觀 ---
        self._section("外觀")
        self.mode_button = self.theme.segmented(GlassSegmented(
            self._row_frame("主題", "深色、淺色，或跟著 Windows 設定"),
            values=list(t.BACKGROUND_MODES), command=self._on_mode_change, font=t.FONT_BODY))
        self.mode_button.pack(side="right")

        accent_row = self._row_frame("主題色", "按鈕、側邊欄與進度條的顏色")
        icon_button(accent_row, self.theme, None, self._choose_color, text="選擇顏色", size=32,
                    accent=False).pack(side="right")
        self.accent_dot = ctk.CTkLabel(accent_row, text="", width=22, height=22, corner_radius=11)
        self.accent_dot.pack(side="right", padx=(0, 10))
        self.theme.on_apply(lambda: self.accent_dot.configure(fg_color=self.theme.colors[0]))

        # 背景漸層：三個顏色（點色塊換色），右邊「⋯」有預設配色
        from ui import glass
        gradient_row = self._row_frame("背景漸層", "主視窗背後流動的三個顏色；點色塊更換，或從「⋯」選預設配色")
        menu_button(gradient_row, self.theme, lambda: [
            (name, lambda c=colors: self._set_gradient(list(c))) for name, colors in glass.PRESETS.items()
        ]).pack(side="right")
        self.gradient_swatches = []
        for index in reversed(range(3)):
            swatch = ctk.CTkButton(gradient_row, text="", width=28, height=28, corner_radius=14, border_width=2,
                                   border_color=t.INPUT_BORDER, command=lambda i=index: self._pick_gradient(i))
            swatch.pack(side="right", padx=(0, 8))
            self.gradient_swatches.insert(0, swatch)
        self._show_gradient()
        self._switch("背景流動", "漸層在背後慢慢流動（只在視窗是使用中的時候）；關閉後背景固定不動", "backdrop_flow",
                     on_change=self.app.backdrop.invalidate)

        # --- 下載 ---
        self._section("下載")
        folder_row = self._row_frame("下載位置", "")
        self.folder_hint = folder_row.hint_label
        menu_button(folder_row, self.theme, [("開啟資料夾", self._open_folder),
                                             ("變更下載位置…", self._choose_folder)]).pack(side="right")

        self.concurrent_button = self.theme.segmented(GlassSegmented(
            self._row_frame("同時下載數量", "太多可能會被網站暫時限制"),
            values=list(config.MAX_CONCURRENT_CHOICES), font=t.FONT_BODY, width=120,
            command=lambda value: self.settings.set("max_concurrent", value)))
        self.concurrent_button.pack(side="right")

        self._switch("下載字幕", "下載 mp4 時一併下載中文 / 英文字幕（嵌入影片並另存 .srt）", "subtitles")
        self._switch("自動帶入剪貼簿的網址", "複製影片網址後回到下載頁，自動填入網址欄", "clipboard_watch")
        self._switch("下載整個頻道前先確認", "避免不小心下載上百部影片", "check_button")

        # --- 登入 ---
        self._section("登入（年齡限制、會員影片）")
        cookie_row = self._row_frame("網站 cookie", "")
        self.cookie_hint = cookie_row.hint_label
        menu_button(cookie_row, self.theme, [("設定教學", lambda: app.open_url(COOKIE_HELP_URL)),
                                             ("開啟安裝資料夾", self._open_install_folder)]).pack(side="right")

        oauth_row = self._row_frame("OAuth2 裝置驗證", "開發中，暫時無法使用")
        ctk.CTkSwitch(oauth_row, text="", state="disabled", width=46).pack(side="right")

        self._section("其他")
        self._switch("介面動畫效果", "視窗淡入淡出、切換頁面時的滑入動畫；電腦較慢時可以關閉", "animations")
        self.update_switch = self._switch("啟動時檢查更新", "有新版本時提示更新", "renew_check_button",
                                          confirm_off="確定關閉「檢查更新」嗎？\n這可能會導致您錯過重要的軟體更新。")
        help_row = self._row_frame("使用教學與問題回報", "官網的使用說明；發生問題時可以查看執行日誌，提供給開發者")
        menu_button(help_row, self.theme, [("開啟使用教學", lambda: app.open_url(HELP_URL)),
                                           ("查看執行日誌", lambda: logger.show_log_window(app, app.ico_path))]
                    ).pack(side="right")

    # --- 顯示 ---

    def on_show(self):
        mode = self.settings.get("background_color")
        self.mode_button.set({v: k for k, v in t.BACKGROUND_MODES.items()}.get(mode, "系統"))
        self.concurrent_button.set(self.settings.get("max_concurrent"))
        self.folder_hint.configure(text=self.settings.download_folder)
        for switch in getattr(self, "_switches", []):
            switch.var.set(self.settings.get(switch.key))
        status = config.cookie_status()
        self.cookie_hint.configure(text={
            "ok": "✓ 已設定：下載時會使用登入狀態（可下載年齡限制影片）",
            "invalid": "⚠ 格式不正確：第一行必須是 # Netscape HTTP Cookie File",
            "empty": "未設定：用 Cookie-Editor 匯出 cookie 貼進 cookie.txt，即可下載年齡限制影片（見設定教學）",
        }[status] + f"\n{config.COOKIE_PATH}")

    # --- 動作 ---

    def _on_mode_change(self, choice):
        mode = t.BACKGROUND_MODES.get(choice)
        if mode:
            self.theme.set_mode(mode)

    def _show_gradient(self):
        for swatch, color in zip(self.gradient_swatches, self.app.backdrop.colors):
            swatch.configure(fg_color=color, hover_color=color)

    def _set_gradient(self, colors):
        self.app.backdrop.set_colors(colors)
        self._show_gradient()

    def _pick_gradient(self, index):
        colors = list(self.app.backdrop.colors)
        color_code = colorchooser.askcolor(parent=self.app, initialcolor=colors[index])[1]
        if color_code:
            colors[index] = color_code
            self._set_gradient(colors)

    def _choose_color(self):
        color_code = colorchooser.askcolor(parent=self.app, initialcolor=self.settings.get("subject_color"))[1]
        if color_code:
            self.theme.set_accent(color_code)

    def _choose_folder(self):
        folder = filedialog.askdirectory(title="變更下載位置", initialdir=self.settings.download_folder)
        if folder:
            self.settings.set("download_folder", folder)
            self.folder_hint.configure(text=folder)

    def _open_folder(self):
        folder = self.settings.download_folder
        os.makedirs(folder, exist_ok=True)
        os.startfile(folder)

    def _open_install_folder(self):
        if os.path.isdir(config.INSTALL_DIR):
            os.startfile(config.INSTALL_DIR)

