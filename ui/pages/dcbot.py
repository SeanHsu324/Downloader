'''DC 音樂機器人頁：在這台電腦執行自己的 Discord 音樂機器人（見 ui/dcbot.py）。'''

import webbrowser

import customtkinter as ctk

from ui import dcbot
from ui import theme as t
from ui.dialogs import confirm
from ui.pages.settings import SettingsList
from ui.widgets import icon_button

COMMANDS = (
    ("/play", "播放音樂：貼影片網址、播放清單，或直接打關鍵字搜尋"),
    ("/library", "播放媒體庫（音樂頁）裡的歌：打字時會提示歌名，也可以輸入歌手名一次加入"),
    ("/library_playlist", "播放媒體庫的整個歌單，或「收藏」"),
    ("/volume", "調整播放音量（1–100%）；跟機器人同一個語音頻道的人都可以調"),
    ("/play_list", "列出正在播放與待播放的前 10 首"),
    ("/jump_over_music", "跳過自己點的歌（管理員可以跳過任何歌）"),
    ("/del_all_my_song", "刪除自己點的所有待播放歌曲"),
    ("/del", "管理員：刪除某人點的所有歌"),
    ("/leave", "管理員：離開語音頻道並清空佇列"),
)
STEPS = (
    "1. 到 Discord 開發者入口按「New Application」建立應用程式",
    "2. 左側選「Bot」→「Reset Token」，複製 Token 貼到下面的「Token」欄位",
    "3. 按右上角「啟動機器人」，上線後按「邀請到伺服器」把它加進你的伺服器",
    "擁有者 ID：Discord 設定 → 進階 → 開啟開發者模式，再對自己的名字按右鍵「複製使用者 ID」",
)
LOG_REBUILD_LINES = 600       # 記錄框超過這麼多行才整個重建（機器人只保留最近 400 筆）
STATE_COLORS ={dcbot.ONLINE: ("#2E9E5B", "#4CC27F"), dcbot.ERROR: ("#C0392B", "#E5675A")}


class DcBotPage(SettingsList):
    title = "DC 音樂機器人"
    subtitle = "在這台電腦執行你自己的 Discord 音樂機器人：伺服器裡的大家都能用 /play 點歌（需要另外下載擴充）"
    icon = t.Icon.ROBOT

    def __init__(self, app):
        super().__init__(app)
        self.service = app.dcbot
        self.start_button = icon_button(self.actions, self.theme, None, self._toggle, text="啟動機器人", size=32)
        self.start_button.configure(width=120)
        self.start_button.pack(side="right")

        # --- 擴充（discord.py 等需要另外下載）---
        self._section("擴充")
        extension_row = self._row_frame("DC 音樂機器人擴充", "")
        self.extension_title = extension_row.title_label
        self.extension_hint = extension_row.hint_label
        self.extension_remove = self._small_button(extension_row, "移除", self._remove_extension, accent=False)
        self.extension_install = self._small_button(extension_row, "下載擴充", self._install_extension, width=120)
        self._installing = False
        self._extension_shown = None

        # --- 狀態 ---
        self._section("狀態")
        status_row = self._row_frame("未啟動", "")
        self.status_title = status_row.title_label
        self.status_hint = status_row.hint_label
        self.copy_button = self._small_button(status_row, "複製連結", self._copy_invite)
        self.invite_button = self._small_button(status_row, "邀請到伺服器", self._open_invite, width=120)
        playing_row = self._row_frame("正在播放", "")
        self.playing_hint = playing_row.hint_label

        # --- 機器人 ---
        self._section("機器人")
        token_row = self._row_frame("Token", "")
        self.token_hint = token_row.hint_label
        # 已儲存：只顯示「清除」；沒有 Token：顯示輸入框和「儲存」（refresh 切換）
        self.token_clear = self._small_button(token_row, "清除", self._clear_token, accent=False)
        self.token_save = self._small_button(token_row, "儲存", self._save_token)
        self.token_entry = self._entry(token_row, 260, placeholder="貼上機器人 Token", show="•")
        self.token_entry.bind("<Return>", lambda _e: self._save_token())
        self._token_saved = None
        self._entry_row("擁有者 ID", "你的 Discord 使用者 ID，可以在任何伺服器用管理指令", "dcbot_owner_id", 200,
                        digits=True)
        self._switch("開啟程式時自動啟動", "Downloader 開著（包括縮到靈動島）時機器人就一直在線上", "dcbot_autostart")

        # --- 功能 ---
        self._section("功能")
        self._entry_row("預設音量（%）", "機器人播放的音量，1–100；預設 30。伺服器裡可以用 /volume 臨時調整",
                        "dcbot_volume", 80, digits=True)
        self._switch("開放媒體庫", "伺服器成員可以用 /library 點播音樂頁裡的歌（從這台電腦播放）", "dcbot_library")
        self._entry_row("記錄頻道 ID", "把上線、錯誤等記錄轉發到這個文字頻道；空白＝不轉發",
                        "dcbot_log_channel", 200, digits=True)

        # --- 指令 ---
        self._section("斜線指令")
        for name, hint in COMMANDS:
            self._row_frame(name, hint)

        # --- 建立機器人 ---
        self._section("怎麼建立機器人")
        steps_row = self._row_frame("第一次使用", "\n".join(STEPS))
        self._small_button(steps_row, "開啟開發者入口", lambda: webbrowser.open(dcbot.DEVELOPER_PORTAL), width=140)

        # --- 記錄 ---
        self._section("記錄")
        log_card = ctk.CTkFrame(self.scroll, fg_color=t.GLASS_CARD, border_width=1, border_color=t.GLASS_BORDER,
                                corner_radius=16)
        log_card.grid(row=self._row, column=0, sticky="ew", pady=3, padx=(0, 6))
        self._row += 1
        self.log_box = ctk.CTkTextbox(log_card, height=220, font=t.FONT_SMALL, fg_color=t.INPUT_BG,
                                      text_color=t.NAV_TEXT, border_width=0, corner_radius=10, wrap="word")
        self.log_box.pack(fill="x", padx=12, pady=12)
        self.log_box.configure(state="disabled")
        self._shown_logs = 0
        self._box_lines = 0

        self._refresh_job = None
        self.service.add_listener(self._schedule_refresh)
        self.refresh()

    # --- 版面工具 ---

    def _small_button(self, row, text, command, width=88, accent=True):
        button = icon_button(row, self.theme, None, command, text=text, size=32, accent=accent)
        button.configure(width=width)
        button.pack(side="right", padx=(6, 0))
        return button

    def _entry(self, row, width, placeholder="", show=None):
        entry = ctk.CTkEntry(row, width=width, height=34, font=t.FONT_BODY, fg_color=t.INPUT_BG,
                             border_color=t.INPUT_BORDER, text_color=t.NAV_TEXT, corner_radius=t.BUTTON_RADIUS,
                             placeholder_text=placeholder, placeholder_text_color=t.MUTED_TEXT,
                             show=show or "")
        entry.pack(side="right", padx=(6, 0))
        return entry

    def _entry_row(self, label, hint, key, width, digits=False):
        """一列文字設定：按 Enter 或離開欄位時存檔。digits=True 只接受數字（Discord ID）。"""
        row = self._row_frame(label, hint)
        entry = self._entry(row, width)
        entry.insert(0, self.settings.get(key) or "")

        def save(_event=None):
            value = entry.get().strip()
            if digits and value and not value.isdigit():
                entry.configure(border_color=STATE_COLORS[dcbot.ERROR])
                return
            entry.configure(border_color=t.INPUT_BORDER)
            if value != (self.settings.get(key) or ""):
                self.settings.set(key, value)
        entry.bind("<Return>", save)
        entry.bind("<FocusOut>", save)
        return entry

    # --- 動作 ---

    def _toggle(self):
        if self.service.running:
            self.service.stop()
        else:
            self._save_token(quiet=True)
            self.focus_set()           # 讓正在編輯的欄位先存檔
            self.service.start()
        self.refresh()

    def _install_extension(self):
        if self._installing:
            return
        self._installing = True
        self.extension_install.configure(state="disabled", text="下載中…")
        self.extension_hint.configure(text="正在查詢最新版本…")
        progress = {"text": "正在查詢最新版本…", "value": 0.0}

        def show():
            if self._installing and self.winfo_exists():
                self.extension_hint.configure(text=f"{progress['text']}　{progress['value'] * 100:.0f}%")

        def on_status(text):
            progress["text"] = text
            self.app.call_in_ui(show)

        def on_progress(value):
            progress["value"] = value
            self.app.call_in_ui(show)

        def on_done(error):
            def finish():
                self._installing = False
                self._extension_shown = None           # 強制重畫擴充列
                self.refresh()
                if error:
                    self.extension_hint.configure(text=f"下載失敗：{error}（可以再按一次重試）")
            self.app.call_in_ui(finish)

        self.service.install_extension(on_status, on_progress, on_done)

    def _remove_extension(self):
        if self._installing:
            return
        message = "移除後機器人會停止，要再使用時需要重新下載擴充。"
        if not confirm(self, "移除 DC 音樂機器人擴充", message, ok_text="移除", danger=True):
            return
        self.service.uninstall_extension()
        self._extension_shown = None
        self.refresh()

    def _save_token(self, quiet=False):
        token = self.token_entry.get().strip()
        if not token:
            return
        dcbot.save_token(self.settings, token)
        self.token_entry.delete(0, "end")
        if not quiet:
            self.service.log("已儲存新的 Token（下次啟動時使用）", forward=False)
        self.refresh()

    def _clear_token(self):
        if self.service.running:
            self.service.stop()
        dcbot.save_token(self.settings, "")
        self.token_entry.delete(0, "end")
        self.refresh()

    def _open_invite(self):
        url = self.service.invite_url()
        if url:
            webbrowser.open(url)

    def _copy_invite(self):
        url = self.service.invite_url()
        if url:
            self.clipboard_clear()
            self.clipboard_append(url)
            self.service.log("已複製邀請連結", forward=False)

    # --- 更新畫面 ---

    def _visible(self):
        return getattr(self.app, "current_page", None) is self

    def _schedule_refresh(self):
        """機器人執行緒呼叫：轉回介面執行緒，短時間內多次變化只更新一次。
        不在這一頁時不更新（播歌、記錄不會讓其他頁面或動畫卡頓），切回來時 on_show 再一次更新。"""
        def run():
            if self._refresh_job is None and self._visible():
                self._refresh_job = self.after(250, self.refresh)
        try:
            self.app.call_in_ui(run)
        except Exception:
            pass

    def refresh(self):
        self._refresh_job = None
        if not self.winfo_exists():
            return
        service = self.service
        state = service.state
        installed = service.extension_installed()
        self._refresh_extension(installed)
        title = dcbot.STATE_TEXT[state]
        if state == dcbot.ONLINE and service.name:
            title = f"已上線：{service.name}"
        self.status_title.configure(text=title, text_color=STATE_COLORS.get(state, t.NAV_TEXT))
        if state == dcbot.ONLINE:
            hint = f"在 {service.guilds} 個伺服器中；按「邀請到伺服器」把機器人加到其他伺服器"
        elif state == dcbot.ERROR:
            hint = service.error
        elif state == dcbot.STARTING:
            hint = "正在登入 Discord…"
        elif not installed:
            hint = "先在上面下載 DC 音樂機器人擴充"
        else:
            hint = "按右上角「啟動機器人」開始" if dcbot.load_token(self.settings) else "先在下面貼上機器人的 Token"
        self.status_hint.configure(text=hint)
        has_invite = service.invite_url() is not None and state == dcbot.ONLINE
        for button in (self.invite_button, self.copy_button):
            button.configure(state="normal" if has_invite else "disabled")
        can_start = service.running or (installed and not self._installing)
        self.start_button.configure(text="停止機器人" if service.running else "啟動機器人",
                                    state="normal" if can_start and state != dcbot.STOPPING else "disabled")
        if service.playing:
            self.playing_hint.configure(text="\n".join(f"{guild}：{song}" for guild, song in service.playing.values()))
        else:
            self.playing_hint.configure(text="沒有在播放")
        has_token = bool(self.settings.get("dcbot_token"))
        self._show_token_input(not has_token)
        self.token_hint.configure(text="已儲存（用你的 Windows 帳戶加密）" if has_token
                                  else "尚未設定；Token 等同密碼，不要給別人")
        self._refresh_logs()

    def _refresh_extension(self, installed):
        """擴充列：沒安裝顯示「下載擴充」，安裝了顯示版本和「移除」。下載中由 _install_extension 更新文字。"""
        if self._installing or self._extension_shown == installed:
            return
        self._extension_shown = installed
        for button in (self.extension_install, self.extension_remove):
            button.pack_forget()
        if installed:
            version, size = self.service.extension_info()
            self.extension_title.configure(text="DC 音樂機器人擴充：已安裝")
            self.extension_hint.configure(
                text=f"discord.py {version}・{size / 1048576:.0f} MB・每次開啟程式時自動檢查更新")
            self.extension_remove.pack(side="right", padx=(6, 0))
        else:
            self.extension_title.configure(text="DC 音樂機器人擴充：未安裝")
            self.extension_hint.configure(
                text=f"機器人需要的 discord.py 與語音元件不包含在主程式裡，需要時再下載（約 {dcbot.EXTENSION_MB} MB）")
            self.extension_install.configure(state="normal", text="下載擴充")
            self.extension_install.pack(side="right", padx=(6, 0))

    def _refresh_logs(self):
        """只把新的記錄接在後面（不整個重寫）；超過保留筆數太多時才重建一次。"""
        count = self.service.log_count
        if count == self._shown_logs and self._shown_logs:
            return
        logs = list(self.service.logs)
        new = count - self._shown_logs
        box = self.log_box
        box.configure(state="normal")
        if not self._shown_logs or new > len(logs) or self._box_lines + new > LOG_REBUILD_LINES:
            box.delete("1.0", "end")
            box.insert("end", "\n".join(logs) if logs else "還沒有記錄")
            self._box_lines = len(logs)
        elif new > 0:
            box.insert("end", "\n" + "\n".join(logs[-new:]))
            self._box_lines += new
        self._shown_logs = count
        box.see("end")
        box.configure(state="disabled")

    def _show_token_input(self, show):
        """沒有 Token 時顯示輸入框和「儲存」，已儲存時只顯示「清除」。"""
        if self._token_saved is (not show):
            return
        self._token_saved = not show
        for widget in (self.token_clear, self.token_save, self.token_entry):
            widget.pack_forget()
        if show:
            self.token_save.pack(side="right", padx=(6, 0))
            self.token_entry.pack(side="right", padx=(6, 0))
        else:
            self.token_clear.pack(side="right", padx=(6, 0))

    def on_show(self):
        self.refresh()
