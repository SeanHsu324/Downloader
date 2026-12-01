'''設定頁：分組清單（左側說明、右側控制項）。'''

import os
from tkinter import colorchooser, filedialog, messagebox

import customtkinter as ctk

from modules import config  # type: ignore
from modules.log import logger  # type: ignore
from ui import theme as t
from ui.widgets import Page, icon_button

COOKIE_HELP_URL = "https://seanhsu324.github.io/Downloader/#cookies"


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
        row = ctk.CTkFrame(self.scroll, fg_color=t.CARD_BG, corner_radius=10)
        row.grid(row=self._row, column=0, sticky="ew", pady=3, padx=(0, 6))
        self._row += 1
        texts = ctk.CTkFrame(row, fg_color="transparent")
        texts.pack(side="left", fill="x", expand=True, padx=16, pady=10)
        ctk.CTkLabel(texts, text=label, font=t.FONT_BODY, anchor="w").pack(fill="x")
        row.hint_label = ctk.CTkLabel(texts, text=hint, font=t.FONT_SMALL, text_color=t.MUTED_TEXT,
                                      anchor="w", justify="left")
        if hint is not None:
            row.hint_label.pack(fill="x")
        # 右側控制項要有邊距
        spacer = ctk.CTkFrame(row, fg_color="transparent", width=10, height=1)
        spacer.pack(side="right")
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
        self.mode_button = self.theme.segmented(ctk.CTkSegmentedButton(
            self._row_frame("主題", "深色、淺色，或跟著 Windows 設定"),
            values=list(t.BACKGROUND_MODES), command=self._on_mode_change, font=t.FONT_BODY))
        self.mode_button.pack(side="right")

        accent_row = self._row_frame("主題色", "按鈕、側邊欄與進度條的顏色")
        icon_button(accent_row, self.theme, None, self._choose_color, text="選擇顏色", size=32).pack(side="right")

        # --- 下載 ---
        self._section("下載")
        folder_row = self._row_frame("下載位置", "")
        self.folder_hint = folder_row.hint_label
        icon_button(folder_row, self.theme, None, self._choose_folder, text="變更", size=32,
                    accent=False).pack(side="right")
        icon_button(folder_row, self.theme, None, self._open_folder, text="開啟", size=32,
                    accent=False).pack(side="right", padx=(0, 6))

        self.concurrent_button = self.theme.segmented(ctk.CTkSegmentedButton(
            self._row_frame("同時下載數量", "太多可能會被 YouTube 暫時限制"),
            values=list(config.MAX_CONCURRENT_CHOICES), font=t.FONT_BODY, width=120,
            command=lambda value: self.settings.set("max_concurrent", value)))
        self.concurrent_button.pack(side="right")

        self._switch("下載字幕", "下載 mp4 時一併下載中文 / 英文字幕（嵌入影片並另存 .srt）", "subtitles")
        self._switch("自動帶入剪貼簿的網址", "複製 YouTube 網址後回到下載頁，自動填入網址欄", "clipboard_watch")
        self._switch("下載整個頻道前先確認", "避免不小心下載上百部影片", "check_button")

        # --- 登入 ---
        self._section("登入（年齡限制、會員影片）")
        cookie_row = self._row_frame("YouTube cookie", "")
        self.cookie_hint = cookie_row.hint_label
        icon_button(cookie_row, self.theme, None, lambda: app.open_url(COOKIE_HELP_URL), text="設定教學", size=32,
                    accent=False).pack(side="right")
        icon_button(cookie_row, self.theme, None, self._open_install_folder, text="開啟安裝資料夾", size=32,
                    accent=False).pack(side="right", padx=(0, 6))

        oauth_row = self._row_frame("OAuth2 裝置驗證", "開發中，暫時無法使用")
        ctk.CTkSwitch(oauth_row, text="", state="disabled", width=46).pack(side="right")

        self._section("其他")
        island_row = self._row_frame("靈動島", "造型、主題、位置、分頁、剪貼簿與專注計時等設定，都在「靈動島」頁")
        icon_button(island_row, self.theme, None, lambda: app.show("island"), text="前往設定", size=32,
                    accent=False).pack(side="right")
        self._switch("介面動畫效果", "視窗淡入淡出、切換頁面時的滑入動畫；電腦較慢時可以關閉", "animations")
        self.update_switch = self._switch("啟動時檢查更新", "有新版本時提示更新", "renew_check_button",
                                          confirm_off="確定關閉「檢查更新」嗎？\n這可能會導致您錯過重要的軟體更新。")
        log_row = self._row_frame("執行日誌", "發生問題時，可以把日誌內容提供給開發者")
        icon_button(log_row, self.theme, None, lambda: logger.show_log_window(app, app.ico_path), text="查看日誌",
                    size=32, accent=False).pack(side="right")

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

